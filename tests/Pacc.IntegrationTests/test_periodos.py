"""BE-02-01. API real, Keycloak y PostgreSQL desechables."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request
from local_db import database
from test_oidc import ROOT, dev, keycloak, server, sign_in, sync_playwright

ROUTE = "/api/v1/periodos"


class Periodos(unittest.TestCase):
    def request(self, account, expected, path=ROUTE, method="GET", data=None):
        req = Request(self.base + path, method=method, headers={
            "Authorization": "Bearer " + self.tokens[account],
            "Content-Type": "application/json"
        }, data=None if data is None else json.dumps(data).encode())
        if path == "/api/v1/sesion" and os.getenv("PACC_GATEWAY") == "1":
            code = "B" if account.endswith("-b") else "A"
            req.add_header("X-Pacc-Entrada", "plataforma" if account == "plataforma" else "institucion." + code)
        try:
            response = dev.HTTP.open(req, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            body = json.load(response)
            self.assertEqual(response.status, expected, (path, method, body))
            if expected >= 400:
                self.assertEqual(response.headers.get_content_type(), "application/problem+json")
                self.assertTrue(body["correlationId"])
            return body

    def test_esc_014_y_015(self):
        accounts = {"planificador-a": "USER_A", "planificador-b": "USER_B", "admin-a": "ADMIN_A", "plataforma": "PLATFORM"}
        passwords = {k: secrets.token_hex(24) for k in accounts.values()}
        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp, database() as db:
            folder = Path(tmp)
            with keycloak(folder, passwords, lambda realm: realm.update(accessTokenLifespan=240)) as issuer, \
                    sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=os.environ.get("PACC_BROWSER") or None)
                directory = json.loads((ROOT / "tests/Fixtures/membresias.json").read_text(encoding="utf8"))
                directory["emisor"] = issuer
                grants = folder / "membresias.json"
                grants.write_text(json.dumps(directory))
                config = {"Oidc__Issuer": issuer, "Oidc__Audience": "pacc-api", "Oidc__ClientId": "pacc-spa",
                          "ConnectionStrings__Pacc": db.connection_string, "Oidc__MembershipsPath": str(grants),
                          "NO_PROXY": "localhost,127.0.0.1"}
                with server("Development", config) as self.base:
                    self.tokens = {user: sign_in(browser, issuer, user, passwords[key])["access_token"]
                                   for user, key in accounts.items()}
                    browser.close()
                    self.check_flow(db)

    def check_flow(self, db):
        admin, a, b = "admin-a", "planificador-a", "planificador-b"
        migraciones = ROOT / "src/Pacc.Infrastructure/Persistence/Migrations"
        bajar = (migraciones / "048_calendario.down.sql").read_text(encoding="utf8")
        subir = (migraciones / "048_calendario.sql").read_text(encoding="utf8")
        retroceder = (migraciones / "052_preparacion_ejercicio.down.sql").read_text(encoding="utf8")
        restaurar = (migraciones / "052_preparacion_ejercicio.sql").read_text(encoding="utf8")
        permitir = (migraciones / "053_periodos_sin_solapamiento.down.sql").read_text(encoding="utf8")
        proteger = (migraciones / "053_periodos_sin_solapamiento.sql").read_text(encoding="utf8")
        db.sql(f"BEGIN;\n{permitir}\n{retroceder}\n{bajar}\n{subir}\n{restaurar}\n{proteger}\nCOMMIT;")
        self.assertEqual(db.sql("""SET TIME ZONE 'Asia/Tokyo';
            SELECT pacc.estado_periodo('creado','2026-01-01','2026-12-31','2026-01-01T03:59:59Z'),
                   pacc.estado_periodo('creado','2026-01-01','2026-12-31','2026-01-01T04:00:00Z'),
                   pacc.estado_periodo('abierto','2026-01-01','2026-12-31','2027-01-01T03:59:59.999Z'),
                   pacc.estado_periodo('abierto','2026-01-01','2026-12-31','2027-01-01T04:00:00Z'),
                   pacc.estado_periodo('suspendido','2026-01-01','2026-12-31','2026-05-01T12:00:00Z'),
                   pacc.estado_periodo('cerrado','2026-01-01','2026-12-31','2026-05-01T12:00:00Z')
            """), "programado|abierto|abierto|cerrado|suspendido|cerrado")
        self.assertTrue(0 < self.request(admin, 200, ROUTE + "/reloj") <= 86400000)
        self.request("plataforma", 403, ROUTE + "/reloj")
        anio = int(db.sql("SELECT extract(year FROM clock_timestamp() AT TIME ZONE 'America/Santo_Domingo')"))
        ejercicio = 1001
        if anio != 2026:
            ejercicio = 11001
            db.sql(f"INSERT INTO pacc.ejercicio(tenant_id,ejercicio_id,anio,moneda) VALUES(101,11001,{anio},'DOP')")
        self.assertEqual(db.sql("""SET TIME ZONE 'Asia/Tokyo';
            SELECT pacc.en_plazo('2027-01-01','2027-03-31','2027-04-01T03:59:59.999Z'),
                   pacc.en_plazo('2027-01-01','2027-03-31','2027-04-01T04:00:00Z'),
                   pacc.en_plazo('2027-01-01','2027-12-31','2027-01-01T03:59:59Z'),
                   pacc.en_plazo('2027-01-01','2027-12-31','2027-01-01T04:00:00Z')"""), "t|f|f|t")
        fiscal = self.request(admin, 200, ROUTE + "/ejercicios")
        self.assertIn({"ejercicioId": ejercicio, "anio": anio, "moneda": "DOP"}, fiscal)
        self.assertNotIn(2001, [f["ejercicioId"] for f in fiscal])
        self.request("plataforma", 403)
        self.request(admin, 404, ROUTE + "?ejercicioId=2001")
        self.assertEqual(self.request(a, 200), [])
        nuevo = {"ejercicioId": ejercicio, "desde": f"{anio}-01-01", "hasta": f"{anio}-12-31"}
        self.request(a, 403, ROUTE, "POST", nuevo)
        for cambio, status in [({"tenantId": 202}, 400), ({"ejercicioId": 2001}, 404),
                               ({"desde": f"{anio}-04-01", "hasta": f"{anio}-03-31"}, 422),
                               ({"desde": f"{anio+1}-02-01", "hasta": f"{anio+1}-12-31"}, 422)]:
            self.request(admin, status, ROUTE, "POST", nuevo | cambio)
        created = self.request(admin, 201, ROUTE, "POST", nuevo)
        self.assertEqual((created["estado"], created["acciones"], created["tenantId"]), ("abierto", ["suspender"], 101))
        self.assertEqual(created["zonaHoraria"], "America/Santo_Domingo")
        self.assertTrue(created["admiteCaptura"])
        self.assertEqual(self.request(admin, 409, ROUTE, "POST", nuevo)["code"], "PERIODO_EXISTENTE")
        self.assertEqual(self.request(admin, 200, ROUTE + f"?ejercicioId={ejercicio}"), [created])
        pid = created["periodoId"]
        url = ROUTE + "/" + str(pid)
        self.request(b, 404, url)
        self.assertEqual(self.request(b, 200), [])

        def change(accion, revision, status=200, actor=admin, reason="Revisión institucional"):
            return self.request(actor, status, url + "/estado", "PUT",
                                {"accion": accion, "revisionEsperada": revision, "motivo": reason})

        def guardar(permitido):
            # Ensayo transaccional de captura previo a la tabla de requerimientos de DB-04-01.
            resultado = db.sql(f"""
                BEGIN;
                DO $ctx$ BEGIN PERFORM pacc.fijar_contexto(101); END $ctx$;
                CREATE TEMP TABLE borrador(periodo bigint);
                DO $p$
                BEGIN
                    PERFORM pacc.exigir_periodo_abierto(101,{ejercicio},{pid});
                    INSERT INTO borrador VALUES ({pid});
                EXCEPTION WHEN SQLSTATE 'PP003' THEN NULL;
                END $p$;
                SELECT count(*) FROM borrador;
                ROLLBACK;""", "pacc_app")
            self.assertEqual(resultado, "1" if permitido else "0")

        guardar(True)
        for invalid in ("abrir", "cerrar", "reabrir"):
            change(invalid, 1, 422)
        for reason in ("  ", None, "x" * 501):
            change("suspender", 1, 422, reason=reason)
        change("suspender", 1, 403, a)
        self.assertEqual(change("reanudar", 1, 409)["code"], "TRANSICION_NO_DISPONIBLE")
        self.assertEqual(self.request(a, 200, url)["acciones"], [])
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (entidad<>'periodo') NOT VALID")
        self.assertEqual(change("suspender", 1, 503)["code"], "AUDITORIA_NO_DISPONIBLE")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")
        self.assertEqual(self.request(admin, 200, url), created)
        suspended = change("suspender", 1)
        self.assertEqual((suspended["estado"], suspended["acciones"]), ("suspendido", ["reanudar"]))
        guardar(False)
        dentro = nuevo | {"desde": f"{anio}-12-01", "hasta": f"{anio}-12-04"}
        self.assertEqual(self.request(admin, 409, ROUTE, "POST", dentro)["code"], "PERIODO_SOLAPADO")
        self.assertEqual(change("reanudar", 1, 409)["code"], "REVISION_OBSOLETA")
        self.assertEqual(change("reanudar", 2)["estado"], "abierto")
        guardar(True)
        self.assertEqual(db.sql("""SELECT string_agg(accion,',' ORDER BY revision),
                                  count(*) FILTER (WHERE posterior->>'motivo'='Revisión institucional')
                                  FROM pacc.evento_auditoria WHERE entidad='periodo' AND tenant_id=101
                                  AND revision=(posterior->>'revision')::bigint
                                  AND sujeto='00000000-0000-4000-8000-000000000301'"""),
                         "crear,suspender,reanudar|2")
        concurrencia = Path(__file__).with_name("be_02_01_concurrencia.sql")
        db.sql(concurrencia.read_text(encoding="utf8"), "postgres")
        self.assertEqual(self.request(admin, 200, url)["estado"], "suspendido")
        guardar(False)
        # Un cierre anticipado anterior a la migración conserva su efecto.
        db.sql(f"UPDATE pacc.periodo SET estado='cerrado' WHERE tenant_id=101 AND periodo_id={pid}")
        self.assertEqual(self.request(admin, 200, url)["estado"], "cerrado")
        change("reanudar", 4, 409)
        guardar(False)
        db.sql("""INSERT INTO pacc.ejercicio(tenant_id,ejercicio_id,anio,moneda)
                  VALUES (101,12001,1,'DOP'), (101,12002,9999,'DOP')""")
        for eid, year in ((12001, "0001"), (12002, "9999")):
            dates = {"ejercicioId": eid, "desde": year + "-01-01", "hasta": year + "-12-31"}
            for field in ("desde", "hasta"):
                self.request(admin, 400, ROUTE, "POST", {k: v for k, v in dates.items() if k != field})
            period = self.request(admin, 201, ROUTE, "POST", dates)
            self.assertEqual(period["estado"], "cerrado" if year == "0001" else "programado")
            self.assertEqual(period["acciones"], [])
            self.assertFalse(period["admiteCaptura"])
            self.assertEqual({k: period[k] for k in dates}, dates)
            self.assertEqual(db.sql(f"SELECT isfinite(desde) AND isfinite(hasta) FROM pacc.periodo "
                                    f"WHERE tenant_id=101 AND ejercicio_id={eid}"), "t")
        self.check_overlap(db, anio, permitir, proteger)
        with self.assertRaises(subprocess.CalledProcessError):
            db.sql("SELECT pacc.gestionar_periodo(101,'admin','abrir',1,1,NULL,NULL,NULL)", "pacc_app")

    def check_overlap(self, db, anio, permitir, proteger):
        # Un ejercicio siguiente y otra institución pueden usar los mismos días de captura.
        db.sql(f"""INSERT INTO pacc.ejercicio(tenant_id,anio,moneda)
                   VALUES(101,{anio+1},'DOP'), (202,{anio+1},'DOP') ON CONFLICT DO NOTHING""")
        eid = int(db.sql(f"SELECT ejercicio_id FROM pacc.ejercicio WHERE tenant_id=101 AND anio={anio+1}"))
        db.sql(f"""INSERT INTO pacc.periodo(tenant_id,ejercicio_id,desde,hasta)
                   SELECT 202,ejercicio_id,'{anio}-11-15','{anio}-12-10' FROM pacc.ejercicio
                   WHERE tenant_id=202 AND anio={anio+1}""")
        url = ROUTE + f"?ejercicioId={eid}"

        def create(start, end, conflict=None):
            data = {"ejercicioId": eid, "desde": f"{anio}-{start}", "hasta": f"{anio}-{end}"}
            result = self.request("admin-a", 409 if conflict else 201, ROUTE, "POST", data)
            if conflict:
                self.assertEqual(result["code"], conflict)
                self.assertIn(f"15/11/{anio} – 10/12/{anio}", result["errors"]["desde"][0])
            return result

        first = create("11-15", "12-10")
        create("11-15", "12-10", "PERIODO_EXISTENTE")
        for dates in (("11-01", "11-15"), ("12-10", "12-30"), ("12-10", "12-10")):
            create(*dates, "PERIODO_LIMITE_COMPARTIDO")
        for dates in (("11-07", "11-20"), ("11-20", "12-15"), ("11-01", "12-31"), ("11-20", "11-20")):
            create(*dates, "PERIODO_SOLAPADO")
        adjacent = create("12-11", "12-11")
        self.assertEqual(self.request("admin-a", 200, url), [first, adjacent])

        # El esquema anterior permitía solapamientos. Conservar ambas filas, revisiones y acceso.
        db.sql(permitir)
        old = create("11-18", "11-25")
        db.sql(proteger)
        create("11-16", "11-19", "PERIODO_SOLAPADO")
        self.assertEqual(self.request("planificador-a", 200, url),
                         [row | {"acciones": []} for row in [first, old, adjacent]])
        self.assertEqual(db.sql(f"""SELECT count(*) FROM pacc.evento_auditoria WHERE entidad='periodo'
                           AND tenant_id=101 AND posterior->>'ejercicio_id'='{eid}'"""), "3")


if __name__ == "__main__":
    unittest.main()

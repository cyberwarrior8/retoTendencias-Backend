"""BE-03-01. API, PostgreSQL, Keycloak y dos sesiones de edición independientes."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request
from uuid import uuid4

from local_db import database
from test_oidc import ROOT, dev, keycloak, server, sign_in, sync_playwright
import test_periodos

ROUTE = "/api/v1/requerimientos"
OPTIONS = ROUTE + "/opciones"
A, B, ADMIN = "planificador-a", "planificador-b", "admin-a"


def operation(data, **patch):
    return data | patch | {"referenciaOperacion": str(uuid4())}


class EscenarioBorrador(unittest.TestCase):
    fixtures_iniciales = ("cabeceras",)
    request = test_periodos.Periodos.request
    accounts = {A: "USER_A", B: "USER_B", ADMIN: "ADMIN_A", "plataforma": "PLATFORM"}

    def configure(self, realm, passwords):
        realm["accessTokenLifespan"] = 240

    def prepare(self, db, issuer):
        pass

    def ejecutar(self, migration, check, dependientes=()):
        accounts = self.accounts
        passwords = {k: secrets.token_hex(24) for k in accounts.values()}
        if getattr(self, "cierre_sesion", False):
            passwords["OIDC_USERS"] = secrets.token_hex(24)
        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp, database() as db:
            folder = Path(tmp)
            series = (migration, *dependientes)
            if {"027_consolidacion", "029_recuperacion"}.intersection(series) and "030_publicacion" not in series:
                series += ("030_publicacion",)
            if {"030_publicacion", "028_consulta_auditoria"}.intersection(series):
                # Las claves foráneas de las compras apuntan a decisiones de publicación.
                series += tuple(name for name in ("031_procesos",) if name not in series)
            if "030_publicacion" in series and "032_dgcp" not in series:
                series += ("032_dgcp",)
            if "031_procesos" in series and "033_solicitudes" not in series:
                series += ("033_solicitudes",)
            if "031_procesos" in series and "034_documentos" not in series:
                series += ("034_documentos",)
            if "033_solicitudes" in series and "035_ejecucion" not in series:
                series += ("035_ejecucion",)
            if "035_ejecucion" in series and "036_parciales" not in series:
                series += ("036_parciales",)
            if "035_ejecucion" in series and "038_operacional" not in series:
                series += ("038_operacional",)
            db.reapply(*series)
            if "031_procesos" in series:
                db.sql((ROOT / "tests/Fixtures/modalidades.sql").read_text(encoding="utf8"))
            for fixture in self.fixtures_iniciales:
                db.sql((ROOT / f"tests/Fixtures/{fixture}.sql").read_text(encoding="utf8"))
            if getattr(self, "distribuir", False):
                db.sql((ROOT / "tests/Fixtures/reparto.sql").read_text(encoding="utf8"))
            with keycloak(folder, passwords, lambda realm: self.configure(realm, passwords)) as issuer, \
                    sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=os.environ.get("PACC_BROWSER") or None)
                directory = json.loads((ROOT / "tests/Fixtures/membresias.json").read_text(encoding="utf8"))
                directory["emisor"] = issuer
                grants = folder / "membresias.json"
                grants.write_text(json.dumps(directory))
                config = {"Oidc__Issuer": issuer, "Oidc__Audience": "pacc-api", "Oidc__ClientId": "pacc-spa",
                          "ConnectionStrings__Pacc": db.connection_string, "Oidc__MembershipsPath": str(grants),
                          "NO_PROXY": "localhost,127.0.0.1"}
                if "OIDC_USERS" in passwords:
                    config["Oidc__UsersSecret"] = passwords["OIDC_USERS"]
                config.update(getattr(self, "server_config", {}))
                with server("Development", config) as self.base:
                    self.tokens = {user: sign_in(browser, issuer, user, passwords[key])["access_token"]
                                   for user, key in accounts.items()}
                    browser.close()
                    self.prepare(db, issuer)
                    check(db)


class Cabeceras(EscenarioBorrador):
    distribuir = True

    def test_cabeceras(self):
        self.ejecutar("019_cabeceras", self.check_flow, ("024_resoluciones",))

    def check_flow(self, db):
        self.request("plataforma", 403, ROUTE)
        self.request(ADMIN, 403, OPTIONS)
        options = self.request(A, 200, OPTIONS)
        other = self.request(B, 200, OPTIONS)
        self.assertEqual([d["departamentoId"] for d in options["departamentos"]], [11])
        self.assertEqual([a["areaId"] for a in options["areas"]], [15])
        self.assertEqual([r["departamentoId"] for r in options["responsables"]], [11])
        period, foreign = options["periodos"][0], other["periodos"][0]
        pid = period["periodoId"]
        for actor, name in ((A, "D1 - Departamento A1"), (B, "D1 - Departamento B1"), (ADMIN, None)):
            self.assertEqual(self.request(actor, 200, "/api/v1/sesion")["departamento"], name)
        draft = operation({k: period[k] for k in ("ejercicioId", "periodoId", "anio")}, departamentoId=11)
        self.request(ADMIN, 403, ROUTE, "POST", draft)
        self.request(A, 400, ROUTE, "POST", draft | {"tenantId": 202})
        self.request(A, 422, ROUTE, "POST", draft | {"departamentoId": 12})
        self.request(A, 422, ROUTE, "POST", draft | {"anio": 1})
        self.request(A, 404, ROUTE, "POST", draft | {"periodoId": foreign["periodoId"]})
        self.request(A, 404, ROUTE, "POST", draft | {"ejercicioId": foreign["ejercicioId"]})
        references = {}
        for name, field in [("proyectos", "proyectoId"), ("fuentes", "fuenteId"), ("areas", "areaId"),
                            ("responsables", "responsableId")]:
            references[field] = options[name][0][field]
            error = self.request(A, 422, ROUTE, "POST", draft | {field: other[name][0][field]})
            self.assertIn(field, error["errors"])
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.requerimiento"), "0")

        # Dos altas simultáneas de la misma operación recuperan un solo borrador.
        with ThreadPoolExecutor(2) as executor:
            first, retry = executor.map(lambda _: self.request(A, 201, ROUTE, "POST", draft), range(2))
        self.assertEqual(first, retry)
        self.assertEqual((first["revision"], first["estado"], first["montoAnual"]), (1, "borrador", "0.00"))
        self.assertTrue(all(first[field] is None for field in references))
        self.assertEqual(first["contexto"], {"departamento": "D1 - Departamento A1",
                                            "desde": period["desde"], "hasta": period["hasta"]})
        self.assertTrue(all(first[field] is None for field in ("proyecto", "fuente", "area", "responsable")))
        rid = first["requerimientoId"]
        detail = ROUTE + "/" + rid
        edit = detail + "/cabecera"
        recovery = ROUTE + "/operaciones/" + draft["referenciaOperacion"]
        self.assertEqual(self.request(A, 200, detail), first)
        self.assertEqual(self.request(A, 200, recovery), first)
        self.assertEqual(self.request(A, 409, ROUTE, "POST", draft | references)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.request(B, 404, detail)
        self.request(B, 404, recovery)
        self.assertEqual(self.request(B, 200, ROUTE), [])

        # El mismo ejercicio no habilita acceso al otro departamento.
        db.sql(f"""BEGIN;
            INSERT INTO pacc.requerimiento(tenant_id,ejercicio_id,requerimiento_id,periodo_id,departamento_id,creador)
              VALUES(101,{period['ejercicioId']},'OTRO',{pid},12,'otro');
            INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,sujeto)
              VALUES(101,{period['ejercicioId']},'OTRO',1,'otro');
            COMMIT;""")
        self.assertEqual(self.request(A, 200, ROUTE + "?periodoId=" + str(pid)), [first])
        self.request(A, 404, ROUTE + "/OTRO")
        complete = operation(draft | references, revisionEsperada=1)
        self.request(A, 404, ROUTE + "/OTRO/cabecera", "PUT", complete)
        self.request(A, 422, edit, "PUT", operation(draft))
        self.request(A, 422, edit, "PUT", operation(complete, periodoId=foreign["periodoId"]))
        second = self.request(A, 200, edit, "PUT", complete)
        labels = {key: item["codigo"] + " - " + item["nombre"]
                  for key, item in ((k, options[k + "s"][0]) for k in ("proyecto", "fuente", "area"))}
        labels["responsable"] = options["responsables"][0]["nombre"]
        self.assertEqual(second, first | references | labels | {"revision": 2})
        self.request(A, 400, edit, "PUT", operation(complete, revisionEsperada=2, responsable="Otra persona"))
        self.assertEqual(self.request(A, 200, edit, "PUT", complete), second)
        self.assertEqual(self.request(A, 200, recovery), first)
        self.assertEqual(self.request(A, 409, edit, "PUT", operation(complete))["code"], "REVISION_OBSOLETA")
        self.assertEqual(self.request(A, 200, detail), second)

        # Simular una revisión de líneas de BE-03-02 y preservar su identidad al editar la cabecera.
        db.sql(f"""BEGIN;
            INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,numero_lineas,
                proyecto_id,fuente_id,area_id,responsable_id,sujeto)
            SELECT tenant_id,ejercicio_id,requerimiento_id,3,1,proyecto_id,fuente_id,area_id,responsable_id,sujeto
              FROM pacc.revision_requerimiento WHERE tenant_id=101 AND requerimiento_id='{rid}' AND revision=2;
            INSERT INTO pacc.linea_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,codigo_insumo,
                revision_insumo,rubro,descripcion_tecnica,precio_unitario,cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4)
              VALUES(101,{period['ejercicioId']},'{rid}',3,'INS-0001',1,'Papel','Resma',10.01,0.5,1.5,0,0);
            COMMIT;""")
        current = self.request(A, 200, detail)
        self.assertEqual((current["numeroLineas"], current["montoAnual"]), (1, "20.03"))
        changes = [operation(complete, revisionEsperada=3, areaId=area) for area in (None, 15)]

        def change(data):
            req = Request(self.base + edit, method="PUT", data=json.dumps(data).encode(),
                          headers={"Authorization": "Bearer " + self.tokens[A], "Content-Type": "application/json"})
            try:
                with dev.HTTP.open(req, timeout=10) as result:
                    self.assertEqual(result.status, 200)
                    return json.load(result)
            except HTTPError as error:
                with error:
                    self.assertEqual(error.code, 409)
                    self.assertEqual(json.load(error)["code"], "REVISION_OBSOLETA")
                return None

        with ThreadPoolExecutor(2) as executor:
            attempts = list(executor.map(change, changes))
        [confirmed] = [value for value in attempts if value is not None]
        self.assertEqual(self.request(A, 200, detail), confirmed)
        self.assertEqual((confirmed["revision"], confirmed["montoAnual"]), (4, "20.03"))
        self.assertEqual(db.sql(f"""SELECT count(DISTINCT (to_jsonb(l)-'revision')),count(*)
            FROM pacc.linea_requerimiento l WHERE tenant_id=101 AND requerimiento_id='{rid}'"""), "1|2")
        self.assertEqual(db.sql(f"""SELECT count(*) FROM pacc.evento_auditoria
            WHERE entidad='requerimiento' AND tenant_id=101 AND clave='{rid}' AND ip IS NOT NULL AND correlacion<>''
              AND (revision=1 AND anterior IS NULL OR (anterior->>'revision')::bigint=revision-1)
              AND (posterior->>'revision')::bigint=revision"""), "3")

        pending = operation(complete, revisionEsperada=4)
        db.sql("""ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT simular_error
            CHECK (entidad<>'requerimiento') NOT VALID""")
        self.assertEqual(self.request(A, 503, edit, "PUT", pending)["code"], "AUDITORIA_NO_DISPONIBLE")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT simular_error")
        self.assertEqual(self.request(A, 200, detail), confirmed)
        self.request(A, 404, ROUTE + "/operaciones/" + pending["referenciaOperacion"])
        self.assertEqual((first["estadoPeriodo"], confirmed["estadoPeriodo"]), ("abierto", "abierto"))
        self.cerrar_durante_edicion(db, pid, edit, pending)
        # El contenido de ambas revisiones se mantiene. La vigencia se calcula al leerlas.
        first = first | {"estadoPeriodo": "suspendido"}
        confirmed = confirmed | {"estadoPeriodo": "suspendido"}
        self.assertEqual(self.request(A, 200, OPTIONS)["periodos"], [])
        self.assertEqual(self.request(A, 409, edit, "PUT", pending)["code"], "PERIODO_NO_DISPONIBLE")
        self.assertEqual(self.request(A, 409, ROUTE, "POST", operation(draft))["code"], "PERIODO_NO_DISPONIBLE")
        self.assertEqual(self.request(A, 201, ROUTE, "POST", draft), first)
        self.assertEqual(self.request(A, 200, detail), confirmed)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.operacion_cabecera"), "3")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.linea_requerimiento"), "2")
        # Una revisión posterior en trámite no debe dejar visible el borrador antiguo como editable.
        db.sql(f"""INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,estado,sujeto)
            VALUES(101,{period['ejercicioId']},'{rid}',5,'en_revision','ensayo')""")
        self.assertEqual(self.request(A, 200, ROUTE), [])
        self.request(A, 404, detail)
        self.assertEqual(self.request(A, 409, edit, "PUT", operation(pending, revisionEsperada=5))["code"],
                         "ESTADO_NO_EDITABLE")
        self.assertEqual(self.request(A, 200, recovery), first)
        [planner] = self.request(ADMIN, 200, "/api/v1/usuarios")
        self.request(ADMIN, 200, f"/api/v1/usuarios/{planner['id']}/permisos", "PUT",
                     {"rol": "consultor", "permisos": ["requerimientos.consultar"],
                      "revisionEsperada": planner["revision"]})
        self.assertEqual(self.request(A, 200, ROUTE), [])
        self.request(A, 403, OPTIONS)
        self.request(A, 403, edit, "PUT", pending)

    def cerrar_durante_edicion(self, db, pid, edit, pending):
        # ESC-014. Retener el cierre después del UPDATE hasta que PostgreSQL
        # confirme que la otra petición espera por esta misma transacción.
        db.sql("""
            CREATE FUNCTION pacc.esperar_captura_ensayo() RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE limite timestamptz := clock_timestamp() + interval '7 seconds';
            BEGIN
                PERFORM pg_advisory_xact_lock(1401, 301);
                WHILE NOT EXISTS (
                    SELECT FROM pg_stat_activity
                    WHERE datname=current_database() AND usename='pacc_app'
                      AND pg_backend_pid()=ANY(pg_blocking_pids(pid))
                ) LOOP
                    IF clock_timestamp() >= limite THEN
                        RAISE EXCEPTION 'La edición no esperó al cierre';
                    END IF;
                    PERFORM pg_stat_clear_snapshot();
                    PERFORM pg_sleep(0.02);
                END LOOP;
                RETURN NEW;
            END $$;
            CREATE TRIGGER esperar_captura AFTER UPDATE ON pacc.periodo
                FOR EACH ROW WHEN (NEW.estado='suspendido')
                EXECUTE FUNCTION pacc.esperar_captura_ensayo();
        """)
        with ThreadPoolExecutor(1) as executor:
            cierre = executor.submit(self.request, ADMIN, 200, f"/api/v1/periodos/{pid}/estado",
                                     "PUT", {"accion": "suspender", "motivo": "Revisión institucional", "revisionEsperada": 1})
            limite = time.monotonic() + 5
            while db.sql("""SELECT EXISTS (SELECT FROM pg_locks WHERE locktype='advisory'
                            AND classid=1401 AND objid=301 AND objsubid=2 AND granted)""") != "t":
                if cierre.done():
                    self.fail(f"El cierre no esperó a la edición: {cierre.result()}")
                if time.monotonic() >= limite:
                    self.fail("No se observó el bloqueo del periodo")
                time.sleep(0.05)
            error = self.request(A, 409, edit, "PUT", pending)
            self.assertEqual(cierre.result()["estado"], "suspendido")
            self.assertEqual(error["code"], "PERIODO_NO_DISPONIBLE")
        db.sql("""DROP TRIGGER esperar_captura ON pacc.periodo;
                  DROP FUNCTION pacc.esperar_captura_ensayo();""")
        self.request(A, 404, ROUTE + "/operaciones/" + pending["referenciaOperacion"])
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.evento_auditoria
            WHERE tenant_id=101 AND entidad='requerimiento' AND revision>4"""), "0")


if __name__ == "__main__":
    unittest.main(verbosity=2)

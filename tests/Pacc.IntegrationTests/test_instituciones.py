"""BE-01-02. API real, Keycloak y PostgreSQL desechables."""
from concurrent.futures import ThreadPoolExecutor
import base64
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
from test_oidc import ROOT, SESSION, dev, keycloak, server, sign_in, sync_playwright

ROUTE = "/api/v1/instituciones"
LOGO = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="


class Instituciones(unittest.TestCase):
    def request(self, account, expected, path=ROUTE, method="GET", data=None):
        req = Request(self.base + path, method=method, headers={
            "Authorization": "Bearer " + self.tokens[account],
            "Content-Type": "application/json", "X-Forwarded-For": "192.0.2.64",
            **({"X-Pacc-Entrada": "institucion.VACIA" if account == "inicial" else "institucion.A"}
               if path == SESSION else {}),
        }, data=None if data is None else json.dumps(data).encode())
        try:
            response = dev.HTTP.open(req, timeout=30)
        except HTTPError as error:
            response = error
        with response:
            body = json.load(response)
            self.assertIn(response.status, expected if isinstance(expected, tuple) else (expected,), (path, method, response.status))
            if response.status == 200 and path.endswith("/clave"):
                self.assertIn("no-store", response.headers.get("Cache-Control", ""))
            if response.status >= 400:
                self.assertEqual(response.headers.get_content_type(), "application/problem+json")
                self.assertTrue(body["correlationId"])
            return body

    def test_gestion(self):
        accounts = {"planificador-b": "USER_B", "admin-a": "ADMIN_A", "plataforma": "PLATFORM"}
        passwords = {k: secrets.token_hex(24) for k in ("USER_A", "OIDC_USERS", *accounts.values())}
        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp, database() as db:
            folder = Path(tmp)
            with keycloak(folder, passwords, lambda realm: realm.update(accessTokenLifespan=300)) as issuer, \
                    sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=os.environ.get("PACC_BROWSER") or None)
                directory = json.loads((ROOT / "tests/Fixtures/membresias.json").read_text(encoding="utf8"))
                directory["emisor"] = issuer
                grants = folder / "membresias.json"
                grants.write_text(json.dumps(directory))
                config = {"Oidc__UsersSecret": passwords["OIDC_USERS"], "Oidc__Issuer": issuer, "Oidc__Audience": "pacc-api", "Oidc__ClientId": "pacc-spa",
                          "ConnectionStrings__Pacc": db.connection_string, "Oidc__MembershipsPath": str(grants),
                          "NO_PROXY": "localhost,127.0.0.1"}
                with server("Development", config) as self.base:
                    self.tokens = {user: sign_in(browser, issuer, user, passwords[key])["access_token"]
                                   for user, key in accounts.items()}
                    self.check_flow(db)
                    self.primer_administrador(db, browser, issuer)
                    self.acceso_univoco(db)
                    self.moneda_y_precios(db)
                    browser.close()

    def acceso_univoco(self, db):
        platform = "plataforma"

        def create(code, name, domain):
            return {"codigo": code, "nombre": name, "dominio": domain + ".example.invalid",
                    "anio": 2026, "moneda": "DOP", "parametros": {}, "logoPng": None}

        def lookup(value):
            req = Request(self.base + "/api/v1/acceso/institucion", method="POST",
                          data=json.dumps({"institucion": value}).encode(), headers={"Content-Type": "application/json"})
            with dev.HTTP.open(req, timeout=10) as res:
                return json.load(res)

        def conflict(field, data, path=ROUTE, user=platform):
            problem = self.request(user, 409, path, "POST" if path == ROUTE else "PUT", data)
            self.assertEqual(problem["code"], "ACCESO_AMBIGUO")
            self.assertEqual(list(problem["errors"]), [field])
            self.assertNotIn("centro.example.invalid", json.dumps(problem))

        def counts():
            return db.sql("""SELECT count(*) FROM pacc.institucion;
                SELECT count(*) FROM pacc.configuracion;
                SELECT count(*) FROM pacc.historial_institucion;
                SELECT count(*) FROM pacc.evento_auditoria WHERE entidad='institucion';
                SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'institucion_%'""")

        first = create("CENTRO", "Centro de formación", "centro")
        first_id = self.request(platform, 201, ROUTE, "POST", first)["tenantId"]
        path = f"{ROUTE}/{first_id}"
        self.assertEqual(lookup(" centro "), {"codigo": "CENTRO"})
        before = counts()
        next_data = create("OTRA", "  cEntRO ", "otra")
        conflict("nombre", next_data)
        conflict("nombre", next_data | {"nombre": " Centro de FORMACIÓN "})
        self.assertEqual(counts(), before)
        self.assertEqual(lookup("CENTRO"), {"codigo": "CENTRO"})
        self.assertEqual(lookup(" Centro de formación "), {"codigo": "CENTRO"})
        self.assertEqual(lookup("OTRA"), {"codigo": None})

        other = next_data | {"nombre": "Norte"}
        other_id = self.request(platform, 201, ROUTE, "POST", other)["tenantId"]
        other_path = f"{ROUTE}/{other_id}"
        before = counts()
        conflict("codigo", create(" norte ", "Región", "reg"))
        conflict("nombre", next_data | {"revisionEsperada": 1}, other_path)
        self.assertEqual(counts(), before)
        self.assertEqual(lookup("norte"), {"codigo": "OTRA"})
        self.assertEqual(self.request(platform, 200, other_path)["revision"], 1)

        # Un nombre se puede reutilizar mientras la otra institución está inactiva.
        self.request(platform, 200, path + "/estado", "PUT", {"activa": False, "revisionEsperada": 1})
        self.request(platform, 200, other_path, "PUT", next_data | {"revisionEsperada": 1})
        enable = {"activa": True, "revisionEsperada": 2}
        before = counts()
        conflict("codigo", enable, path + "/estado")
        self.assertEqual(counts(), before)
        self.assertFalse(self.request(platform, 200, path)["activa"])
        self.assertEqual(lookup("centro"), {"codigo": "OTRA"})
        self.request(platform, 200, other_path + "/estado", "PUT", {"activa": False, "revisionEsperada": 2})
        conflict("codigo", enable, path + "/estado")
        self.assertEqual(lookup("centro"), {"codigo": None})
        self.request(platform, 200, other_path + "/estado", "PUT", {"activa": True, "revisionEsperada": 3})
        self.request(platform, 200, other_path, "PUT", other | {"revisionEsperada": 4})
        self.request(platform, 200, path + "/estado", "PUT", enable)
        self.assertEqual(lookup("centro"), {"codigo": "CENTRO"})
        self.assertEqual(lookup("otra"), {"codigo": "OTRA"})

        # Dirección inversa. El nombre inactivo no se puede editar y el código nuevo sería permanente.
        legacy = create("SUR", " ſede ", "sur")
        legacy_id = self.request(platform, 201, ROUTE, "POST", legacy)["tenantId"]
        legacy_path = f"{ROUTE}/{legacy_id}/estado"
        conflict("codigo", create("SEDE", "Regional", "regional"))
        self.assertEqual(lookup("ſede"), {"codigo": "SUR"})
        self.request(platform, 200, legacy_path, "PUT", {"activa": False, "revisionEsperada": 1})
        conflict("codigo", create("SEDE", "Regional", "regional"))
        self.assertEqual(lookup("ſede"), {"codigo": None})
        self.request(platform, 200, legacy_path, "PUT", enable)
        self.assertEqual(lookup("ſede"), {"codigo": "SUR"})

        # Un nombre que se convierte a un código solo en mayúsculas también se protege al reactivar.
        capital = self.request(platform, 201, ROUTE, "POST", create("INTEC", "Universidad", "intec"))
        capital_path = f"{ROUTE}/{capital['tenantId']}/estado"
        self.request(platform, 200, capital_path, "PUT", {"activa": False, "revisionEsperada": 1})
        self.request(platform, 201, ROUTE, "POST", create("OESTE", "ıntec", "oeste"))
        conflict("codigo", enable, capital_path)
        self.assertEqual(lookup("ıntec"), {"codigo": "OESTE"})

        # Dos ediciones de filas diferentes compiten por el mismo nombre de entrada.
        def edit(pair):
            url, data, revision = pair
            return self.request(platform, (200, 409), url, "PUT",
                                data | {"nombre": "Distrito", "revisionEsperada": revision})

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(edit, [(path, first, 3), (other_path, other, 5)]))
        [winner] = [r for r in results if r.get("revision") in (4, 6)]
        self.assertEqual(sum(r.get("code") == "ACCESO_AMBIGUO" for r in results), 1)
        self.assertEqual(lookup("Distrito"), {"codigo": winner["codigo"]})
        self.assertEqual([r["tenantId"] for r in self.request("admin-a", 200)], [101])
        self.request("admin-a", 404, path)

    def primer_administrador(self, db, browser, issuer):
        platform = "plataforma"
        admin = "/administrador"
        proposed = {"nombre": "Administradora local", "correo": "inicial@example.invalid", "revisionEsperada": 0}
        initial = self.request(platform, 200, ROUTE + "/101")
        self.assertEqual(initial["administrador"]["estado"], "activo")
        self.assertNotIn("administrador", self.request("admin-a", 200, ROUTE + "/101"))
        self.request(platform, 409, ROUTE + "/101" + admin + "/clave", "POST", proposed)
        payload = {"codigo": "VACIA", "nombre": "Sin departamentos", "dominio": "vac.example.invalid",
                   "anio": 2026, "moneda": "DOP", "parametros": {}, "logoPng": None}
        arbitrary = self.request(platform, 422, ROUTE, "POST", payload | {"moneda": "XYZ"})
        self.assertIn("moneda", arbitrary["errors"])
        created = self.request(platform, 201, ROUTE, "POST", payload)
        tenant = created["tenantId"]
        route = f"{ROUTE}/{tenant}"
        self.assertEqual(created["administrador"], {"estado": "sin_administrador", "revision": 0})
        self.assertEqual(db.sql(f"SELECT count(*) FROM institucion_{tenant}.organizacion"), "0")
        self.request("admin-a", 403, route + admin + "/clave", "POST", proposed)
        self.request(platform, 422, route + admin + "/clave", "POST", proposed | {"correo": "invalid"})

        def preview(data):
            return self.request(platform, 200, route + admin + "/clave", "POST", data)

        def confirm(view, expected):
            return self.request(platform, expected, route + admin, "POST",
                                {"referencia": view["referencia"], "guardada": True})

        duplicate = preview(proposed | {"correo": "admin-a@example.invalid"})
        confirm(duplicate, 409)
        self.assertEqual(self.request(platform, 200, route)["administrador"], created["administrador"])
        # La reserva del proveedor queda inhabilitada sin clave hasta que se confirme la auditoría.
        interrupted = preview(proposed)
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT corte CHECK (entidad <> 'administrador_inicial') NOT VALID")
        confirm(interrupted, 503)
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT corte")
        self.assertEqual(self.request(platform, 200, route)["administrador"], created["administrador"])
        self.assertEqual(db.sql(f"SELECT revision FROM institucion_{tenant}.administrador_inicial"), "0")
        views = [preview(proposed) for _ in range(2)]
        self.assertTrue(views[0]["claveTemporal"] != views[1]["claveTemporal"])
        proof = {"referencia": views[0]["referencia"], "guardada": True}
        self.request(platform, 409, ROUTE + "/202" + admin, "POST", proof)
        self.request(platform, 422, route + admin, "POST", proof | {"guardada": False})
        self.request("admin-a", 403, route + admin, "POST", proof)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda v: confirm(v, (200, 409)), views))
        self.assertEqual(sum(r.get("estado") == "pendiente" for r in results), 1)
        self.assertEqual(sum(r.get("status") == 409 for r in results), 1)
        for view in views:
            confirm(view, 409)
        self.assertEqual(db.sql(f"SELECT count(*) FROM institucion_{tenant}.administrador_inicial"), "1")
        self.assertNotIn("claveTemporal", json.dumps(results))
        status = self.request(platform, 200, route)["administrador"]
        self.assertEqual(status, {"estado": "pendiente", "revision": 1})
        self.request(platform, 409, route + admin + "/clave", "POST", proposed)
        self.request(platform, 422, route + admin + "/clave", "POST", proposed | {"revisionEsperada": 1})
        # Sin auditoría de la intención de restablecer, sigue siendo válida la clave anterior.
        interrupted_reset = preview({"revisionEsperada": 1})
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT corte CHECK (accion <> 'restablecimiento_solicitado') NOT VALID")
        confirm(interrupted_reset, 503)
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT corte")
        self.assertEqual(self.request(platform, 200, route)["administrador"], status)
        previous = next(v for v, result in zip(views, results) if result.get("estado") == "pendiente")
        self.assertIsNone(sign_in(browser, issuer, proposed["correo"], previous["claveTemporal"], new_password=""))
        reset = preview({"revisionEsperada": 1})
        self.assertEqual(confirm(reset, 200), {"estado": "pendiente", "revision": 2})
        email, temporary = proposed["correo"], reset["claveTemporal"]
        self.assertIsNone(sign_in(browser, issuer, email, temporary, new_password=""))
        self.assertEqual(self.request(platform, 200, route)["administrador"]["estado"], "pendiente")
        password = secrets.token_urlsafe(24)
        self.tokens["inicial"] = sign_in(browser, issuer, email, temporary, new_password=password)["access_token"]
        self.request(platform, 409, route + admin, "POST", {"referencia": preview({"revisionEsperada": 2})["referencia"],
                                                           "guardada": True})
        session = self.request("inicial", 200, SESSION)
        self.assertEqual((session["rol"], session["tenantId"], session["departamentoId"]),
                         ("administrador", tenant, None))
        self.assertIn("usuarios.administrar", session["permisos"])
        self.assertNotIn("instituciones.plataforma", session["permisos"])
        self.assertNotIn("auditoria.consultar", session["permisos"])
        self.assertEqual(self.request(platform, 200, route)["administrador"]["estado"], "activo")
        self.request(platform, 409, route + admin + "/clave", "POST", {"revisionEsperada": 3})
        self.request("inicial", 404, ROUTE + "/101")
        trace = db.sql(f"SELECT json_agg(e) FROM pacc.evento_auditoria e WHERE tenant_id={tenant} "
                       "AND entidad='administrador_inicial'")
        self.assertCountEqual([e["accion"] for e in json.loads(trace)],
                              ["alta", "clave_emitida", "restablecimiento_solicitado", "clave_emitida", "activacion"])
        self.assertFalse(any(s in trace for s in (email, temporary, password, proposed["nombre"])))

    def moneda_y_precios(self, db):
        # Ambas instituciones de ensayo ya tenían precios. Una nueva puede usar USD.
        data = {"codigo": "SINPRECIOS", "nombre": "Sin precios", "dominio": "sin-precios.example.invalid",
                "anio": 2026, "moneda": "DOP", "parametros": {}, "logoPng": None}
        new = self.request("plataforma", 201, ROUTE, "POST", data)
        empty = ROUTE + "/" + str(new["tenantId"])
        allowed = self.request("plataforma", 200, empty, "PUT",
                               data | {"anio": 2027, "moneda": "USD", "revisionEsperada": 1})
        self.assertEqual((allowed["anio"], allowed["moneda"]), (2027, "USD"))
        self.assertEqual([(e["anio"], e["moneda"]) for e in allowed["ejercicios"]], [(2027, "USD"), (2026, "DOP")])
        self.request("plataforma", 422, empty, "PUT", data | {"anio": 2028, "moneda": None, "revisionEsperada": 2})
        self.request("plataforma", 422, ROUTE, "POST", data | {"moneda": None})
        # Una institución anterior a la lista de monedas sigue admitiendo correcciones del nombre.
        db.sql("""SET pacc.tenant_id='0';
            SET pacc.ip='127.0.0.1';
            SET pacc.correlacion='ejercicio-anterior';
            SELECT pacc.gestionar_institucion_040('alta',NULL,'ensayo',NULL,
                '{"codigo":"LEGADO","nombre":"Legado","dominio":"legado.example.invalid",
                  "anio":2025,"moneda":"EUR","parametros":{}}',NULL);""")
        old = next(x for x in self.request("plataforma", 200) if x["codigo"] == "LEGADO")
        path = ROUTE + "/" + str(old["tenantId"])
        keep = {key: old[key] for key in data} | {"nombre": "Renombrada", "moneda": None, "revisionEsperada": 1}
        self.request("plataforma", 422, path, "PUT", keep | {"moneda": "XYZ"})
        changed = self.request("plataforma", 200, path, "PUT", keep)
        self.assertEqual((changed["nombre"], changed["moneda"]), ("Renombrada", "EUR"))
        self.request("plataforma", 404, ROUTE + "/9999999", "PUT", keep)
        stale = self.request("plataforma", 409, path, "PUT", keep)
        self.assertEqual(stale["code"], "REVISION_OBSOLETA")
        self.request("plataforma", 200, path + "/estado", "PUT", {"activa": False, "revisionEsperada": 2})
        self.request("plataforma", 403, path, "PUT", keep | {"revisionEsperada": 2})
        consulta = """SELECT c.tenant_id,c.moneda,i.precio_referencia
                      FROM pacc.contexto c JOIN pacc.insumo i USING (tenant_id)
                      WHERE i.codigo_insumo='INS-0001' ORDER BY c.tenant_id"""
        self.assertEqual(db.sql(consulta), "101|DOP|12.50\n202|DOP|30.00")
        for tenant, cuenta, otra in [(101, "admin-a", "USD"), (202, "plataforma", "USD")]:
            path = ROUTE + "/" + str(tenant)
            original = self.request(cuenta, 200, path)
            fields = ("codigo", "nombre", "dominio", "parametros", "logoPng")
            data = {key: original[key] for key in fields} | {"anio": 2033, "moneda": otra,
                                                          "revisionEsperada": original["revision"]}
            problem = self.request(cuenta, 409, path, "PUT", data)
            self.assertEqual(problem["code"], "MONEDA_CATALOGO_INCOMPATIBLE")
            self.assertEqual(original, self.request(cuenta, 200, path))
            self.assertEqual(db.sql(f"SELECT count(*) FROM pacc.ejercicio WHERE tenant_id={tenant} AND anio=2033"), "0")
        self.assertEqual(db.sql(consulta), "101|DOP|12.50\n202|DOP|30.00")

    def check_flow(self, db):
        migraciones = ROOT / "src/Pacc.Infrastructure/Persistence/Migrations"
        revertir = (migraciones / "010_auditoria.down.sql").read_text(encoding="utf-8")
        if db.sql("SELECT count(*) FROM pacc.evento_auditoria") == "0":
            db.reapply("010_auditoria")
        vista = (ROOT / "infra/lectura_auditoria.sql").read_text(encoding="utf-8")
        for tenant in (101, 202):
            db.sql(f"BEGIN;\n\\set tenant {tenant}\n{vista}\nCOMMIT;", "postgres")
        admin, platform = "admin-a", "plataforma"
        own = ROUTE + "/101"
        other = ROUTE + "/202"
        self.assertEqual([row["tenantId"] for row in self.request(admin, 200)], [101])
        self.request("planificador-b", 403, own)
        self.request(admin, 404, other)
        self.request(admin, 404, other + "/estado", "PUT", {"activa": False, "revisionEsperada": 1})
        payload = {"codigo": "nueva", "nombre": "Nueva", "dominio": "Nueva.Example.Invalid",
                   "anio": 2026, "moneda": "dop", "parametros": {"region": "Norte"}, "logoPng": LOGO}
        self.request(admin, 403, ROUTE, "POST", payload)
        created = self.request(platform, 201, ROUTE, "POST", payload)
        tenant = created["tenantId"]
        self.assertEqual(db.sql(f"""
            SELECT count(*) FROM pg_class WHERE relnamespace='institucion_{tenant}'::regnamespace
                AND relispartition AND relkind='r'"""), "55")
        for table in ("ejercicio", "configuracion", "logo_institucion", "historial_institucion", "evento_auditoria"):
            self.assertEqual(db.sql(f"SELECT tenant_id FROM institucion_{tenant}.{table}"), str(tenant))
        self.assertEqual(created["dominio"], "nueva.example.invalid")
        self.assertEqual(created["revision"], 1)
        self.assertEqual(created["logoPng"], LOGO)
        self.assertEqual(self.request(platform, 200, ROUTE + "/" + str(created["tenantId"])), created)
        falta_logo = {k: v for k, v in payload.items() if k != "logoPng"}
        url_creada = ROUTE + "/" + str(created["tenantId"])
        self.request(platform, 400, url_creada, "PUT", falta_logo | {"revisionEsperada": 1})
        self.assertEqual(self.request(platform, 200, url_creada), created)
        db.sql("""BEGIN;
            UPDATE pacc.configuracion SET vigente=false WHERE tenant_id=202 AND vigente;
            INSERT INTO pacc.configuracion(tenant_id,revision,ejercicio_id,parametros)
            VALUES (202,2,2001,'{"activo":true,"valor":4,"lista":[1,2]}');
            COMMIT;""")
        legacy = self.request(platform, 200, other)
        self.assertEqual(legacy["parametros"], {"activo": True, "valor": 4, "lista": [1, 2]})
        self.assertIn(legacy, self.request(platform, 200))
        self.request(admin, 404, ROUTE + "/" + str(created["tenantId"]))

        edit = payload | {"codigo": "A", "nombre": "Nueva A", "dominio": "otro.example.invalid", "revisionEsperada": 1}
        for patch, status, code in [
                ({"nombre": "  nueVa  "}, 409, "ACCESO_AMBIGUO"),
                ({"dominio": "https://invalido"}, 422, "ENTRADA_INVALIDA"),
                ({"dominio": "b.example.invalid"}, 409, "DOMINIO_OCUPADO"),
                ({"dominio": "c.example.invalid"}, 409, "DOMINIO_OCUPADO"),
                ({"moneda": "USD"}, 409, "EJERCICIO_INCOMPATIBLE"),
                ({"logoPng": base64.b64encode(b"invalido").decode()}, 422, "ENTRADA_INVALIDA"),
                ({"logoPng": base64.b64encode(base64.b64decode(LOGO)[:33] + base64.b64decode(LOGO)[-12:]).decode()},
                 422, "ENTRADA_INVALIDA"),
                ({"tenantId": 202}, 400, "SOLICITUD_INVALIDA")]:
            error = self.request(admin, status, own, "PUT", edit | patch)
            self.assertEqual(error["code"], code)
        self.assertEqual(self.request(admin, 200, own)["revision"], 1)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.logo_institucion WHERE tenant_id=101"), "0")
        # ESC-046. Deben revertirse también el nuevo ejercicio, el logo y el historial.
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT simular_fallo CHECK(false) NOT VALID")
        fallo = self.request(admin, 503, own, "PUT", edit | {"anio": 2027, "moneda": "DOP"})
        self.assertEqual(fallo["code"], "AUDITORIA_NO_DISPONIBLE")
        self.assertNotIn("Norte", json.dumps(fallo))
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT simular_fallo")
        self.assertEqual(self.request(admin, 200, own)["revision"], 1)
        for tabla in ("logo_institucion", "historial_institucion"):
            self.assertEqual(db.sql(f"SELECT count(*) FROM pacc.{tabla} WHERE tenant_id=101"), "0")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria "
                                "WHERE tenant_id=101 AND entidad='institucion'"), "0")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.ejercicio WHERE tenant_id=101 AND anio=2027"), "0")
        updated = self.request(admin, 200, own, "PUT", edit | {"anio": 2027, "moneda": "DOP"})
        self.assertEqual(updated["revision"], 2)
        self.assertEqual(updated["moneda"], "DOP")
        self.assertEqual(self.request(admin, 200, SESSION)["institucion"], "Nueva A")
        self.assertEqual(self.request(admin, 409, own, "PUT", edit)["code"], "REVISION_OBSOLETA")
        inactive = self.request(admin, 200, own + "/estado", "PUT", {"activa": False, "revisionEsperada": 2})
        self.assertFalse(inactive["activa"])
        auditor = "SET ROLE pacc_auditor_101; "
        self.assertEqual(db.sql(auditor + "SELECT count(*) FROM auditoria_101.eventos", "postgres"), "0")
        self.request(admin, 403, SESSION)
        self.request(admin, 403, own)
        self.assertEqual(self.request(platform, 200, own), inactive | {"administrador": {"estado": "activo", "revision": 0}})
        self.assertTrue(self.request(platform, 200, other)["activa"])
        active = self.request(platform, 200, own + "/estado", "PUT", {"activa": True, "revisionEsperada": 3})
        self.assertTrue(active["activa"])
        self.assertEqual(self.request(admin, 200, own) | {"administrador": {"estado": "activo", "revision": 0}}, active)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.historial_institucion"), "4")
        self.assertEqual(db.sql("SELECT anterior->>'dominio' FROM pacc.historial_institucion "
                                "WHERE tenant_id=101 AND revision=2"), "a.example.invalid")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.configuracion WHERE tenant_id=101"), "4")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE entidad='institucion'"), "4")
        filas = json.loads(db.sql(auditor + """
            SELECT json_agg(e ORDER BY revision) FROM auditoria_101.eventos e
            WHERE entidad='institucion'""", "postgres"))
        self.assertEqual([(e["tenant_id"], e["clave"], e["revision"], e["accion"]) for e in filas],
                         [(101, "101", 2, "edicion"), (101, "101", 3, "estado"), (101, "101", 4, "estado")])
        for e in filas:
            self.assertIn(e["ip"], ("127.0.0.1", "::1", "::ffff:127.0.0.1"))
            self.assertTrue(e["correlacion"] and e["instante"])
            self.assertEqual(e["posterior"]["revision"], e["revision"])
            self.assertEqual(e["anterior"]["revision"], e["revision"] - 1)
        self.assertEqual(filas[0]["sujeto"], "00000000-0000-4000-8000-000000000301")
        self.assertEqual(filas[2]["sujeto"], "00000000-0000-4000-8000-000000000401")
        self.assertEqual(filas[0]["anterior"]["dominio"], "a.example.invalid")
        self.assertEqual(filas[0]["posterior"]["moneda"], "DOP")
        for dato in ("parametros", "Norte", "logo_ref", LOGO):
            self.assertNotIn(dato, json.dumps(filas))
        for consulta in ("SELECT * FROM pacc.evento_auditoria", "SELECT * FROM auditoria_202.eventos",
                         "DELETE FROM auditoria_101.eventos"):
            with self.assertRaises(subprocess.CalledProcessError):
                db.sql(auditor + consulta, "postgres")
        for consulta in ("SELECT * FROM pacc.evento_auditoria", "DELETE FROM pacc.evento_auditoria",
                         "UPDATE pacc.configuracion SET vigente=false"):
            with self.assertRaises(subprocess.CalledProcessError):
                db.sql(consulta, "pacc_app")
        with self.assertRaises(subprocess.CalledProcessError):
            db.sql(f"BEGIN;\n{revertir}\nCOMMIT;")


if __name__ == "__main__":
    unittest.main()

"""BE-01-02. API real, Keycloak y PostgreSQL desechables."""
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
            **({"X-Pacc-Entrada": "institucion.A"} if path == SESSION and account == "admin-a" else {}),
        }, data=None if data is None else json.dumps(data).encode())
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

    def test_gestion(self):
        accounts = {"planificador-b": "USER_B", "admin-a": "ADMIN_A", "plataforma": "PLATFORM"}
        passwords = {k: secrets.token_hex(24) for k in ("USER_A", *accounts.values())}
        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp, database() as db:
            folder = Path(tmp)
            with keycloak(folder, passwords, lambda realm: realm.update(accessTokenLifespan=120)) as issuer, \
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
                AND relispartition AND relkind='r'"""), "54")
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

        edit = payload | {"codigo": "A", "dominio": "otro.example.invalid", "revisionEsperada": 1}
        for patch, status, code in [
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
        fallo = self.request(admin, 503, own, "PUT", edit | {"anio": 2027, "moneda": "USD"})
        self.assertEqual(fallo["code"], "AUDITORIA_NO_DISPONIBLE")
        self.assertNotIn("Norte", json.dumps(fallo))
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT simular_fallo")
        self.assertEqual(self.request(admin, 200, own)["revision"], 1)
        for tabla in ("logo_institucion", "historial_institucion"):
            self.assertEqual(db.sql(f"SELECT count(*) FROM pacc.{tabla} WHERE tenant_id=101"), "0")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria "
                                "WHERE tenant_id=101 AND entidad='institucion'"), "0")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.ejercicio WHERE tenant_id=101 AND anio=2027"), "0")
        updated = self.request(admin, 200, own, "PUT", edit | {"anio": 2027, "moneda": "USD"})
        self.assertEqual(updated["revision"], 2)
        self.assertEqual(updated["moneda"], "USD")
        self.assertEqual(self.request(admin, 200, SESSION)["institucion"], "Nueva")
        self.assertEqual(self.request(admin, 409, own, "PUT", edit)["code"], "REVISION_OBSOLETA")
        inactive = self.request(admin, 200, own + "/estado", "PUT", {"activa": False, "revisionEsperada": 2})
        self.assertFalse(inactive["activa"])
        auditor = "SET ROLE pacc_auditor_101; "
        self.assertEqual(db.sql(auditor + "SELECT count(*) FROM auditoria_101.eventos", "postgres"), "0")
        self.request(admin, 403, SESSION)
        self.request(admin, 403, own)
        self.assertEqual(self.request(platform, 200, own), inactive)
        self.assertTrue(self.request(platform, 200, other)["activa"])
        active = self.request(platform, 200, own + "/estado", "PUT", {"activa": True, "revisionEsperada": 3})
        self.assertTrue(active["activa"])
        self.assertEqual(self.request(admin, 200, own), active)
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
        self.assertEqual(filas[0]["posterior"]["moneda"], "USD")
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

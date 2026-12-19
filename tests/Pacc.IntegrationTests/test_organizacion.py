"""BE-01-05. API con identidad real, organización y usuarios sintéticos de A y B."""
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

ROUTE = "/api/v1/organizacion"


class Organizacion(unittest.TestCase):
    def request(self, expected, path="", method="GET", data=None, account="admin-a"):
        req = Request(self.base + ROUTE + path, method=method, headers={
            "Authorization": "Bearer " + self.tokens[account], "Content-Type": "application/json"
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
            if expected == 201:
                self.assertEqual(response.headers["Location"], ROUTE + "/" + str(body["nodoId"]))
            return body

    def test_esc_007(self):
        accounts = {"planificador-b": "USER_B", "admin-a": "ADMIN_A", "plataforma": "PLATFORM"}
        passwords = {key: secrets.token_hex(24) for key in ("USER_A", *accounts.values())}
        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp, database() as db:
            folder = Path(tmp)
            with keycloak(folder, passwords, lambda realm: realm.update(accessTokenLifespan=180)) as issuer, \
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
        migrations = ROOT / "src/Pacc.Infrastructure/Persistence/Migrations"
        down = (migrations / "012_organizacion.down.sql").read_text(encoding="utf8")
        up = (migrations / "012_organizacion.sql").read_text(encoding="utf8")
        db.sql(f"BEGIN;\n{down}\n{up}\nCOMMIT;")
        self.request(403, account="planificador-b")
        self.request(403, account="plataforma")
        self.request(404, "/23")
        original = self.request(200)
        self.assertEqual({n["nodoId"] for n in original}, {10, 11, 12, 13, 14, 15})
        [user] = self.request(200, "/responsables")
        self.assertEqual(user["departamentoId"], 11)
        self.assertEqual(set(user), {"usuarioId", "nombre", "departamentoId"})
        other = int(db.sql("SELECT usuario_id FROM pacc.usuario WHERE tenant_id=202"))
        base = {"tipo": "unidad", "codigo": "u2", "nombre": "Unidad nueva",
                "padreId": 11, "responsableId": user["usuarioId"]}
        for patch, status, code in [
                ({"padreId": 22}, 422, "PADRE_NO_DISPONIBLE"),
                ({"padreId": 10}, 422, "PADRE_NO_DISPONIBLE"),
                ({"responsableId": other}, 422, "RESPONSABLE_NO_DISPONIBLE"),
                ({"padreId": 12}, 422, "RESPONSABLE_NO_DISPONIBLE"),
                ({"tenantId": 202}, 400, "SOLICITUD_INVALIDA"),
                ({"nombre": "  "}, 422, "ENTRADA_INVALIDA")]:
            self.assertEqual(self.request(status, "", "POST", base | patch)["code"], code)
        self.assertEqual(self.request(200), original)

        created = self.request(201, "", "POST", base)
        self.assertEqual(created["codigo"], "U2")
        self.assertEqual(created["responsableNombre"], user["nombre"])
        url = "/" + str(created["nodoId"])
        self.assertEqual(self.request(409, "", "POST", base)["code"], "CODIGO_OCUPADO")
        self.assertEqual(self.request(200, url), created)
        self.check_assignment(db)
        version = base | {"revisionEsperada": 1}
        self.assertEqual(self.request(422, url, "PUT", version | {"codigo": "X"})["code"], "NODO_INMUTABLE")
        self.request(422, url, "PUT", version | {"responsableId": other})
        self.assertEqual(self.request(200, url), created)
        unassigned = self.request(200, url, "PUT", version | {"responsableId": None})
        self.assertEqual(unassigned["nodoId"], created["nodoId"])
        self.assertEqual(unassigned["revision"], 2)
        self.assertIsNone(unassigned["responsableId"])
        self.assertEqual(self.request(409, url, "PUT", version)["code"], "REVISION_OBSOLETA")
        closed = self.request(200, url + "/estado", "PUT", {"activa": False, "revisionEsperada": 2})
        self.assertFalse(closed["activa"])
        self.assertEqual(self.request(200, url), closed)
        self.assertEqual(self.request(200), original)
        self.assertIn(closed, self.request(200, "?incluirInactivos=true"))
        self.request(422, "", "POST", base | {"tipo": "area", "padreId": closed["nodoId"]})

        close = {"activa": False, "revisionEsperada": 1}
        self.assertEqual(self.request(409, "/13/estado", "PUT", close)["code"], "NODO_REFERENCIADO")
        self.request(404, "/23/estado", "PUT", close)
        move = version | {"codigo": "U1", "nombre": "Unidad trasladada", "padreId": 12, "responsableId": None}
        self.request(422, "/13", "PUT", move | {"padreId": 22})
        self.assertEqual(self.request(200), original)
        # La auditoría falla después de cerrar los tres nodos. Todo el árbol debe sobrevivir.
        db.sql("""ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT simular_fallo
                  CHECK(accion <> 'edicion') NOT VALID""")
        self.assertEqual(self.request(503, "/13", "PUT", move)["code"], "AUDITORIA_NO_DISPONIBLE")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT simular_fallo")
        self.assertEqual(self.request(200), original)
        child = {"tipo": "centro_costo", "nombre": "Centro A", "codigo": "C1", "padreId": 13,
                 "responsableId": user["usuarioId"], "revisionEsperada": 1}
        assigned = self.request(200, "/14", "PUT", child)
        tree = self.request(200, "?incluirInactivos=true")
        conflict = self.request(409, "/13", "PUT", move)
        self.assertEqual(conflict["code"], "RESPONSABLE_SUBORDINADO")
        self.assertFalse(conflict.get("errors"))
        self.assertEqual(self.request(200, "?incluirInactivos=true"), tree)
        self.assertEqual(self.request(200, "/14"), assigned)
        self.request(200, "/14", "PUT", child | {"responsableId": None, "revisionEsperada": assigned["revision"]})
        moved = self.request(200, "/13", "PUT", move)
        self.assertNotEqual(moved["nodoId"], 13)
        self.assertEqual(moved["padreId"], 12)
        self.assertEqual(self.request(409, "/13", "PUT", move)["code"], "REVISION_OBSOLETA")
        for historical in (13, 14, 15):
            self.assertFalse(self.request(200, f"/{historical}")["activa"])
        links = [n for n in self.request(200) if n["padreId"] == moved["nodoId"]]
        self.assertEqual({n["codigo"] for n in links}, {"C1", "AR1"})
        self.assertEqual(self.request(409, "/11/estado", "PUT", close)["code"], "NODO_REFERENCIADO")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.organizacion WHERE tenant_id=202 AND activa"), "3")
        events = json.loads(db.sql("""SELECT json_agg(e ORDER BY evento_id) FROM pacc.evento_auditoria e
                                      WHERE entidad='organizacion'"""))
        self.assertEqual([e["accion"] for e in events],
                         ["alta", "asignacion", "cierre"] + ["asignacion"] * 2 + ["cierre"] * 3 + ["edicion"] * 3)
        self.assertIsNone(events[0]["anterior"])
        self.assertEqual(events[1]["anterior"]["responsable_id"], user["usuarioId"])
        self.assertEqual(events[8]["anterior"]["nodo_id"], 13)
        self.assertEqual(events[8]["posterior"]["nodo_id"], moved["nodoId"])
        self.assertTrue(all(e["tenant_id"] == 101 and e["sujeto"].endswith("0301") for e in events))
        with self.assertRaises(subprocess.CalledProcessError):
            db.sql(f"BEGIN;\n{down}\nCOMMIT;")

    def check_assignment(self, db):
        db.sql("""BEGIN;
            SELECT set_config('pacc.ip','127.0.0.1',true),set_config('pacc.correlacion','prueba',true),
                pacc.fijar_contexto(101);
            DO $$
            BEGIN
                BEGIN
                    UPDATE pacc.usuario SET departamento_id=12, revision=revision+1 WHERE tenant_id=101;
                    RAISE EXCEPTION 'Se trasladó al responsable de departamento';
                EXCEPTION WHEN SQLSTATE 'PO003' THEN NULL;
                END;
                BEGIN
                    UPDATE pacc.usuario SET pendiente='desactivar', revision=revision+1 WHERE tenant_id=101;
                    RAISE EXCEPTION 'Se inició una baja con responsabilidad vigente';
                EXCEPTION WHEN SQLSTATE 'PO003' THEN NULL;
                END;
                UPDATE pacc.usuario SET estado='bloqueado', revision=revision+1 WHERE tenant_id=101;
                IF NOT FOUND THEN RAISE EXCEPTION 'No se pudo bloquear al responsable'; END IF;
            END $$;
            ROLLBACK;""", "pacc_app")


if __name__ == "__main__":
    unittest.main()

"""BE-01-04. El mismo JWT debe perder los permisos revocados en el siguiente acceso."""
import json
import os
from pathlib import Path
import secrets
import tempfile
import unittest

from local_db import database
from test_oidc import ROOT, SESSION, dev, keycloak, server, sign_in, sync_playwright
import test_usuarios

USERS = test_usuarios.USERS
ROLES = "/api/v1/roles"


class Permisos(unittest.TestCase):
    request = test_usuarios.Usuarios.request

    def test_alcance(self):
        passwords = {key: secrets.token_hex(24) for key in ("USER_A", "USER_B", "ADMIN_A", "PLATFORM")}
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
                          "Oidc__UsersSecret": "", "NO_PROXY": "localhost,127.0.0.1"}
                with server("Development", config) as self.base:
                    accounts = [("admin", "admin-a", "ADMIN_A"), ("a", "planificador-a", "USER_A"),
                                ("b", "planificador-b", "USER_B"), ("platform", "plataforma", "PLATFORM")]
                    self.tokens = {alias: sign_in(browser, issuer, login, passwords[key])["access_token"]
                                   for alias, login, key in accounts}
                    browser.close()
                    self.check_flow(db, directory, grants)

    def check_flow(self, db, directory, grants):
        roles = {record["rol"]: record for record in self.request(ROLES)}
        self.assertEqual(roles["director"]["ambito"], "departamento")
        self.assertEqual(roles["presupuesto"]["ambito"], "institucion")
        self.assertNotIn("administrador", roles)
        for record in roles.values():
            self.assertFalse({"roles.administrar", "usuarios.administrar", "instituciones.plataforma"}
                             & set(record["permisos"]))
            if "requerimientos.editar" in record["permisos"]:
                self.assertFalse(any(p.startswith("aprobaciones.") for p in record["permisos"]))
        self.request(ROLES, 403, user="platform")
        self.request(ROLES, 403, user="a")
        [planner] = self.request()
        target = USERS + "/" + str(planner["id"])
        other = USERS + "/" + db.sql("SELECT usuario_id FROM pacc.usuario WHERE tenant_id=202")
        session_b = self.request(SESSION, user="b")
        revision_b = db.sql("SELECT revision FROM pacc.usuario WHERE tenant_id=202")
        # El IdP no está configurado en esta prueba. La cuenta pendiente no puede recibir roles.
        preview = self.request(USERS + "/clave", 200, {"nombre": "Otra persona", "correo": "otra@example.invalid",
                                           "departamentoId": 12}, "POST")
        another = self.request(USERS, 202, {"referencia": preview["referencia"], "guardada": True}, "POST")
        different = USERS + "/" + str(another["id"])

        def assign(before, role, actions, status=200, user="admin", path=target):
            return self.request(path + "/permisos", status, {
                "rol": role, "permisos": actions, "revisionEsperada": before["revision"]
            }, "PUT", user=user)

        read = ["usuarios.consultar"]
        director = read + ["aprobaciones.consultar", "aprobaciones.aprobar_area"]
        assign(planner, "director", director, 404, path=other)
        assign(another, "director", director, 409, path=different)
        assign(another, "sin_rol", [], 409, path=different)
        for role, actions in [("director", director + ["requerimientos.editar"]),
                              ("director", ["aprobaciones.aprobar_area"]), ("director", []),
                              ("consultor", read + read), ("consultor", ["usuarios.administrar"]),
                              ("compras", ["compras.iniciar"]), ("compras", ["compras.adjuntar"]),
                              ("planificador", ["roles.administrar"]), ("plataforma", read)]:
            self.assertEqual(assign(planner, role, actions, 422)["code"], "PERMISOS_NO_DELEGABLES")
        self.assertEqual(self.request(target), planner)
        changed = assign(planner, "director", director)
        assign(planner, "consultor", read, 409)
        session = self.request(SESSION, user="a")
        self.assertEqual((session["rol"], session["departamentoId"]), ("director", 11))
        self.assertEqual(session["permisos"], ["sesion.consultar", *director])
        self.assertEqual(self.request(target, user="a"), changed)
        self.assertEqual(self.request(user="a"), [changed])
        self.request(different, 404, user="a")
        self.request(other, 404, user="a")
        self.request(target, 403, user="b")
        assign(changed, "consultor", read, 403, user="a")
        assign(changed, "consultor", read, 403, user="b")
        self.assertEqual(self.request(target), changed)
        consulter = assign(changed, "consultor", read)
        self.assertEqual(self.request(SESSION, user="a")["permisos"], ["sesion.consultar", *read])
        self.assertEqual(self.request(target, user="a"), consulter)
        self.request(different, 404, user="a")
        self.request(target + "/acciones", 403, {"accion": "bloquear", "revisionEsperada": consulter["revision"]},
                     "POST", user="a")
        assign(consulter, "director", director, 403, user="a")
        self.assertEqual(self.request(target), consulter)
        budget = assign(consulter, "presupuesto", ["techos.consultar", "techos.administrar"])
        self.assertIsNone(self.request(SESSION, user="a")["departamentoId"])
        self.assertEqual(budget["departamentoId"], 11)
        self.request(target, 403, user="a")
        # QA-01-01. Comprobar el acceso administrativo con cada perfil institucional.
        # El permiso de plan no equivale a una aprobación ejecutada.
        assigned = budget
        for role, permissions, read_drafts in [
                ("auditor", ["requerimientos.consultar", "auditoria.consultar"], True),
                ("compras", ["compras.consultar", "compras.iniciar"], False),
                ("compras", ["compras.consultar", "compras.adjuntar"], False),
                ("autoridad", ["planes.consultar", "planes.aprobar"], False)]:
            with self.subTest(rol=role):
                assigned = assign(assigned, role, permissions)
                session = self.request(SESSION, user="a")
                self.assertEqual((session["rol"], session["tenantId"], session["departamentoId"]),
                                 (role, 101, None))
                self.assertCountEqual(session["permisos"], ["sesion.consultar", *permissions])
                self.request("/api/v1/requerimientos", 200 if read_drafts else 403, user="a")
                self.request(target, 403, user="a")
                assign(assigned, "consultor", read, 403, user="a")
                self.assertEqual(self.request(target), assigned)
                self.assertEqual(self.request(SESSION, user="a"), session)
        restored = assign(assigned, "consultor", read)
        self.assertEqual(self.request(target, user="a"), restored)
        # Un error de auditoría ha de revertir el cambio de permisos y la revisión.
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT simular_error CHECK (entidad<>'permisos') NOT VALID")
        self.assertEqual(assign(restored, "sin_rol", [], 503)["code"], "AUDITORIA_NO_DISPONIBLE")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT simular_error")
        self.assertEqual(self.request(target, user="a"), restored)
        removed = assign(restored, "sin_rol", [])
        self.assertEqual(removed["resultado"], "ROL_REVOCADO")
        self.request(target, 403, user="a")
        self.request(ROLES, 403, user="a")
        self.assertEqual(self.request(SESSION, user="a")["permisos"], ["sesion.consultar"])
        self.assertIn("requerimientos.editar", session_b["permisos"])
        self.assertEqual(self.request(SESSION, user="b"), session_b)
        self.assertEqual(db.sql("SELECT revision FROM pacc.usuario WHERE tenant_id=202"), revision_b)
        self.assertEqual(self.request(different), another)
        invitation = {"rol": "consultor", "permisos": read, "ambitoEsperado": "departamento", "revisionEsperada": another["revision"]}
        for actor in ("a", "b", "platform"):
            self.request(different + "/acceso-inicial", 403, invitation, "PUT", user=actor)
        # El administrador de departamento conserva gestión de usuarios, pero no delegación.
        admin = next(record for record in directory["miembros"] if record["rol"] == "administrador")
        admin["departamentoId"] = 11
        grants.write_text(json.dumps(directory))
        assign(removed, "consultor", read, 403)
        self.request(different + "/acceso-inicial", 403, invitation, "PUT")
        self.assertEqual(self.request(target), removed)
        events = json.loads(db.sql("""SELECT json_agg(a ORDER BY evento_id) FROM pacc.evento_auditoria a
                                    WHERE entidad='permisos'"""))
        self.assertEqual([row["posterior"]["rol"] for row in events],
                         ["director", "consultor", "presupuesto", "auditor", "compras", "compras",
                          "autoridad", "consultor", "sin_rol"])
        self.assertCountEqual(events[5]["anterior"]["permisos"], ["compras.consultar", "compras.iniciar"])
        self.assertCountEqual(events[5]["posterior"]["permisos"], ["compras.consultar", "compras.adjuntar"])
        for event in events:
            self.assertEqual((event["tenant_id"], event["clave"], event["sujeto"]),
                             (101, str(planner["id"]), admin["sujeto"]))
            self.assertEqual(set(event["anterior"]), {"rol", "permisos", "departamentoId"})
            self.assertNotIn(planner["correo"], json.dumps(event))
        self.assertEqual(events[-1]["anterior"]["permisos"], read)
        self.assertEqual(events[-1]["posterior"]["permisos"], [])


if __name__ == "__main__":
    unittest.main()

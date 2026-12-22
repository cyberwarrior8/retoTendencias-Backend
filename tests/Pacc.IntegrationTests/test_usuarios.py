"""BE-01-03. Cuentas sintéticas, API, PostgreSQL, Keycloak y Mailpit desechables."""
from contextlib import contextmanager
import html
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request

from local_db import database
from test_oidc import ROOT, SESSION, dev, keycloak, server, sign_in, sync_playwright

USERS = "/api/v1/usuarios"


@contextmanager
def mailpit():
    image = subprocess.check_output(dev.COMPOSE + ["config", "--images", "mailpit"], cwd=ROOT, text=True).strip()
    network = "pacc-usuarios-" + secrets.token_hex(6)
    subprocess.run(["docker", "network", "create", network], check=True, stdout=subprocess.DEVNULL)
    try:
        container = subprocess.check_output([
            "docker", "run", "--rm", "-d", "-p", "127.0.0.1::8025", "--network", network,
            "--network-alias", "mailpit", image
        ], text=True).strip()
        try:
            address = subprocess.check_output(["docker", "port", container, "8025/tcp"], text=True).strip()
            yield network, "http://" + address
        finally:
            subprocess.run(["docker", "stop", container], check=True, stdout=subprocess.DEVNULL)
    finally:
        subprocess.run(["docker", "network", "rm", network], check=True, stdout=subprocess.DEVNULL)


def read(url):
    with dev.HTTP.open(url, timeout=10) as reply:
        return json.load(reply)


def change_password(browser, issuer, email, mailbox, count, password):
    messages = read(mailbox + "/api/v1/messages")
    if messages["total"] != count or messages["messages"][0]["To"][0]["Address"] != email:
        raise AssertionError("No se confirmó el mensaje de acceso")
    message = read(mailbox + "/api/v1/message/" + messages["messages"][0]["ID"])
    link = next(html.unescape(url) for url in re.findall(r'href="([^"]+)"', message["HTML"])
                if url.startswith(issuer + "/login-actions/action-token?"))
    page = browser.new_page()
    try:
        page.goto(link)
        if not page.url.startswith(issuer + "/"):
            raise AssertionError("Emisor inesperado")
        if not page.locator("#password-new").is_visible():
            page.locator("#kc-info-message a, #kc-accept").first.click(timeout=5000)
        page.locator("#password-new").fill(password, timeout=5000)
        page.locator("#password-confirm").fill(password)
        page.locator("[type=submit]").first.click()
        if page.locator("#password-new").is_visible():
            raise AssertionError("El proveedor rechazó la actualización")
    except Exception:
        raise AssertionError("No se completó la acción en Keycloak. Campos disponibles: " +
                             str(page.locator("input,button,a").evaluate_all("els => els.map(el => el.id)"))) from None
    finally:
        page.close()


class Usuarios(unittest.TestCase):
    def request(self, path=USERS, expected=200, data=None, method="GET", user="admin", offline=False):
        req = Request((self.offline if offline else self.base) + path, method=method, headers={
            "Authorization": "Bearer " + self.tokens[user], "Content-Type": "application/json"
        }, data=None if data is None else json.dumps(data).encode())
        if path == SESSION and os.getenv("PACC_GATEWAY") == "1":
            entry = {"platform": "plataforma", "b": "institucion.B"}.get(user, "institucion.A")
            req.add_header("X-Pacc-Entrada", entry)
        try:
            response = dev.HTTP.open(req, timeout=20)
        except HTTPError as error:
            response = error
        with response:
            body = json.load(response)
            self.assertEqual(response.status, expected, (path, method, body))
            if expected >= 400:
                self.assertEqual(response.headers.get_content_type(), "application/problem+json")
                self.assertTrue(body["correlationId"])
            return body

    def test_ciclo(self):
        secrets_map = {k: secrets.token_hex(24) for k in ("USER_A", "USER_B", "ADMIN_A", "OIDC_USERS")}
        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp, database() as db, mailpit() as (network, mailbox):
            folder = Path(tmp)
            with keycloak(folder, secrets_map, lambda realm: realm.update(accessTokenLifespan=240), network) as issuer, \
                    sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=os.environ.get("PACC_BROWSER") or None)
                directory = json.loads((ROOT / "tests/Fixtures/membresias.json").read_text(encoding="utf8"))
                directory["emisor"] = issuer
                grants = folder / "membresias.json"
                grants.write_text(json.dumps(directory))
                config = {"Oidc__Issuer": issuer, "Oidc__Audience": "pacc-api", "Oidc__ClientId": "pacc-spa",
                          "ConnectionStrings__Pacc": db.connection_string, "Oidc__MembershipsPath": str(grants),
                          "Oidc__UsersSecret": secrets_map["OIDC_USERS"], "NO_PROXY": "localhost,127.0.0.1"}
                with server("Development", config) as self.base, server(
                        "Development", config | {"Oidc__UsersSecret": ""}) as self.offline:
                    self.tokens = {"admin": sign_in(browser, issuer, "admin-a", secrets_map["ADMIN_A"])["access_token"]}
                    form = urlencode({"client_id": "pacc-usuarios", "client_secret": secrets_map["OIDC_USERS"],
                                      "grant_type": "client_credentials"}).encode()
                    with dev.HTTP.open(issuer + "/protocol/openid-connect/token", form) as reply:
                        self.access = json.load(reply)["access_token"]
                    self.check_flow(db, browser, issuer, mailbox, directory, grants)
                browser.close()

    def check_flow(self, db, browser, issuer, mailbox, directory, grants):
        self.assertEqual([item["tenantId"] for item in self.request()], [101])
        other = db.sql("SELECT usuario_id FROM pacc.usuario WHERE tenant_id=202")
        self.request(USERS + "/" + other, 404)
        email = "usuario@example.invalid"
        payload = {"correo": email, "nombre": "Cuenta de prueba", "departamentoId": 11}
        for department in (22, 13, 999):
            self.request(USERS, 422, payload | {"departamentoId": department}, "POST")
        self.request(USERS, 400, payload | {"rol": "administrador"}, "POST")
        invited = self.request(USERS, 201, payload, "POST")
        self.assertEqual((invited["estado"], invited["resultado"]), ("invitado", "INVITACION_ENVIADA"))
        self.assertFalse({"emisor", "sujeto", "cuenta", "revocadoHasta"} & invited.keys())
        self.request(USERS, 409, payload, "POST")
        resource = USERS + "/" + str(invited["id"])
        password = secrets.token_hex(24)
        change_password(browser, issuer, email, mailbox, 1, password)

        def sign():
            self.tokens["nuevo"] = sign_in(browser, issuer, email, password)["access_token"]

        def action(previous, name, status=200, offline=False):
            return self.request(resource + "/acciones", status, {"accion": name, "revisionEsperada": previous["revision"]},
                                "POST", offline=offline)

        def assign(previous, role, status=200):
            permissions = [] if role == "sin_rol" else ["usuarios.consultar"]
            return self.request(resource + "/permisos", status, {
                "rol": role, "permisos": permissions, "revisionEsperada": previous["revision"]
            }, "PUT")

        def enabled():
            route = issuer.replace("/realms/", "/admin/realms/") + "/users?exact=true&" + urlencode({"email": email})
            accounts = read(Request(route, headers={"Authorization": "Bearer " + self.access}))
            self.assertEqual(len(accounts), 1)
            return accounts[0]["enabled"]

        sign()
        self.assertEqual(self.request(SESSION, user="nuevo")["rol"], "sin_rol")
        self.request(expected=403, user="nuevo")
        active = self.request(resource)
        self.assertEqual(active["estado"], "activo")
        edit = {"nombre": "Nombre editado", "departamentoId": 12, "revisionEsperada": active["revision"]}
        # El origen de la cuenta administrativa no cambia al acotar su departamento.
        admin = next(m for m in directory["miembros"] if m["rol"] == "administrador")

        def scope(department):
            admin["departamentoId"] = department
            grants.write_text(json.dumps(directory))

        for invalid in (13, 22, 999):
            scope(invalid)
            self.request(SESSION, 403)
        scope(11)
        scoped = self.request(SESSION)
        self.assertEqual(scoped["departamentoId"], 11)
        self.assertNotIn("instituciones.administrar", scoped["permisos"])
        self.request("/api/v1/instituciones", 403)
        self.request(resource, 422, edit, "PUT")
        self.request(USERS, 422, payload | {"departamentoId": 12}, "POST")
        current = self.request(resource, 200, edit | {"departamentoId": 11}, "PUT")
        self.assertEqual(current["nombre"], edit["nombre"])
        edit["revisionEsperada"] = current["revision"]
        scope(None)
        self.request(resource, 422, edit | {"departamentoId": 22}, "PUT")
        updated = self.request(resource, 200, edit, "PUT")
        scope(11)
        self.assertNotIn(updated["id"], [item["id"] for item in self.request()])
        self.request(resource, 404)
        self.request(resource + "/acciones", 404,
                     {"accion": "bloquear", "revisionEsperada": updated["revision"]}, "POST")
        scope(None)
        self.assertEqual(self.request(resource), updated)
        self.assertEqual(self.request(SESSION, user="nuevo")["departamentoId"], 12)
        self.request(resource, 409, edit, "PUT")
        granted = assign(updated, "consultor")
        self.request(resource, user="nuevo")
        pending = action(granted, "bloquear", 202, offline=True)
        self.assertEqual((pending["estado"], pending["pendiente"]), ("bloqueado", "bloquear"))
        self.assertTrue(enabled())
        self.request(SESSION, 403, user="nuevo")
        blocked = action(pending, "reintentar")
        self.assertFalse(enabled())
        self.request(SESSION, 403, user="nuevo")
        action(blocked, "recuperar", 409)
        assign(blocked, "director", 409)
        revoked = assign(blocked, "sin_rol")
        self.assertEqual((revoked["estado"], revoked["pendiente"]), ("bloqueado", None))
        self.assertFalse(enabled())
        self.request(SESSION, 403, user="nuevo")
        unlocked = action(revoked, "desbloquear")
        self.assertTrue(enabled())
        self.request(SESSION, 403, user="nuevo")
        time.sleep(1.1)
        sign()
        self.assertEqual(self.request(SESSION, user="nuevo")["rol"], "sin_rol")
        self.request(resource, 403, user="nuevo")
        granted = assign(unlocked, "consultor")
        recovery = action(granted, "recuperar", 202, offline=True)
        self.request(resource, user="nuevo")
        assign(recovery, "director", 409)
        revoked = assign(recovery, "sin_rol")
        self.assertEqual((revoked["estado"], revoked["pendiente"]), ("activo", "recuperar"))
        self.request(resource, 403, user="nuevo")
        reset = action(revoked, "reintentar")
        self.assertEqual(reset["resultado"], "RECUPERACION_ENVIADA")
        self.assertIsNone(reset["pendiente"])
        self.request(resource, 403, user="nuevo")
        password = secrets.token_hex(24)
        change_password(browser, issuer, email, mailbox, 2, password)
        sign()
        self.assertEqual(self.request(SESSION, user="nuevo")["permisos"], ["sesion.consultar"])
        self.request(resource, 403, user="nuevo")
        closed = action(reset, "desactivar")
        self.assertEqual(closed["estado"], "desactivado")
        self.assertFalse(enabled())
        self.request(SESSION, 403, user="nuevo")
        action(closed, "desbloquear", 409)
        assign(closed, "sin_rol", 409)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE entidad='permisos' "
                                "AND accion='ROL_REVOCADO' AND clave='" + str(invited["id"]) + "'"), "2")
        where = " WHERE tenant_id=101 AND entidad='usuario' AND clave='" + str(invited["id"]) + "'"
        self.assertEqual(int(db.sql("SELECT count(*) FROM pacc.evento_auditoria" + where)), closed["revision"])
        self.assertNotIn(email, db.sql("SELECT posterior::text FROM pacc.evento_auditoria" + where))


if __name__ == "__main__":
    unittest.main()

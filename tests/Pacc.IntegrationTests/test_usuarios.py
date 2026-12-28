"""BE-01-03. Cuentas sintéticas, API, PostgreSQL, Keycloak y Mailpit desechables."""
from concurrent.futures import ThreadPoolExecutor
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

from local_db import database, migrate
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
    source = re.search(r'<img\s+src="([^"]+)"\s+alt="PACC"', message["HTML"])
    if not source or "Plan Anual de Compras y Contrataciones" not in message["HTML"]:
        raise AssertionError("Falta la cabecera de acceso de PACC")
    image = html.unescape(source.group(1))
    if not image.startswith(issuer.split("/realms/")[0] + "/resources/") or not image.endswith(
            "/email/pacc/brand/pacc-09-v2-128.png"):
        raise AssertionError("La imagen del mensaje debe apuntar al tema local de correo")
    with dev.HTTP.open(image, timeout=5) as response:
        if response.read() != (ROOT / "infra/keycloak/pacc/login/resources/brand/pacc-09-v2-128.png").read_bytes():
            raise AssertionError("La marca del correo difiere de la del acceso")
    link = next(html.unescape(url) for url in re.findall(r'href="([^"]+)"', message["HTML"])
                if url.startswith(issuer + "/login-actions/action-token?"))
    page = browser.new_page()

    def check_brand():
        page.wait_for_function("""() => {
            const mark = document.querySelector('.brand img, .pacc-brand img');
            return mark?.alt === "PACC" && mark.naturalWidth > 0 && document.title.includes("PACC")
                && document.querySelectorAll('link[rel="icon"][href*="pacc-09-v2-"]').length === 3
                && !!document.querySelector('link[rel="apple-touch-icon"]');
        }""", timeout=5000)

    try:
        page.goto(link)
        if not page.url.startswith(issuer + "/"):
            raise AssertionError("Emisor inesperado")
        if not page.locator("#password-new").is_visible():
            check_brand()
            page.locator("#kc-info-message a, #kc-accept").first.click(timeout=5000)
        page.locator("#password-new").wait_for(timeout=5000)
        check_brand()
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
            self.assertEqual(response.status, expected, (path, method, response.status))
            if expected == 200 and path.endswith("/clave"):
                self.assertIn("no-store", response.headers.get("Cache-Control", ""))
            if expected >= 400:
                self.assertEqual(response.headers.get_content_type(), "application/problem+json")
                self.assertTrue(body["correlationId"])
            return body

    def test_migracion_acceso_inicial(self):
        with database() as db:
            migration = migrate.MIGRATIONS / "042_acceso_inicial.sql"
            down = migration.with_suffix(".down.sql").read_text(encoding="utf8")
            context = """BEGIN;
                SET LOCAL pacc.ip='127.0.0.1';
                SET LOCAL pacc.correlacion='invitacion';
                SET LOCAL pacc.tenant_id='101';
            """
            db.sql(context + """
                INSERT INTO pacc.usuario(tenant_id,nombre,correo,departamento_id,emisor,estado,pendiente,
                    resultado,actor,rol_inicial,permisos_iniciales)
                VALUES (101,'Ensayo','matriz@example.invalid',11,'ensayo','invitado','invitar',
                    'IDP_PENDIENTE','admin','consultor',ARRAY['usuarios.consultar','catalogo.consultar']),
                    (101,'Otro alcance','ambito@example.invalid',11,'alcance','invitado','invitar',
                    'IDP_PENDIENTE','admin','planificador',ARRAY['requerimientos.consultar']);
                UPDATE pacc.usuario SET pendiente=NULL,sujeto='nuevo',revision=revision+1,
                    resultado='INVITACION_ENVIADA' WHERE emisor IN ('ensayo','alcance');
                COMMIT;
            """, "pacc_app")
            with self.assertRaises(subprocess.CalledProcessError):
                db.sql("BEGIN;\n" + down + "\nCOMMIT;")
            self.assertEqual(db.sql("SELECT tableoid::regclass,rol_inicial FROM pacc.usuario WHERE emisor='ensayo'"),
                             "institucion_101.usuario|consultor")
            db.sql("UPDATE pacc.rol_delegable SET permisos=array_remove(permisos,'catalogo.consultar') "
                   "WHERE rol='consultor'")
            self.assertEqual(db.sql("SELECT ambito_inicial FROM pacc.usuario WHERE emisor='alcance'"), "departamento")
            db.sql("UPDATE pacc.rol_delegable SET ambito='institucion' WHERE rol='planificador'")
            result = db.sql(context + """
                UPDATE pacc.usuario SET estado='activo',revision=revision+1,actor='nuevo',resultado='ACCESO_ACTIVADO'
                WHERE emisor IN ('ensayo','alcance')
                RETURNING estado,rol,cardinality(permisos),rol_inicial IS NULL,ambito_inicial IS NULL,resultado;
                COMMIT;
            """, "pacc_app")
            self.assertEqual(result.splitlines(), ["activo|sin_rol|0|t|t|ACCESO_SIN_ASIGNACION"] * 2)
            temporal = migrate.MIGRATIONS / "047_claves_temporales.sql"
            db.sql("BEGIN;\n" + temporal.with_suffix(".down.sql").read_text(encoding="utf8") + "\nCOMMIT;")
            edit = migrate.MIGRATIONS / "043_editar_acceso_inicial.sql"
            db.sql("BEGIN;\n" + edit.with_suffix(".down.sql").read_text(encoding="utf8") + "\n" + down +
                   "\n" + migration.read_text(encoding="utf8") + "\n" + edit.read_text(encoding="utf8") + "\nCOMMIT;")
            db.sql("BEGIN;\n" + temporal.read_text(encoding="utf8") + "\nCOMMIT;")
            self.assertEqual(db.sql("SELECT estado,rol,revision FROM pacc.usuario WHERE emisor='ensayo'"),
                             "activo|sin_rol|3")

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
                    self.check_temporary(db, browser, issuer, mailbox)
                browser.close()

    def check_flow(self, db, browser, issuer, mailbox, directory, grants):
        self.assertEqual([(u["tenantId"], u["nombre"], u["rol"]) for u in self.request()],
                         [(101, "Lucía Tejada", "planificador")])
        self.assertEqual(db.sql("SELECT nombre FROM pacc.usuario WHERE tenant_id=202"), "Rafael Pardo")
        other = db.sql("SELECT usuario_id FROM pacc.usuario WHERE tenant_id=202")
        self.request(USERS + "/" + other, 404)
        email = "usuario@example.invalid"
        payload = {"correo": email, "nombre": "Nora Duarte", "departamentoId": 11}
        for department in (22, 13, 999):
            self.request(USERS + "/clave", 422, payload | {"departamentoId": department}, "POST")
        self.request(USERS + "/clave", 400, payload | {"rol": "administrador"}, "POST")
        self.request(USERS, 400, payload, "POST")
        # Una invitación en curso anterior a 047 conserva el reintento y el enlace de correo.
        legacy = db.sql(f"""BEGIN;
            SET LOCAL pacc.ip='127.0.0.1';
            SET LOCAL pacc.correlacion='legado';
            SET LOCAL pacc.tenant_id='101';
            INSERT INTO pacc.usuario(tenant_id,nombre,correo,departamento_id,emisor,estado,pendiente,resultado,actor)
            VALUES (101,'Nora Duarte','usuario@example.invalid',11,'{issuer}','invitado','invitar',
                'IDP_PENDIENTE','admin') RETURNING usuario_id;
            COMMIT;""", "pacc_app")
        invited = self.request(USERS + "/" + legacy + "/acciones", 200,
                               {"accion": "reintentar", "revisionEsperada": 1}, "POST")
        self.assertFalse(invited["altaTemporal"])
        self.assertEqual(invited["departamento"], "D1 - Departamento A1")
        self.assertEqual((invited["estado"], invited["resultado"]), ("invitado", "INVITACION_ENVIADA"))
        self.assertFalse({"emisor", "sujeto", "cuenta", "revocadoHasta"} & invited.keys())
        self.request(USERS + "/clave", 409, payload, "POST")
        resource = USERS + "/" + str(invited["id"])
        # Una invitación anterior sin selección admite asignación y retirada con el enlace original.
        access = {"rol": "consultor", "permisos": ["usuarios.consultar"], "revisionEsperada": invited["revision"],
                  "ambitoEsperado": "departamento"}
        saved = self.request(resource + "/acceso-inicial", 200, access, "PUT", offline=True)
        self.assertEqual((saved["estado"], saved["rol"], saved["permisos"], saved["accesoInicial"]["rol"]),
                         ("invitado", "sin_rol", [], "consultor"))
        self.request(resource + "/acceso-inicial", 409, access, "PUT")
        self.request(USERS + "/" + other + "/acceso-inicial", 404, access, "PUT")
        cleared = self.request(resource + "/acceso-inicial", 200, {
            "rol": "sin_rol", "permisos": [], "revisionEsperada": saved["revision"], "ambitoEsperado": None}, "PUT")
        self.assertNotIn("accesoInicial", cleared)
        self.assertEqual(cleared["resultado"], "ACCESO_RETIRADO")
        self.assertEqual(read(mailbox + "/api/v1/messages")["total"], 1)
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
        self.request(USERS + "/clave", 422, payload | {"departamentoId": 12}, "POST")
        self.request(USERS + "/clave", 403, payload | {"accesoInicial": {
            "rol": "consultor", "permisos": ["usuarios.consultar"]}}, "POST")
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

    def check_temporary(self, db, browser, issuer, mailbox):
        email = "inicial@example.invalid"
        access = {"rol": "consultor", "permisos": ["usuarios.consultar"]}
        payload = {"nombre": "Acceso inicial", "correo": email, "departamentoId": 11, "accesoInicial": access}
        for role, permissions in [("administrador", ["usuarios.administrar"]), ("sin_rol", []),
                                  ("consultor", []), ("consultor", ["usuarios.consultar"] * 2),
                                  ("planificador", ["requerimientos.editar"]), ("consultor", ["planes.consultar"])]:
            self.request(USERS + "/clave", 422, payload | {"accesoInicial": {"rol": role, "permisos": permissions}}, "POST")
        self.assertFalse(any(row["correo"] == email for row in self.request()))
        self.assertEqual(read(mailbox + "/api/v1/messages")["total"], 2)

        def confirm(preview):
            return {"guardada": True, "referencia": preview["referencia"]}

        preview = self.request(USERS + "/clave", 200, payload, "POST", offline=True)
        proof = confirm(preview)
        self.request(USERS, 422, proof | {"guardada": False}, "POST", offline=True)
        self.request(USERS, 400, proof | {"correo": "otra@example.invalid"}, "POST", offline=True)
        pending = self.request(USERS, 202, proof, "POST", offline=True)
        self.request(USERS, 409, proof, "POST", offline=True)
        self.assertTrue(pending["altaTemporal"])
        with self.assertRaises(subprocess.CalledProcessError):
            db.sql("BEGIN;\n" + (migrate.MIGRATIONS / "047_claves_temporales.down.sql").read_text(encoding="utf8") +
                   "\nCOMMIT;")
        self.assertEqual((pending["estado"], pending["pendiente"], pending["accesoInicial"]),
                         ("invitado", "temporal", access))
        path = USERS + "/" + str(pending["id"])
        self.request(path + "/acceso-inicial", 409, access | {"ambitoEsperado": "departamento", "revisionEsperada": pending["revision"]}, "PUT")
        for action in ("reintentar", "invitar"):
            self.request(path + "/acciones", 409, {
                "accion": action, "revisionEsperada": pending["revision"]}, "POST")
        replacement = self.request(path + "/clave", 200, {"revisionEsperada": pending["revision"]}, "POST")
        pending = self.request(path + "/restablecer", 200, confirm(replacement), "POST")
        self.assertIsNone(pending["pendiente"])
        self.assertEqual(pending["resultado"], "CAMBIO_REQUERIDO")
        self.assertNotIn("claveTemporal", pending)
        self.request(path + "/acciones", 409, {"accion": "invitar", "revisionEsperada": pending["revision"]}, "POST")
        self.assertIsNone(sign_in(browser, issuer, email, replacement["claveTemporal"], new_password=""))
        address = issuer.replace("/realms/", "/admin/realms/") + "/users?exact=true&" + urlencode({"email": email})
        [identity] = read(Request(address, headers={"Authorization": "Bearer " + self.access}))
        self.assertFalse(identity["emailVerified"])
        self.assertIn("UPDATE_PASSWORD", identity["requiredActions"])
        obsolete = self.request(path + "/clave", 200, {"revisionEsperada": pending["revision"]}, "POST")
        route = path + "/acceso-inicial"
        revision = {"revisionEsperada": pending["revision"], "ambitoEsperado": "departamento"}
        for role, actions in [("planificador", ["requerimientos.editar"]), ("director", ["usuarios.consultar"] * 2),
                              ("administrador", ["usuarios.administrar"]), ("consultor", []),
                              ("sin_rol", ["usuarios.consultar"])]:
            self.request(route, 422, revision | {"rol": role, "permisos": actions}, "PUT")
        self.assertEqual(self.request(path), pending)
        revised = {"rol": "director", "permisos": ["usuarios.consultar", "requerimientos.consultar"]}
        self.request(route, 422, revised | {"revisionEsperada": pending["revision"]}, "PUT")
        db.sql("UPDATE pacc.rol_delegable SET ambito='institucion' WHERE rol='director'")
        self.request(route, 409, revision | revised, "PUT")
        self.assertEqual(self.request(path), pending)
        db.sql("UPDATE pacc.rol_delegable SET ambito='departamento' WHERE rol='director'")
        pending = self.request(route, 200, revision | revised, "PUT", offline=True)
        self.assertEqual((pending["rol"], pending["permisos"], pending["accesoInicial"]), ("sin_rol", [], revised))
        self.assertEqual(pending["revision"], revision["revisionEsperada"] + 1)
        self.assertEqual(self.request(path), pending)
        self.request(path + "/restablecer", 409, confirm(obsolete), "POST")
        self.assertEqual(read(mailbox + "/api/v1/messages")["total"], 2)
        password = secrets.token_hex(24)
        self.tokens["invitado"] = sign_in(browser, issuer, email, replacement["claveTemporal"],
                                           new_password=password)["access_token"]
        self.assertEqual(self.request(path)["estado"], "invitado")
        with ThreadPoolExecutor(max_workers=2) as pool:
            sessions = list(pool.map(lambda _: self.request(SESSION, user="invitado"), range(2)))
        for session in sessions:
            self.assertEqual((session["rol"], session["departamentoId"]), ("director", 11))
            self.assertCountEqual(session["permisos"], ["sesion.consultar", *revised["permisos"]])
        active = self.request(path)
        self.assertEqual(active["revision"], pending["revision"] + 1)
        self.assertNotIn("accesoInicial", active)
        for row in (pending, active):
            self.request(route, 409, access | {"ambitoEsperado": "departamento", "revisionEsperada": row["revision"]}, "PUT")
        self.assertEqual(self.request(path), active)
        self.request(path, user="invitado")
        events = db.sql("SELECT accion FROM pacc.evento_auditoria WHERE tenant_id=101 AND entidad='permisos' "
                        f"AND clave='{pending['id']}' ORDER BY revision")
        self.assertEqual(events.splitlines(), ["ACCESO_PREVISTO", "ACCESO_ACTUALIZADO", "PERMISOS_ASIGNADOS"])
        self.request(path + "/clave", 409, {"revisionEsperada": active["revision"]}, "POST")
        trace = db.sql("SELECT json_agg(e) FROM pacc.evento_auditoria e")
        self.assertFalse(any(s in trace for s in (email, password, replacement["claveTemporal"], preview["claveTemporal"])))
        cancel = self.request(USERS + "/clave", 200, payload | {"correo": "cancelada@example.invalid"}, "POST", offline=True)
        failed = self.request(USERS, 202, confirm(cancel), "POST", offline=True)
        closed = self.request(USERS + "/" + str(failed["id"]) + "/acciones", 202, {
            "accion": "desactivar", "revisionEsperada": failed["revision"]}, "POST", offline=True)
        self.assertEqual((closed["estado"], closed["rol"], closed["permisos"]), ("desactivado", "sin_rol", []))
        self.assertNotIn("accesoInicial", closed)
        self.request(USERS + "/" + str(closed["id"]) + "/acceso-inicial", 409,
                     access | {"ambitoEsperado": "departamento", "revisionEsperada": closed["revision"]}, "PUT")


if __name__ == "__main__":
    unittest.main()

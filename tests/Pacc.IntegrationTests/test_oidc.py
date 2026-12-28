"""SEC-01-01. Keycloak temporal, usuarios de ensayo y API en puertos efímeros."""
import base64
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from threading import Thread
import unittest
from urllib.error import HTTPError, URLError
from uuid import uuid4
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request

ROOT = Path(__file__).resolve().parents[2]
sys.path.extend([str(ROOT / "infra"), str(ROOT / "tests/Pacc.ContractTests")])
sys.path.append(str(ROOT / ".local/python"))
from playwright.sync_api import sync_playwright
import dev
from local_db import database
from test_contract import get, server, local_url, theme_endpoints

SESSION = "/api/v1/sesion"
ORIGIN = "http://localhost:5173"
RETORNOS = {}
CLIENT = "pacc-spa"


def retirar(*args):
    # Conservar el error principal si también falla Docker durante la limpieza.
    anterior = sys.exc_info()[1]
    try:
        subprocess.run(["docker", *args], check=True, stdout=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        if anterior is None:
            raise
        print("No se pudo completar la limpieza del ensayo de Keycloak", file=sys.stderr)


@contextmanager
def proveedor_local(image, config, api):
    # Solo en el ensayo optativo. Mismos JAR de Compose, sin iniciar el contenedor
    # ni incluir en él el realm efímero. La JVM del host evita la virtualización de Java.
    with tempfile.TemporaryDirectory(prefix="pacc-kc-") as tmp:
        home = Path(tmp)
        source = subprocess.check_output(["docker", "create", "--network", "none", image], text=True).strip()
        try:
            subprocess.run(["docker", "cp", source + ":/opt/keycloak/.", str(home)], check=True)
        finally:
            retirar("rm", source)
        # Invocar la JVM directamente permite cerrar y esperar exactamente al proceso iniciado.
        # Las opciones proceden de bin/kc.sh de la versión fijada en Compose.
        executable = Path(os.environ["JAVA_HOME"]) / "bin" / ("java.exe" if os.name == "nt" else "java")
        java = [
            str(executable), "-Xms64m", "-Xmx512m", "-XX:TieredStopAtLevel=1", "-XX:ActiveProcessorCount=2",
            "-Dfile.encoding=UTF-8", "-Duser.language=en", "-Duser.country=US",
            f"-Dkc.home.dir={home}", f"-Djboss.server.config.dir={home / 'conf'}",
            "-Djava.util.logging.manager=org.jboss.logmanager.LogManager", "-Dpicocli.disable.closures=true",
            "-Djava.util.concurrent.ForkJoinPool.common.threadFactory=io.quarkus.bootstrap.forkjoin.QuarkusForkJoinWorkerThreadFactory",
            *[f"--add-opens=java.base/java.{package}=ALL-UNNAMED"
              for package in ("util", "util.concurrent", "security", "lang")],
            "--enable-native-access=ALL-UNNAMED", "-cp", str(home / "lib/quarkus-run.jar"),
            "io.quarkus.bootstrap.runner.QuarkusEntryPoint",
        ]
        env = {k: os.environ[k] for k in ("PATH", "JAVA_HOME", "HOME", "TEMP", "TMP", "TMPDIR", "SystemRoot")
               if k in os.environ}
        subprocess.run([*java, "build", "--db=dev-file"], cwd=home, env=env, check=True)
        shutil.copytree(ROOT / "infra/keycloak/pacc", home / "themes/pacc")
        imports = home / "data/import"
        imports.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(config, imports / "pacc-realm.json")
        origin = local_url()
        while origin == api:
            origin = local_url()
        command = [*java, "start", "--optimized", "--http-enabled=true", "--hostname-strict=false",
                   "--cache=local", "--http-host=127.0.0.1", f"--http-port={urlsplit(origin).port}",
                   "--import-realm", "--spi-theme--default=pacc"]
        with subprocess.Popen(command, env=env | {"PACC_API": api + "/api/v1"}, cwd=home,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
            try:
                yield origin, server
            finally:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        server.kill()


@contextmanager
def proveedor_docker(image, config, api, network):
    container = subprocess.check_output([
        "docker", "run", "--rm", "-d", "-p", "127.0.0.1::8080",
        *(["--network", network] if network else []),
        "-e", "PACC_API=" + api + "/api/v1",
        "-v", f"{ROOT / 'infra/keycloak/pacc'}:/opt/keycloak/themes/pacc:ro",
        "-v", f"{config}:/opt/keycloak/data/import/pacc-realm.json:ro",
        image, "start-dev", "--import-realm", "--spi-theme--default=pacc"
    ], text=True).strip()
    try:
        address = subprocess.check_output(["docker", "port", container, "8080/tcp"], text=True).strip()
        yield "http://" + address, None
    finally:
        retirar("stop", container)


class Retorno(BaseHTTPRequestHandler):
    def log_message(self, *_):
        # La URL de retorno contiene datos de la sesión. No registrarla.
        pass

    def do_GET(self):
        self.send_response(200 if self.path.partition("?")[0] == "/callback" else 404)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", "0")
        self.end_headers()


@contextmanager
def retorno_temporal():
    # El navegador sigue el 302 de Keycloak. No depender de un portal en localhost:5173.
    with ThreadingHTTPServer(("127.0.0.1", 0), Retorno) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/callback"
        finally:
            server.shutdown()
            worker.join()


@contextmanager
def keycloak(folder, passwords, configure=None, network=None):
    with retorno_temporal() as callback, emisor(folder, passwords, configure, network, callback) as issuer:
        RETORNOS[issuer] = callback
        try:
            yield issuer
        finally:
            RETORNOS.pop(issuer, None)


@contextmanager
def emisor(folder, passwords, configure, network, callback):
    # Usar la misma imagen fijada en Compose y un realm sin datos persistentes.
    image = subprocess.check_output(dev.COMPOSE + ["config", "--images", "keycloak"],
                                    cwd=ROOT, text=True).strip()
    realm = dev.build_realm(passwords)
    realm["accessTokenLifespan"] = 12
    if configure is not None:
        configure(realm)
    client = next(item for item in realm["clients"] if item["clientId"] == CLIENT)
    client["redirectUris"].append(callback)
    config = folder / "pacc-realm.json"
    config.write_text(json.dumps(realm))
    api = local_url()
    local = os.getenv("PACC_TEST_KC_NATIVO") == "1" and network is None
    provider = proveedor_local(image, config, api) if local else proveedor_docker(image, config, api, network)
    with provider as (origin, process):
        issuer = origin + "/realms/pacc"
        for _ in range(90):
            if process is not None and process.poll() is not None:
                raise RuntimeError(f"Keycloak local no arrancó, código {process.returncode}")
            try:
                with dev.HTTP.open(issuer + "/.well-known/openid-configuration", timeout=2) as response:
                    if json.load(response)["issuer"] == issuer:
                        break
            except (URLError, OSError):
                time.sleep(1)
        else:
            raise RuntimeError("Keycloak no respondió en el entorno de ensayo")
        theme_endpoints[issuer] = api
        try:
            yield issuer
        finally:
            theme_endpoints.pop(issuer, None)


def sign_in(browser, issuer, username, password, second_factor=None, new_password=None, device=None):
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    endpoint = issuer + "/protocol/openid-connect/"
    callback = RETORNOS[issuer]
    common = {"client_id": CLIENT, "redirect_uri": callback}
    params = common | {"response_type": "code", "scope": "openid", "state": state,
                       "code_challenge": challenge, "code_challenge_method": "S256"}
    page = browser.new_page()
    step, responses = "autorización", []
    try:
        # Conservar solo códigos HTTP de navegación. Las URLs y los errores del
        # navegador pueden incluir parámetros de autorización o datos de prueba.
        page.on("response", lambda response: responses.append(response.status)
                if response.request.is_navigation_request() else None)
        page.goto(endpoint + "auth?" + urlencode(params), wait_until="domcontentloaded")
        if not page.url.startswith(issuer + "/"):
            raise RuntimeError("Emisor inesperado")
        step = "tema"
        page.locator('main[data-portal="pacc"]').wait_for(timeout=8000)
        step = "formulario"
        page.locator("#username").fill(username)
        page.locator("#password").fill(password)
        step = "envío"
        page.locator("#kc-login").click()
        if new_password is not None:
            step = "cambio de clave"
            page.locator("#password-new").wait_for(timeout=10000)
            if (page.locator("#password-new").get_attribute("placeholder") != "Distinta de la temporal"
                    or "distinta de la temporal" in page.locator(".access-panel").inner_text().lower()):
                raise RuntimeError("La ayuda para la nueva contraseña debe estar dentro del campo")
            if not new_password:
                return None
            page.locator("#password-new").fill(new_password)
            page.locator("#password-confirm").fill(new_password)
            page.locator("#kc-passwd-update-form button.primary").click()
        if second_factor:
            step = "segundo factor"
            page.locator("#otp").wait_for(timeout=10000)
            if (page.locator("html").get_attribute("lang") != "es"
                    or page.locator("main.access .identity-step #otp").count() != 1):
                raise AssertionError("Segundo factor fuera del tema de PACC")
            if device:
                page.set_viewport_size({"width": 320, "height": 740})
                choice = page.get_by_role("radio", name=device, exact=True)
                choice.press("Space")
                if not choice.is_checked() or not page.evaluate("document.documentElement.scrollWidth <= innerWidth"):
                    raise AssertionError("Selección del segundo factor no disponible")
            code = second_factor()
            if code is None:
                page.locator("#kc-login").click()
                page.get_by_text("El código de verificación no es válido.", exact=True).wait_for(timeout=5000)
                if page.url.startswith(callback):
                    raise RuntimeError("Se concedió acceso antes del segundo factor")
                return None
            page.locator("#otp").fill(code)
            page.locator("#kc-login").click()
        step = "retorno"
        page.wait_for_url(callback + "**", timeout=10000)
        redirect = page.url
    except Exception as exc:
        error = type(exc).__name__
        raise RuntimeError(f"Keycloak no completó el inicio de sesión de ensayo "
                           f"({step}, {error}, HTTP {responses[-5:]})") from None
    finally:
        page.close()
    if redirect.partition("?")[0] != callback:
        raise RuntimeError("Destino de retorno inesperado")
    result = parse_qs(urlsplit(redirect).query)
    if result.get("state") != [state] or "code" not in result:
        raise RuntimeError("El proveedor no confirmó el acceso")
    exchange = common | {"grant_type": "authorization_code", "code": result["code"][0],
                         "code_verifier": verifier}
    with dev.HTTP.open(endpoint + "token", urlencode(exchange).encode(), timeout=10) as response:
        return json.load(response)


class Oidc(unittest.TestCase):
    def test_retorno_aislado(self):
        with retorno_temporal() as callback, retorno_temporal() as otro:
            self.assertNotEqual(callback, otro)
            self.assertEqual(urlsplit(callback).hostname, "127.0.0.1")
            with dev.HTTP.open(callback + "?prueba=1", timeout=2) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), b"")
                self.assertEqual(response.headers["Cache-Control"], "no-store")
            with self.assertRaises(HTTPError) as error:
                dev.HTTP.open(otro + "-incorrecto", timeout=2)
            with error.exception as response:
                self.assertEqual(response.code, 404)

    def test_session(self):
        passwords = {k: secrets.token_hex(24) for k in ("USER_A", "USER_B", "ADMIN_A", "PLATFORM")}
        dev.LOCAL.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as temp:
            folder = Path(temp)
            # Simular un volumen inicializado antes de que el realm declarara su tema.
            with keycloak(folder, passwords, lambda realm: realm.pop("loginTheme")) as issuer, \
                    database() as db, sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=os.environ.get("PACC_BROWSER") or None)
                self.apariencia(browser, issuer)
                self.conflicto(browser, issuer, passwords)
                members = json.loads((ROOT / "tests/Fixtures/membresias.json").read_text(encoding="utf-8"))
                members["emisor"] = issuer
                grants = folder / "membresias.json"
                grants.write_text(json.dumps(members))
                config = {"Oidc__Issuer": issuer, "Oidc__Audience": "pacc-api", "Oidc__ClientId": CLIENT,
                          "ConnectionStrings__Pacc": db.connection_string,
                          "Oidc__Origin": ORIGIN, "Oidc__MembershipsPath": str(grants),
                          "NO_PROXY": "localhost,127.0.0.1"}
                with server("Development", config) as base, server(
                        "Development", config | {"Oidc__Audience": "otro"}) as wrong:
                    for origin, expected in [(ORIGIN, ORIGIN), ("http://otro.invalid", None)]:
                        preflight = Request(base + SESSION, method="OPTIONS", headers={
                            "Origin": origin, "Access-Control-Request-Method": "GET",
                            "Access-Control-Request-Headers": "Authorization"})
                        with dev.HTTP.open(preflight, timeout=5) as reply:
                            self.assertEqual(reply.headers.get("Access-Control-Allow-Origin"), expected)
                    for user, key, index, department in (
                            ("planificador-b", "USER_B", 1, "D1 - Departamento B1"),
                            ("admin-a", "ADMIN_A", 2, None),
                            ("planificador-a", "USER_A", 0, "D1 - Departamento A1")):
                        result = sign_in(browser, issuer, user, passwords[key])
                        token = result["access_token"]
                        entry = "institucion.B" if key == "USER_B" else "institucion.A"
                        if os.getenv("PACC_GATEWAY") == "1":
                            self.assertEqual(get(base, SESSION, token)[0], 403)
                            self.assertEqual(get(base, SESSION, token, "plataforma")[0], 403)
                            self.assertEqual(get(base, SESSION, token, "institucion.AUSENTE")[0], 403)
                        status, _, data = get(base, SESSION + "?tenantId=999&rol=administrador", token, entry)
                        self.assertEqual(status, 200)
                        self.assertEqual(data, members["miembros"][index] | {"departamento": department})
                    self.seleccion(base, issuer, token)
                    # El nombre de B coincide con el código que identifica a A al entrar por su nombre completo.
                    db.sql("UPDATE pacc.institucion SET nombre='A' WHERE tenant_id=202")
                    self.assertEqual(db.sql("SELECT pacc.codigo_acceso('Institución A')"), "A")
                    self.assertEqual(get(base, SESSION, token, "institucion.A")[0], 200)
                    self.assertEqual(get(base, SESSION, token, "institucion.B")[0], 403)
                    self.assertEqual(get(wrong, SESSION, token)[0], 401)
                    self.assertEqual(get(base, SESSION, result["id_token"])[0], 401)
                    members["miembros"][0]["permisos"].remove("sesion.consultar")
                    grants.write_text(json.dumps(members))
                    status, _, data = get(base, SESSION, token, entry)
                    self.assertEqual(status, 403)
                    self.assertEqual(data["code"], "PERMISO_INSUFICIENTE")
                    self.assertFalse(token in json.dumps(data))
                    time.sleep(result["expires_in"] + 1)
                    status, _, data = get(base, SESSION, token)
                    self.assertEqual(status, 401)
                    self.assertEqual(data["code"], "SESION_REQUERIDA")

    def test_cierre(self):
        passwords = {k: secrets.token_hex(24) for k in ("USER_A", "USER_B", "ADMIN_A", "OIDC_USERS")}
        dev.LOCAL.mkdir(exist_ok=True)

        def cerrar(base, token, esperado, sufijo="", datos=None):
            headers = {"Authorization": "Bearer " + token} if token else {}
            peticion = Request(base + SESSION + "/cerrar" + sufijo, method="POST", headers=headers, data=datos)
            try:
                respuesta = dev.HTTP.open(peticion, timeout=16)
            except HTTPError as error:
                respuesta = error
            with respuesta:
                self.assertEqual(respuesta.status, esperado)
                self.assertNotIn(token or "Bearer", respuesta.read().decode())
                if esperado == 204:
                    self.assertEqual(respuesta.headers.get("Cache-Control"), "no-store")

        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as temp, database() as db:
            folder = Path(temp)
            db.reapply("050_cierre_sesion")
            with keycloak(folder, passwords, lambda realm: realm.update(accessTokenLifespan=180)) as issuer, \
                    sync_playwright() as playwright:
                directory = json.loads((ROOT / "tests/Fixtures/membresias.json").read_text(encoding="utf-8"))
                directory["emisor"] = issuer
                grants = folder / "membresias.json"
                grants.write_text(json.dumps(directory))
                config = {"Oidc__Issuer": issuer, "Oidc__Audience": "pacc-api", "Oidc__ClientId": CLIENT,
                          "ConnectionStrings__Pacc": db.connection_string, "Oidc__Origin": ORIGIN,
                          "Oidc__MembershipsPath": str(grants), "NO_PROXY": "localhost,127.0.0.1"}
                with server("Development", config | {"Oidc__UsersSecret": passwords["OIDC_USERS"]}) as base, \
                        server("Development", config | {"Oidc__UsersSecret": ""}) as sin_proveedor:
                    browser = playwright.chromium.launch(channel=os.environ.get("PACC_BROWSER") or None)
                    primero, otro = [sign_in(browser, issuer, "planificador-a", passwords["USER_A"])["access_token"]
                                     for _ in range(2)]
                    browser.close()
                    entrada = "institucion.A"
                    self.assertEqual(get(base, SESSION, primero, entrada)[0], 200)
                    cerrar(base, None, 401)
                    cerrar(base, primero, 400, "?sesion=otra")
                    cerrar(base, primero, 400, datos=b'{"sesion":"otra"}')
                    self.assertEqual(get(base, SESSION, primero, entrada)[0], 200)
                    # Incluso sin el proveedor se corta el acceso en todos los servicios.
                    cerrar(sin_proveedor, primero, 503)
                    for destino in (SESSION, "/api/v1/requerimientos", "/api/v1/compras/modalidades", "/api/v1/avisos"):
                        self.assertEqual(get(base, destino, primero, entrada)[0], 403, destino)
                    self.assertEqual(get(base, SESSION, otro, entrada)[0], 200)
                    cerrar(base, primero, 204)
                    cerrar(base, primero, 204)
                    self.assertEqual(db.sql("SELECT count(*) FROM pacc.sesion_cerrada"), "1")
                    self.assertEqual(get(base, SESSION, primero, entrada)[0], 403)
                    self.assertEqual(get(base, SESSION, otro, entrada)[0], 200)
                    self.assertEqual(db.sql("SELECT has_table_privilege('pacc_app','pacc.sesion_cerrada','SELECT')"), "f")

    def apariencia(self, browser, issuer):
        # El formulario no recibe un identificador de cuenta para decidir su apariencia.
        page = browser.new_page(color_scheme="dark")
        # Observar el primer fotograma del formulario aunque el recurso del tema se demore.
        page.add_init_script("""requestAnimationFrame(function first() {
            if (!document.querySelector('#kc-form-login')) return requestAnimationFrame(first);
            window.firstScheme = getComputedStyle(document.documentElement).colorScheme;
        });""")

        def slow_script(route):
            time.sleep(0.35)
            route.continue_()

        page.route("**/access.js", slow_script)
        try:
            for theme, expected in [(None, "light"), ("auto", "light"), ("light", "light"),
                                    ("dark", "dark"), ("system", "dark")]:
                params = {"client_id": CLIENT, "redirect_uri": RETORNOS[issuer], "response_type": "code",
                          "scope": "openid", "state": secrets.token_urlsafe(32), "pacc_entrada": "plataforma",
                          "code_challenge": secrets.token_urlsafe(32), "code_challenge_method": "S256"}
                if theme:
                    params["pacc_tema"] = theme
                page.emulate_media(color_scheme="dark")
                page.goto(issuer + "/protocol/openid-connect/auth?" + urlencode(params))
                page.locator('main[data-entry="platform"]').wait_for(timeout=8000)
                logo = page.get_by_role("img", name="PACC", exact=True)
                self.assertEqual(logo.count(), 1)
                self.assertEqual(logo.evaluate("image => [image.width, image.height, image.naturalWidth]"), [64, 64, 128])
                self.assertEqual(page.locator('.brand svg').count(), 0)
                self.assertEqual(page.locator('link[rel="icon"][href*="pacc-09-v2-"]').count(), 3)
                self.assertEqual(page.locator('link[rel="apple-touch-icon"]').count(), 1)
                self.assertEqual(page.locator('main a:not(#restart)').count(), 0)
                self.assertEqual(page.locator("#institution").count(), 0)
                self.assertTrue(page.locator("#description").is_hidden())
                self.assertEqual(page.locator("#username[placeholder], #password[placeholder]").count(), 0)
                self.assertTrue(page.get_by_label("Usuario o correo electrónico").is_visible())
                self.assertTrue(page.get_by_label("Contraseña", exact=True).is_visible())
                page.wait_for_function("!!window.firstScheme", timeout=3000)
                self.assertEqual(page.evaluate("window.firstScheme"), expected)
                self.assertEqual(page.evaluate("getComputedStyle(document.documentElement).colorScheme"), expected)
                page.emulate_media(color_scheme="light")
                if theme == "system":
                    page.wait_for_function("document.documentElement.dataset.theme === 'light'", timeout=3000)
                self.assertEqual(page.evaluate("getComputedStyle(document.documentElement).colorScheme"),
                                 "dark" if theme == "dark" else "light")
            # Una solicitud incompleta también debe usar el diseño y la recuperación del portal.
            error_page = page.goto(issuer + "/protocol/openid-connect/auth")
            self.assertEqual(error_page.status, 400)
            page.locator("#kc-error-message").wait_for(timeout=5000)
            self.assertEqual(page.locator("html").get_attribute("lang"), "es")
            self.assertIn("No se pudo completar el acceso", page.locator("h1").inner_text())
            self.assertEqual(page.locator("main.access .access-scene").count(), 1)
            self.assertEqual(page.locator("#keycloak-bg, #kc-header-wrapper").count(), 0)
            self.assertEqual(page.locator(".portal-return").inner_text(), "Volver al acceso")
            brand = page.get_by_role("img", name="PACC", exact=True)
            brand.wait_for(timeout=5000)
            self.assertIn("PACC", page.title())
            self.assertEqual(brand.evaluate("img => [img.width, img.height, img.naturalWidth]"), [64, 64, 128])
            self.assertEqual(page.locator('link[rel="icon"][href*="pacc-09-v2-"]').count(), 3)
            page.set_viewport_size({"width": 320, "height": 690})
            self.assertEqual(brand.evaluate("img => [img.width, img.height]"), [48, 48])
            page.route("**/brand/pacc-09-v2-128.png", lambda route: route.abort())
            page.reload()
            page.locator(".access-scene .brand-name").wait_for(timeout=5000)
            self.assertEqual(page.locator(".access-scene .brand").inner_text(), "PACC")
        finally:
            page.close()

    def conflicto(self, browser, issuer, passwords):
        # Dos formularios abiertos antes del primer acceso reproducen el cambio de identidad en otra pestaña.
        context = browser.new_context(viewport={"width": 320, "height": 760})
        try:
            def abrir(plataforma):
                page = context.new_page()
                params = {"client_id": CLIENT, "redirect_uri": RETORNOS[issuer], "response_type": "code",
                          "scope": "openid", "prompt": "login", "state": secrets.token_urlsafe(32),
                          "code_challenge": secrets.token_urlsafe(32), "code_challenge_method": "S256"}
                if plataforma:
                    params.update(pacc_entrada="plataforma", pacc_tema="dark")
                page.goto(issuer + "/protocol/openid-connect/auth?" + urlencode(params))
                return page

            def iniciar(page, name, key):
                page.locator("#username").fill(name, timeout=5000)
                page.locator("#password").fill(passwords[key])
                page.locator("#kc-login").click()

            first = abrir(False)
            second = abrir(True)
            iniciar(first, "planificador-a", "USER_A")
            first.wait_for_url(RETORNOS[issuer] + "**", timeout=6000)
            iniciar(second, "plataforma", "PLATFORM")
            for selector, title in [("#previous-session", "Hay otra sesión abierta"),
                                    ("#kc-logout", "Cerrar sesión"),
                                    ("#kc-info-message", "Estado del acceso")]:
                second.locator(selector).wait_for(timeout=6000)
                second.wait_for_load_state("load")
                self.assertEqual(second.locator("h1").inner_text(), title)
                self.assertEqual(second.locator("main.access").get_attribute("data-entry"), "platform")
                self.assertEqual(second.locator("html").get_attribute("data-theme"), "dark")
                self.assertEqual(second.locator(".portal-return").get_attribute("href"), ORIGIN + "/plataforma")
                self.assertTrue(second.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                self.assertNotIn("planificador-a", second.locator("body").inner_text())
                if selector != "#kc-info-message":
                    second.locator(selector).click()
            self.assertIn("sesión", second.locator("#kc-info-message").inner_text())
        finally:
            context.close()

    def seleccion(self, base, issuer, token):
        directory = "/api/v1/acceso/institucion"
        selected = "/api/v1/acceso/seleccion"
        kc = issuer.split("/realms/")[0]
        for path, origin, expected in [(directory, kc, kc), (selected, kc, None), (SESSION, kc, None),
                                       (directory, "https://otro.invalid", None)]:
            req = Request(base + path, method="OPTIONS", headers={
                "Origin": origin, "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type"})
            with dev.HTTP.open(req, timeout=5) as response:
                self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), expected)

        def post(path, body, expected, authenticated=False):
            request = Request(base + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            if authenticated:
                request.add_header("Authorization", "Bearer " + token)
            try:
                response = dev.HTTP.open(request, timeout=5)
            except HTTPError as error:
                response = error
            with response:
                self.assertEqual(response.status, expected)
                if expected == 200:
                    self.assertIn("no-store", response.headers["Cache-Control"])
                    return json.load(response)["codigo"]

        a, b = ({"referencia": str(uuid4())} for _ in range(2))
        post(directory, a | {"institucion": "A"}, 400)
        self.assertIsNone(post(directory, a | {"institucion": "A", "codigoEsperado": "B"}, 200))
        post(selected, a, 403, True)
        for ref, code in ((a, "A"), (b, "B")):
            self.assertEqual(post(directory, ref | {"institucion": "Institución " + code,
                                                   "codigoEsperado": code}, 200), code)
        post(selected, a, 401)
        post(selected, b, 403, True)
        self.assertEqual(post(selected, a, 200, True), "A")


if __name__ == "__main__":
    unittest.main()

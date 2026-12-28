"""SEC-01-02. Perfil local aislado, con identidad y datos sintéticos."""
import base64
from contextlib import contextmanager
import datetime as dt
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from urllib.error import URLError

from urllib.parse import urlencode
from test_oidc import CLIENT, RETORNOS, ROOT, SESSION, dev, get, keycloak, server, sign_in, sync_playwright
from local_db import database
import pyotp
from cryptography import x509
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def certificate(folder):
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.timezone.utc)
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "PACC ensayo")])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=1)).not_valid_after(now + dt.timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                           critical=False).sign(key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    (folder / "local.pem").write_bytes(cert.public_bytes(pem))
    (folder / "key.pem").write_bytes(key.private_bytes(
        pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


@contextmanager
def tls_endpoint(folder):
    build = "Release" if os.getenv("PACC_TEST_RELEASE") == "1" else "Debug"
    output = ROOT / "src/Pacc.Api/bin" / build / "net10.0"
    if not (output / "Pacc.Api.dll").is_file():
        raise FileNotFoundError(f"Compile la API con dotnet build Pacc.sln -c {build}")
    # .NET 10 en macOS solo admite TLS 1.3 en el cliente. Probar el mismo servidor en Linux.
    container = sys.platform == "darwin" or os.getenv("PACC_TLS_DOCKER") == "1"
    prefix = "Kestrel__Endpoints__Ensayo__"
    config = {prefix + "SslProtocols__0": "Tls13",
              prefix + "Certificate__Path": "/cert/local.pem" if container else str(folder / "local.pem"),
              prefix + "Certificate__KeyPath": "/cert/key.pem" if container else str(folder / "key.pem"),
              "PaccLocalPassword": secrets.token_hex(24), "DOTNET_ENVIRONMENT": "Production",
              "ASPNETCORE_ENVIRONMENT": "Production", "Logging__LogLevel__Default": "Warning"}
    if container:
        config[prefix + "Url"] = "https://0.0.0.0:8443"
        command = ["docker", "run", "--rm", "-d", "-p", "127.0.0.1::8443", "-w", "/app",
                   "-v", f"{output}:/app:ro", "-v", f"{folder}:/cert:ro"]
        for key in config:
            command.extend(["-e", key])
        cid = subprocess.check_output(command + ["mcr.microsoft.com/dotnet/aspnet:10.0", "dotnet", "Pacc.Api.dll"],
                                      env=os.environ | config, text=True).strip()
        try:
            address = subprocess.check_output(["docker", "port", cid, "8443/tcp"], text=True).strip()
            if not address.startswith("127.0.0.1:"):
                raise RuntimeError("La prueba TLS requiere un puerto de loopback")
            yield "https://" + address, None
        finally:
            subprocess.run(["docker", "stop", "-t", "2", cid], check=True, stdout=subprocess.DEVNULL)
        return

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"https://127.0.0.1:{sock.getsockname()[1]}"
    config[prefix + "Url"] = url
    api = subprocess.Popen(["dotnet", output / "Pacc.Api.dll"], cwd=ROOT, env=os.environ | config)
    try:
        yield url, api
    finally:
        if api.poll() is None:
            api.terminate()
            api.wait(timeout=10)


class Controls(unittest.TestCase):
    def test_tls(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            certificate(folder)
            context = ssl.create_default_context(cafile=str(folder / "local.pem"))
            context.maximum_version = context.minimum_version = ssl.TLSVersion.TLSv1_3
            client = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                 urllib.request.HTTPSHandler(context=context))
            with tls_endpoint(folder) as (url, api):
                for _ in range(60):
                    if api is not None and api.poll() is not None:
                        self.fail("No se inició Kestrel")
                    try:
                        with client.open(url + "/health", timeout=3) as response:
                            self.assertEqual(json.load(response), {"status": "alive"})
                        break
                    except OSError:
                        time.sleep(0.25)
                else:
                    self.fail("TLS 1.3 no disponible")
                context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_2
                with self.assertRaises(URLError) as rejected:
                    client.open(url + "/health", timeout=3)
                self.assertIsInstance(rejected.exception.reason, ssl.SSLError)
                self.assertIn("PROTOCOL_VERSION", rejected.exception.reason.reason)
                context.maximum_version = context.minimum_version = ssl.TLSVersion.TLSv1_3
                with client.open(url + "/health", timeout=3) as response:
                    self.assertEqual(json.load(response), {"status": "alive"})

    def test_aes_256_gcm_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "muestra.bin"
            cipher = AESGCM(AESGCM.generate_key(bit_length=256))
            data = b"EXP-DEMO-A"
            nonce = secrets.token_bytes(12)
            path.write_bytes(nonce + cipher.encrypt(nonce, data, b"101"))
            stored = path.read_bytes()
            self.assertNotIn(data, stored)
            self.assertEqual(cipher.decrypt(stored[:12], stored[12:], b"101"), data)
            with self.assertRaises(InvalidTag):
                cipher.decrypt(stored[:12], stored[12:], b"202")

    def comprobar_configuracion(self, browser, issuer, password):
        page = browser.new_page(viewport={"width": 320, "height": 740})
        params = {"client_id": CLIENT, "redirect_uri": RETORNOS[issuer], "response_type": "code", "scope": "openid",
                  "state": secrets.token_urlsafe(32), "code_challenge": secrets.token_urlsafe(32),
                  "code_challenge_method": "S256"}
        try:
            page.goto(issuer + "/protocol/openid-connect/auth?" + urlencode(params))
            page.locator("#username").fill("planificador-b")
            page.locator("#password").fill(password)
            page.locator("#kc-login").click()
            page.locator("#kc-totp-settings-form").wait_for(timeout=5000)
            page.wait_for_load_state("load")
            self.assertEqual(page.locator("h1").inner_text(), "Configurar la verificación en dos pasos")
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            self.assertEqual(page.locator("#userLabel").get_attribute("placeholder"), "Ej. Teléfono de trabajo")
            self.assertNotIn("Indica un nombre que te ayude", page.locator("main").inner_text())
            for field in ("totp", "userLabel"):
                self.assertEqual(page.locator("#" + field).evaluate("el => el.labels.length"), 1)
        finally:
            page.close()

    def test_second_factor(self):
        passwords = {key: secrets.token_hex(24) for key in ("USER_A", "USER_B", "ADMIN_A")}
        seed = secrets.token_hex(20)
        totp = pyotp.TOTP(base64.b32encode(seed.encode()).decode())
        alternate = secrets.token_hex(20)
        second = pyotp.TOTP(base64.b32encode(alternate.encode()).decode())

        def configure(realm):
            # Simula una instalación que importó las cuentas antes de activar español.
            for setting in ("internationalizationEnabled", "defaultLocale", "supportedLocales"):
                realm.pop(setting, None)
            setup = next(u for u in realm["users"] if u["username"] == "planificador-b")
            setup["requiredActions"] = ["CONFIGURE_TOTP"]
            account = next(u for u in realm["users"] if u["username"] == "admin-a")
            account["credentials"].append({
                "type": "otp", "userLabel": "PACC ensayo",
                "secretData": json.dumps({"value": seed}),
                "credentialData": json.dumps({"subType": "totp", "digits": 6, "period": 30,
                                               "counter": 0, "algorithm": "HmacSHA1"})})
            multiple = next(u for u in realm["users"] if u["username"] == "planificador-a")
            for label, value in (("Oficina", secrets.token_hex(20)), ("Móvil", alternate)):
                multiple["credentials"].append({
                    "type": "otp", "userLabel": label, "secretData": json.dumps({"value": value}),
                    "credentialData": account["credentials"][-1]["credentialData"]})

        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp:
            folder = Path(tmp)
            with keycloak(folder, passwords, configure) as issuer, database() as db, sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=os.environ.get("PACC_BROWSER") or None)
                self.comprobar_configuracion(browser, issuer, passwords["USER_B"])
                sign_in(browser, issuer, "planificador-a", passwords["USER_A"], second.now, device="Móvil")
                directory = json.loads((ROOT / "tests/Fixtures/membresias.json").read_text(encoding="utf8"))
                directory["emisor"] = issuer
                grants = folder / "membresias.json"
                grants.write_text(json.dumps(directory))
                config = {"Oidc__Issuer": issuer, "Oidc__Audience": "pacc-api", "Oidc__ClientId": "pacc-spa",
                          "ConnectionStrings__Pacc": db.connection_string,
                          "Oidc__MembershipsPath": str(grants), "NO_PROXY": "localhost,127.0.0.1"}
                with server("Development", config) as base:
                    self.assertIsNone(sign_in(browser, issuer, "admin-a", passwords["ADMIN_A"], lambda: None))
                    self.assertEqual(get(base, SESSION)[0], 401)
                    result = sign_in(browser, issuer, "admin-a", passwords["ADMIN_A"], totp.now)
                    if os.getenv("PACC_GATEWAY") == "1":
                        self.assertEqual(get(base, SESSION, result["access_token"])[0], 403)
                    status, _, session = get(base, SESSION, result["access_token"], "institucion.A")
                    self.assertEqual(status, 200)
                    self.assertEqual(session["rol"], "administrador")
                    self.assertFalse(any(s in json.dumps(session) for s in
                                         [seed, passwords["ADMIN_A"], result["access_token"]]))
                browser.close()


if __name__ == "__main__":
    unittest.main()

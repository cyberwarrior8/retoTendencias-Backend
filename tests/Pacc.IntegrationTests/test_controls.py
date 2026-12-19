"""SEC-01-02. Perfil local aislado, con identidad y datos sintéticos."""
import base64
import datetime as dt
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import tempfile
import time
import unittest
import urllib.request
from urllib.error import URLError

from test_oidc import ROOT, SESSION, dev, get, keycloak, server, sign_in, sync_playwright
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


class Controls(unittest.TestCase):
    def test_tls(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
            folder = Path(tmp)
            certificate(folder)
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.close()
            url = f"https://127.0.0.1:{port}"
            prefix = "Kestrel__Endpoints__Ensayo__"
            config = {prefix + "Url": url, prefix + "SslProtocols__0": "Tls13",
                      prefix + "Certificate__Path": str(folder / "local.pem"),
                      prefix + "Certificate__KeyPath": str(folder / "key.pem"),
                      "PaccLocalPassword": secrets.token_hex(24),
                      "DOTNET_ENVIRONMENT": "Production"}
            context = ssl.create_default_context(cafile=str(folder / "local.pem"))
            context.maximum_version = context.minimum_version = ssl.TLSVersion.TLSv1_3
            client = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                 urllib.request.HTTPSHandler(context=context))
            api = subprocess.Popen(["dotnet", "src/Pacc.Api/bin/Debug/net10.0/Pacc.Api.dll"],
                                   cwd=ROOT, env=os.environ | config)
            try:
                for _ in range(60):
                    if api.poll() is not None:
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
            finally:
                api.terminate()
                api.wait(timeout=10)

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

    def test_second_factor(self):
        passwords = {key: secrets.token_hex(24) for key in ("USER_A", "USER_B", "ADMIN_A")}
        seed = secrets.token_hex(20)
        totp = pyotp.TOTP(base64.b32encode(seed.encode()).decode())

        def configure(realm):
            account = next(u for u in realm["users"] if u["username"] == "admin-a")
            account["credentials"].append({
                "type": "otp", "userLabel": "PACC ensayo",
                "secretData": json.dumps({"value": seed}),
                "credentialData": json.dumps({"subType": "totp", "digits": 6, "period": 30,
                                               "counter": 0, "algorithm": "HmacSHA1"})})

        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp:
            folder = Path(tmp)
            with keycloak(folder, passwords, configure) as issuer, database() as db, sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=os.environ.get("PACC_BROWSER") or None)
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
                    status, _, session = get(base, SESSION, result["access_token"])
                    self.assertEqual(status, 200)
                    self.assertEqual(session["rol"], "administrador")
                    self.assertFalse(any(s in json.dumps(session) for s in
                                         [seed, passwords["ADMIN_A"], result["access_token"]]))
                browser.close()


if __name__ == "__main__":
    unittest.main()

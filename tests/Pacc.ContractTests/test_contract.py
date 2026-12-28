"""Prueba de caja negra del contrato BE-01-01. Requiere dotnet build previo."""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import subprocess
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "contracts/openapi.v1.json"
ROUTE = "/api/v1/ejemplos/requerimientos/{id}"
DOC = "/openapi/v1.json"
KEY = secrets.token_bytes(32)
HTTP = build_opener(ProxyHandler({}))


def token(subject, *, audience="pacc-contrato", lifetime=120):
    def encode(value):
        return base64.urlsafe_b64encode(value).rstrip(b"=")

    claims = {"iss": "pacc-ensayo", "aud": audience, "sub": subject,
              "exp": int(time.time()) + lifetime}
    body = encode(b'{"alg":"HS256","typ":"JWT"}') + b"." + encode(json.dumps(claims).encode())
    return (body + b"." + encode(hmac.digest(KEY, body, hashlib.sha256))).decode()


def get(base, path, bearer=None, entry=None):
    req = Request(base + path)
    if entry:
        req.add_header("X-Pacc-Entrada", entry)
    if bearer:
        req.add_header("Authorization", "Bearer " + bearer)
    try:
        response = HTTP.open(req, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        data = response.read()
        return response.status, response.headers.get_content_type(), json.loads(data) if data else None


def with_report_font(overrides):
    # Misma precedencia en ambos modos: configuración del caso, entorno y fuente de macOS.
    if any(key.lower() == "reportes__fuente" for key in overrides):
        return overrides
    font = next((value for key, value in os.environ.items() if key.lower() == "reportes__fuente"), None)
    if font is None and sys.platform == "darwin":
        font = "/System/Library/Fonts/Supplemental/Arial.ttf"
    return overrides if font is None else overrides | {"Reportes__Fuente": font}


def local_url():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{sock.getsockname()[1]}"


# Cada emisor desechable anuncia al tema la dirección de su primera API.
theme_endpoints = {}


@contextmanager
def server(environment, overrides=None):
    base = theme_endpoints.pop((overrides or {}).get("Oidc__Issuer"), None) or local_url()
    settings = with_report_font(overrides or {})
    if os.getenv("PACC_GATEWAY") == "1" and overrides is not None:
        sys.path.insert(0, str(ROOT / "infra"))
        from services import cluster
        with cluster(base, settings, environment):
            yield base
        return
    # Evitar dos claves con distinta capitalización para la misma opción de .NET.
    inherited = {key: value for key, value in os.environ.items() if key.lower() != "reportes__fuente"}
    env = inherited | {
        "DOTNET_ENVIRONMENT": environment, "ASPNETCORE_ENVIRONMENT": environment,
        "PaccLocalPassword": secrets.token_hex(24),
        "PaccContractKey": base64.b64encode(KEY).decode(),
        "Logging__LogLevel__Default": "Warning",
    } | settings
    build = "Release" if os.getenv("PACC_TEST_RELEASE") == "1" else "Debug"
    with subprocess.Popen(["dotnet", f"src/Pacc.Api/bin/{build}/net10.0/Pacc.Api.dll",
                           "--urls", base], cwd=ROOT, env=env) as process:
        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError("La API terminó antes de responder")
                try:
                    if get(base, "/health")[2] == {"status": "alive"}:
                        break
                except URLError:
                    time.sleep(0.1)
            else:
                raise TimeoutError("La API no respondió")
            yield base
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = server("Development")
        cls.base = cls.service.__enter__()
        cls.addClassCleanup(cls.service.__exit__, None, None, None)
        cls.document = get(cls.base, DOC)[2]
        cls.operation = cls.document["paths"][ROUTE]["get"]

    def test_exportacion_compras(self):
        path = "/api/v1/reportes/compras/exportar"
        ruta = self.document["paths"][path]["get"]
        self.assertEqual(ruta["security"], [{"PaccOidc": []}])
        campos = {p["name"] for p in ruta["parameters"] if p.get("required")}
        self.assertTrue({"periodoId", "formato", "corte"}.issubset(campos))
        medios = ruta["responses"]["200"]["content"]
        self.assertEqual(set(medios), {"text/csv", "application/pdf",
                                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"})
        self.assertTrue(all(m["schema"]["format"] == "binary" for m in medios.values()))
        self.assertEqual(get(self.base, path + "?periodoId=1&formato=csv")[0], 401)

    def test_documentos(self):
        paths = self.document["paths"]
        root = "/api/v1/expedientes/{id}"
        upload = paths[root + "/cargas/{referencia}/contenido"]["put"]
        download = paths[root + "/documentos/{documentoId}/versiones/{version}/contenido"]["get"]
        for body in (upload["requestBody"], download["responses"]["200"]):
            self.assertEqual(body["content"]["application/octet-stream"]["schema"]["format"], "binary")
        fields = self.document["components"]["schemas"]["Documento"]["properties"]
        self.assertTrue({"version", "estadoCarga", "estadoObjeto", "descargable", "vigencia"}.issubset(fields))
        self.assertFalse({"versionObjeto", "carpetaObjetos", "clave"}.intersection(fields))

    def test_directorio(self):
        paths = self.document["paths"]
        lookup = paths["/api/v1/acceso/institucion"]["post"]
        self.assertFalse(lookup.get("security"))
        self.assertEqual(set(lookup["responses"]), {"200", "400", "429", "503"})
        selection = paths["/api/v1/acceso/seleccion"]["post"]
        self.assertEqual(set(selection["responses"]), {"200", "401", "403", "503"})
        headers = {p["name"] for p in paths["/api/v1/sesion"]["get"]["parameters"] if p["in"] == "header"}
        self.assertIn("X-Pacc-Entrada", headers)

    def test_snapshot(self):
        self.assertEqual(self.document, json.loads(SNAPSHOT.read_text(encoding="utf-8")))
        self.assertEqual(self.operation["security"], [{"ContratoLocal": []}])
        session = self.document["paths"]["/api/v1/sesion"]["get"]
        self.assertEqual(session["security"], [{"PaccOidc": []}])
        close = self.document["paths"]["/api/v1/sesion/cerrar"]["post"]
        self.assertEqual(close["security"], [{"PaccOidc": []}])
        self.assertNotIn("requestBody", close)
        self.assertEqual(set(close["responses"]), {"204", "400", "401", "503"})
        self.assertEqual(get(self.base, "/api/v1/sesion", token("planificador-a"))[0], 401)

    def check_response(self, path, bearer, expected):
        status, media, data = get(self.base, path, bearer)
        self.assertEqual(status, expected)
        expected_type = "application/json" if status == 200 else "application/problem+json"
        self.assertEqual(media, expected_type)
        content = self.operation["responses"][str(status)]["content"][media]
        schema = content["schema"]["$ref"].split("/")[-1]
        fields = self.document["components"]["schemas"][schema]["properties"]
        self.assertEqual(set(data), set(fields))
        if status != 200:
            self.assertEqual(data["status"], status)
            self.assertEqual(data["code"], content["example"]["code"])
            self.assertTrue(data["title"])
            self.assertTrue(data["correlationId"])
        return data

    def test_health(self):
        self.assertEqual(get(self.base, "/health"), (200, "application/json", {"status": "alive"}))
        status, media, problem = get(self.base, "/health/ready")
        documented = self.document["paths"]["/health/ready"]["get"]["responses"]
        self.assertIn(media, documented[str(status)]["content"])
        self.assertEqual(status, 503)  # La contraseña de PostgreSQL de este proceso es ficticia.
        self.assertEqual(problem["code"], "DEPENDENCY_UNAVAILABLE")
        self.assertIn("postgres", problem["services"])
        self.assertTrue(problem["correlationId"])
        ref = documented["503"]["content"][media]["schema"]["$ref"]
        schema = self.document["components"]["schemas"][ref.split("/")[-1]]
        self.assertEqual(set(problem), set(schema["properties"]))
        self.assertTrue({"code", "services", "correlationId"} <= set(schema["required"]))
        self.assertEqual(schema["properties"]["services"]["items"]["type"], "string")

    def test_valores_auditoria(self):
        snapshot = self.document["components"]["schemas"]["Instantanea"]
        values = snapshot["properties"]["valores"]
        self.assertEqual(values["type"], "object")
        self.assertCountEqual(values["additionalProperties"]["type"], ["string", "null"])

    def test_success(self):
        data = self.check_response(ROUTE.format(id="REQ-A-01") + "?revisionEsperada=3",
                                   token("planificador-a"), 200)
        self.assertEqual(data, self.operation["responses"]["200"]["content"]["application/json"]["example"])
        self.assertEqual(data["totalAnual"], "75.00")
        self.assertEqual(data["moneda"], "DOP")
        properties = self.document["components"]["schemas"]["Resumen"]["properties"]
        for field in ("totalAnual", "moneda"):
            self.assertRegex(data[field], properties[field]["pattern"])
        other = self.check_response(ROUTE.format(id="REQ-B-01"), token("planificador-b"), 200)
        self.assertEqual(other["totalAnual"], "0.00")

    def test_session_and_scope(self):
        path = ROUTE.format(id="REQ-A-01")
        for bearer in [None, "invalido", token("planificador-a", lifetime=-1),
                       token("planificador-a", audience="otro")]:
            self.check_response(path, bearer, 401)
        self.check_response(path + "?rol=planificador", token("sin-permiso"), 403)
        for resource in ("REQ-B-01", "REQ-Z-99"):
            error = self.check_response(ROUTE.format(id=resource) + "?tenantId=B",
                                        token("planificador-a"), 404)
            self.assertNotIn(resource, json.dumps(error))

    def test_invalid_and_stale(self):
        bearer = token("planificador-a")
        for resource, revision, field in [("mal", "3", "id"), ("REQ-A-01", "0", "revisionEsperada"),
                                           ("REQ-A-01", "3x", "revisionEsperada")]:
            data = self.check_response(ROUTE.format(id=resource) + "?revisionEsperada=" + revision,
                                       bearer, 422)
            self.assertTrue(data["errors"][field])
        conflict = self.check_response(ROUTE.format(id="REQ-A-01") + "?revisionEsperada=2", bearer, 409)
        self.assertEqual(conflict["code"], "REVISION_OBSOLETA")

    def test_dgcp_local(self):
        root = "/api/v1/periodos/{id}/versiones/{versionId}/dgcp"
        for method, suffix in (("post", ""), ("get", "/{referencia}"),
                               ("get", "/{referencia}/archivo"), ("post", "/validar")):
            endpoint = self.document["paths"][root + suffix][method]
            self.assertEqual(endpoint["security"], [{"PaccOidc": []}])
            self.assertIn("application/json", endpoint["responses"]["200"]["content"])
        self.assertEqual(get(self.base, "/api/v1/periodos/1/versiones/1/dgcp/"
                             "00000000-0000-0000-0000-000000000001")[0], 401)

    def test_disabled_outside_development(self):
        with server("Production") as base:
            self.assertEqual(get(base, DOC)[0], 404)
            self.assertEqual(get(base, "/api/v1/periodos/1/versiones/1/dgcp/"
                                 "00000000-0000-0000-0000-000000000001")[0], 404)
            self.assertEqual(get(base, ROUTE.format(id="REQ-A-01"), token("planificador-a"))[0], 404)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--export", action="store_true")
    if parser.parse_args().export:
        with server("Development") as url:
            status, _, document = get(url, DOC)
            if status != 200 or ROUTE not in document["paths"]:
                raise RuntimeError("OpenAPI no disponible")
            SNAPSHOT.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        unittest.main(verbosity=2)

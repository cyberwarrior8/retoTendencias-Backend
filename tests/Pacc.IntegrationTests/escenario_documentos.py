"""MinIO efímero con el versionado y los dos prefijos privados de INF-02-01."""
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import secrets
import subprocess
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request
from uuid import UUID

from escenario_compras import COMPRAS, EscenarioCompras, compra
from test_avisos import wait_for
from test_cabeceras import operation
from test_envio import CONTEXT
from test_oidc import ROOT, dev, server


def intencion(contenido, revision=0, nombre="Acta.txt", **opciones):
    return operation({"nombre": nombre, "longitud": len(contenido), "sha256": hashlib.sha256(contenido).hexdigest(),
                      "revisionEsperada": revision}, **opciones)


def imagen_minio():
    """Usar la etiqueta explícita, la local conocida o la compilada por INF-02-01."""
    if os.environ.get("PACC_MINIO_TEST_IMAGE"):
        return os.environ["PACC_MINIO_TEST_IMAGE"]
    local = "pacc-local/minio:20251015"
    if not dev.ENV.is_file() or subprocess.run(
        ["docker", "image", "inspect", local], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode == 0:
        return local
    # El portal llama a este auxiliar desde otro directorio. Consultar solo el
    # nombre de la imagen del servicio, sin cargar el volumen ni sus credenciales.
    imagenes = subprocess.check_output(
        [*dev.COMPOSE, "config", "--images", "minio"], cwd=ROOT, text=True
    ).splitlines()
    if len(imagenes) != 1 or not imagenes[0].strip():
        raise RuntimeError("Indique la imagen local de MinIO en PACC_MINIO_TEST_IMAGE.")
    return imagenes[0].strip()


class AlmacenTemporal:
    def __init__(self):
        self.container = None
        self.keys = {name: secrets.token_hex(24) for name in ("S3_A", "S3_B", "S3_PASSWORD")}

    def mc(self, script, **params):
        subprocess.run(["docker", "run", "--rm", "--pull=never", "--network", "container:" + self.container,
                        *[arg for key in self.keys | params for arg in ("-e", key)], "-i",
                        "pacc-mc:20250813", "sh", "-s"], input=script.encode(), stdout=subprocess.DEVNULL,
                       env=os.environ | self.keys | params, check=True)

    def stop(self):
        if self.container:
            subprocess.run(["docker", "stop", self.container], check=True, stdout=subprocess.DEVNULL)
            self.container = None

    def remove_version(self, db, ref):
        # Exclusivamente una versión sintética del contenedor creado por esta prueba.
        folder, document, version = db.sql(f"""SELECT e.carpeta_objetos,c.documento_id,c.version_objeto
            FROM pacc.carga_documento c JOIN pacc.expediente e USING (tenant_id,expediente_id)
            WHERE c.tenant_id=101 AND c.operacion='{UUID(ref)}'""").split("|")
        self.mc("""set -eu
            mc alias set local http://127.0.0.1:9000 pacc-local "$S3_PASSWORD" >/dev/null
            mc rm --version-id "$VERSION" "local/pacc-expedientes/101/$FOLDER/$DOCUMENT"
            """, FOLDER=UUID(folder).hex, DOCUMENT=UUID(document).hex, VERSION=str(UUID(version)))

    @contextmanager
    def provision(self):
        image = imagen_minio()
        self.container = subprocess.check_output([
            "docker", "run", "--rm", "--pull=never", "-d", "-p", "127.0.0.1::9000",
            "-e", "MINIO_ROOT_USER=pacc-local", "-e", "MINIO_ROOT_PASSWORD", image, "server", "/data"],
            text=True, env=os.environ | {"MINIO_ROOT_PASSWORD": self.keys["S3_PASSWORD"]}).strip()
        try:
            host = subprocess.check_output(["docker", "port", self.container, "9000/tcp"], text=True).strip()
            endpoint = "http://" + host

            def ready():
                try:
                    with dev.HTTP.open(endpoint + "/minio/health/ready", timeout=2) as result:
                        return result.status == 200
                except OSError:
                    return False

            wait_for(ready)
            self.mc((ROOT / "infra/mc/configurar.sh").read_text(encoding="utf-8"))
            yield {"Objetos__Endpoint": endpoint, "S3_A": self.keys["S3_A"], "S3_B": self.keys["S3_B"]}
        finally:
            self.stop()


class Respuesta404(BaseHTTPRequestHandler):
    """Pasarela de prueba sin registros ni acceso al almacén."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        code = self.server.error_code
        body = f"<Error><Code>{code}</Code><Message>Prueba</Message></Error>".encode() if code else b""
        self.send_response(404)
        self.send_header("Content-Type", "application/xml" if code else "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class EscenarioDocumentos(EscenarioCompras):
    def prepare(self, db, issuer):
        super().prepare(db, issuer)
        self.issuer = issuer
        self.assertIn("compras.adjuntar", self.grants["compras"])
        db.sql(CONTEXT.replace("'101'", "'202'") + """
            SELECT pacc.asignar_permisos(202,usuario_id,'admin-b',revision,'compras',
                ARRAY['compras.consultar','compras.iniciar','compras.adjuntar'])
            FROM pacc.usuario WHERE tenant_id=202 AND cuenta='planificador-b'""")
        self.publicar_dos()
        self.purchase = self.iniciar(compra(self.oficina(self.lineas())))
        self.folder = f"/api/v1/expedientes/{self.purchase['expedienteId']}"
        self.documents = self.folder + "/documentos"

    @contextmanager
    def pasarela_404(self, db):
        with ThreadingHTTPServer(("127.0.0.1", 0), Respuesta404) as gateway:
            worker = Thread(target=gateway.serve_forever)
            worker.start()
            base = self.base
            try:
                config = {"Oidc__Issuer": self.issuer, "Oidc__Audience": "pacc-api", "Oidc__ClientId": "pacc-spa",
                          "ConnectionStrings__Pacc": db.connection_string, "NO_PROXY": "localhost,127.0.0.1",
                          "Objetos__Endpoint": f"http://127.0.0.1:{gateway.server_port}",
                          "Objetos__Claves__101": secrets.token_hex(24)}
                with server("Development", config) as self.base:
                    yield gateway
            finally:
                self.base = base
                gateway.shutdown()
                worker.join()

    def register(self, document, data, status=200, actor=COMPRAS):
        return self.request(actor, status, f"{self.documents}/{document}/cargas", "POST", data)

    def receipt(self, data, status=200, actor=COMPRAS):
        return self.request(actor, status, self.folder + "/cargas/" + data["referenciaOperacion"])

    def confirm(self, data, status=200, actor=COMPRAS):
        return self.request(actor, status, self.folder + "/cargas/" + data["referenciaOperacion"] + "/confirmar", "POST")

    def upload(self, data, content, status=200, actor=COMPRAS):
        path = self.folder + "/cargas/" + data["referenciaOperacion"] + "/contenido"
        return self.binary(actor, path, status, content)

    def download(self, document, version, status=200, actor=COMPRAS):
        return self.binary(actor, f"{self.documents}/{document}/versiones/{version}/contenido", status)

    def binary(self, actor, path, expected, content=None):
        request = Request(self.base + path, method="GET" if content is None else "PUT", data=content, headers={
            "Authorization": "Bearer " + self.tokens[actor], "Content-Type": "application/octet-stream"})
        try:
            response = dev.HTTP.open(request, timeout=25)
        except HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.status, expected, (path, expected, response.status))
            if expected >= 400:
                self.assertEqual(response.headers.get_content_type(), "application/problem+json")
                result = json.load(response)
                self.assertTrue(result["correlationId"])
                return result
            if content is not None:
                return json.load(response)
            self.assertEqual(response.headers.get_content_type(), "application/octet-stream")
            self.assertEqual(response.headers.get_content_disposition(), "attachment")
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            return response.read()

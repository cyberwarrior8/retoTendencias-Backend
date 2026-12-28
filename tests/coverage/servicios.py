"""Perfil local de test_local. Los datos solo viven en tmpfs de un proyecto nuevo."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import unittest

# Compose fusiona los montajes por ruta de destino. Se mantienen los scripts
# de inicialización y el realm de la copia temporal.
OVERRIDE = """\
services:
  postgres:
    volumes:
      - { type: tmpfs, target: /var/lib/postgresql }
  keycloak:
    volumes:
      - { type: tmpfs, target: /opt/keycloak/data }
  minio:
    image: ${PACC_MINIO_TEST_IMAGE:-pacc-local/minio:20251015}
    volumes:
      - { type: tmpfs, target: /data }
volumes: !reset {}
"""


def api_url():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{listener.getsockname()[1]}"


def wait_for_api(dev, api):
    try:
        return dev.wait_ready(process=api)
    except SystemExit:
        # Algunas revisiones medidas incluyen el puerto de desarrollo en el diagnóstico.
        status = api.poll()
        if status is None:
            raise
        raise SystemExit(f"La API de cobertura en {dev.BASE} terminó con código {status}. "
                         "Revise los mensajes de arranque.") from None


def local_tests(log):
    # La suite comparte el módulo dev de esta copia, incluido el destino de la API.
    suite = unittest.defaultTestLoader.discover("tests/Pacc.IntegrationTests", pattern="test_local.py")
    result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    if not result.testsRun or not result.wasSuccessful():
        raise RuntimeError("Revisar las pruebas de disponibilidad en local.txt")


def run():
    sys.path.insert(0, str(Path.cwd() / "infra"))
    import dev
    import migrate

    # Las dependencias de LocalReadiness usan puertos fijos. Si otro entorno está activo, detener este ensayo.
    with ExitStack() as ports:
        for number in (15432, 18080, 19000, 19001, 11025, 18025):
            ports.enter_context(socket.socket()).bind(("127.0.0.1", number))
    values = dev.prepare()
    project = "cov-pacc-" + secrets.token_hex(12)
    os.environ.update(values)
    os.environ["COMPOSE_PROJECT_NAME"] = project
    override = dev.LOCAL / "temporal.yaml"
    override.write_text(OVERRIDE, encoding="utf8")
    compose = dev.COMPOSE + ["-p", project, "-f", str(override)]
    config = json.loads(subprocess.check_output(compose + ["config", "--format", "json"]))
    mounts = [m for s in config["services"].values() for m in s.get("volumes", [])]
    if (config["name"] != project or config.get("volumes")
            or any(m["type"] == "volume" for m in mounts)
            or subprocess.check_output(compose + ["ps", "-aq"]).strip()):
        raise RuntimeError("El ensayo requiere un proyecto aislado sin volúmenes persistentes")
    try:
        subprocess.run(compose + ["up", "-d", "--wait", "--no-build", "--pull", "never"], check=True)
        dev.check_database()
        migrate.prepare_db(compose + ["exec", "-T", "postgres"])
        env = os.environ | {"PaccLocalPassword": values["PG_APP"], "DOTNET_ENVIRONMENT": "Development",
                            "Logging__LogLevel__Default": "Warning"}
        dev.BASE = api_url()
        with subprocess.Popen(["dotnet", "src/Pacc.Api/bin/Debug/net10.0/Pacc.Api.dll",
                               "--urls", dev.BASE], env=env) as api:
            try:
                wait_for_api(dev, api)
                with (dev.LOCAL / "local.txt").open("w", encoding="utf-8") as log:
                    local_tests(log)
                for _ in range(5):
                    print(dev.wait_ready(timeout=5))
            finally:
                if api.poll() is None:
                    api.terminate()
                    api.wait(timeout=10)
    finally:
        subprocess.run(compose + ["down"], check=True)

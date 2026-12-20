"""Perfil local de test_local. Los datos solo viven en tmpfs de un proyecto nuevo."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys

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


def run():
    sys.path.insert(0, str(Path.cwd() / "infra"))
    import dev
    import migrate

    # LocalReadiness usa puertos fijos. Si otro entorno está activo, detener este ensayo.
    with ExitStack() as ports:
        for number in (15080, 15432, 18080, 19000, 19001, 11025, 18025):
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
        with subprocess.Popen(["dotnet", "src/Pacc.Api/bin/Debug/net10.0/Pacc.Api.dll",
                               "--urls", dev.BASE], env=env) as api:
            try:
                dev.wait_ready(process=api)
                with (dev.LOCAL / "local.txt").open("wb") as log:
                    subprocess.run([sys.executable, "tests/Pacc.IntegrationTests/test_local.py", "-v"],
                                   stdout=log, stderr=subprocess.STDOUT, check=True)
                for _ in range(5):
                    print(dev.wait_ready(timeout=5))
            finally:
                if api.poll() is None:
                    api.terminate()
                    api.wait(timeout=10)
    finally:
        subprocess.run(compose + ["down"], check=True)

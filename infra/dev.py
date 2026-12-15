"""Entorno local desechable de PACC. Solo para datos sintéticos."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
ENV = LOCAL / "dev.env"
BASE = "http://127.0.0.1:15080"
COMPOSE = ["docker", "compose", "--env-file", str(ENV), "-f", "infra/compose.yaml"]
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def prepare():
    LOCAL.mkdir(exist_ok=True, mode=0o700)
    keys = [line[:-1] for line in (ROOT / "infra/.env.example").read_text().splitlines()
            if line.endswith("=")]
    if not ENV.exists():
        with ENV.open("x") as file:
            for key in keys:
                file.write(f"{key}={secrets.token_hex(24)}\n")
    values = dict(line.split("=", 1) for line in ENV.read_text().splitlines())
    if any(not values.get(key) for key in keys):
        raise SystemExit("Configuración incompleta en .local/dev.env")
    realm = {
        "realm": "pacc", "enabled": True, "sslRequired": "external",
        "clients": [{"clientId": "pacc-spa", "publicClient": True,
                     "standardFlowEnabled": True, "directAccessGrantsEnabled": False,
                     "redirectUris": ["http://localhost:5173/*"],
                     "webOrigins": ["http://localhost:5173"],
                     "attributes": {"pkce.code.challenge.method": "S256"}}],
        "roles": {"realm": [{"name": "planificador"}]},
        "users": [{"username": f"planificador-{code.lower()}", "enabled": True,
                   "email": f"planificador-{code.lower()}@example.invalid",
                   "firstName": "Demo", "lastName": code,
                   "realmRoles": ["planificador"], "attributes": {"institucion": [code]},
                   "credentials": [{"type": "password", "temporary": False,
                                    "value": values["USER_" + code]}]} for code in "AB"]
    }
    (LOCAL / "pacc-realm.json").write_text(json.dumps(realm))
    return {key: values[key] for key in keys}


def wait_ready(expected=200, timeout=120, process=None):
    deadline = time.monotonic() + timeout
    last = "API inaccesible"
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            raise SystemExit("La API terminó. Revise el puerto 15080 y los mensajes de arranque.")
        try:
            try:
                response = HTTP.open(BASE + "/health/ready", timeout=6)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                last = json.load(response)
                if response.status == expected:
                    return last
        except (OSError, ValueError):
            last = "API inaccesible"
        time.sleep(1)
    raise SystemExit(f"Fallo de disponibilidad: {last}. Revise python infra/dev.py ps")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["init", "up", "down", "ps", "check", "verify"])
    action = parser.parse_args().action
    os.chdir(ROOT)
    if action == "check":
        for _ in range(5):
            print(wait_ready(timeout=5))
            time.sleep(1)
        return
    if action in ("ps", "down"):
        subprocess.run(COMPOSE + [action], check=True)
        return
    values = prepare()
    if action == "init":
        return
    if action == "verify":
        subprocess.run([sys.executable, "tests/Pacc.ArchitectureTests/test_layers.py", "-v"], check=True)
    subprocess.run(["dotnet", "build", "Pacc.sln"], check=True)
    # Las variables del shell tienen prioridad sobre --env-file.
    subprocess.run(COMPOSE + ["up", "-d", "--wait", "--build"],
                   env=os.environ | values, check=True)
    process = subprocess.Popen(["dotnet", "src/Pacc.Api/bin/Debug/net10.0/Pacc.Api.dll",
                                "--urls", BASE],
                               env=os.environ | {"PaccLocalPassword": values["PG_APP"],
                                                 "NO_PROXY": "localhost,127.0.0.1"})
    try:
        print(wait_ready(process=process), flush=True)
        if process.poll() is not None:
            raise SystemExit("La API terminó antes de la comprobación. Revise el puerto 15080.")
        if action == "verify":
            subprocess.run([sys.executable, "tests/Pacc.IntegrationTests/test_local.py", "-v"], check=True)
            subprocess.run([sys.executable, __file__, "check"], check=True)
            return
        raise SystemExit(process.wait())
    except KeyboardInterrupt:
        pass
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait()


if __name__ == "__main__":
    main()

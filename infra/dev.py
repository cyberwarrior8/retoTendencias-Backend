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
            # El nombre y las claves deben sobrevivir juntos a cada reinicio.
            file.write(f"COMPOSE_PROJECT_NAME=pacc-{secrets.token_hex(8)}\n")
            for key in keys:
                file.write(f"{key}={secrets.token_hex(24)}\n")
    values = dict(line.split("=", 1) for line in ENV.read_text().splitlines())
    for key in ("ADMIN_A", "PLATFORM", "OIDC_USERS"):
        if key not in values:
            # Conservar las claves del volumen anterior al añadir nuevas cuentas.
            values[key] = secrets.token_hex(24)
            prefix = "" if ENV.read_bytes().endswith(b"\n") else "\n"
            with ENV.open("a") as file:
                file.write(prefix + f"{key}={values[key]}\n")
    if any(not values.get(key) for key in keys):
        raise SystemExit("Configuración incompleta en .local/dev.env")
    (LOCAL / "pacc-realm.json").write_text(json.dumps(build_realm(values)))
    return {key: values[key] for key in keys}


def build_realm(values):
    accounts = [
        ("101", "planificador-a", "A", "planificador", "USER_A"),
        ("202", "planificador-b", "B", "planificador", "USER_B"),
        ("301", "admin-a", "A", "administrador", "ADMIN_A"),
    ]
    if "PLATFORM" in values:
        accounts.append(("401", "plataforma", "Plataforma", "plataforma", "PLATFORM"))
    realm = {
        "realm": "pacc", "loginTheme": "pacc", "emailTheme": "pacc", "enabled": True, "sslRequired": "external",
        "loginWithEmailAllowed": True, "duplicateEmailsAllowed": False, "passwordPolicy": "passwordHistory(1)",
        "internationalizationEnabled": True, "supportedLocales": ["es"], "defaultLocale": "es",
        "ssoSessionIdleTimeout": 15 * 60,
        "ssoSessionMaxLifespan": 8 * 60 * 60,
        "clients": [{"clientId": "pacc-spa", "publicClient": True,
                     "standardFlowEnabled": True, "directAccessGrantsEnabled": False,
                     "redirectUris": ["http://localhost:5173/*"],
                     "webOrigins": ["http://localhost:5173"],
                     "attributes": {"pkce.code.challenge.method": "S256",
                                    "post.logout.redirect.uris": "http://localhost:5173/*"},
                     "protocolMappers": [
                         {"name": "pacc-api", "protocol": "openid-connect",
                          "protocolMapper": "oidc-audience-mapper",
                          "config": {"included.custom.audience": "pacc-api",
                                     "access.token.claim": "true", "id.token.claim": "false"}}
                     ]}],
        "roles": {"realm": [{"name": "planificador"}, {"name": "administrador"}, {"name": "plataforma"}]},
        "users": [{"id": f"00000000-0000-4000-8000-000000000{suffix}",
                   "username": username, "enabled": True, "emailVerified": True,
                   "email": f"{username}@example.invalid",
                   "firstName": "Demo", "lastName": code,
                   "realmRoles": [role], "attributes": {"institucion": [code]},
                   "credentials": [{"type": "password", "temporary": False,
                                    "value": values[key]}]}
                  for suffix, username, code, role, key in accounts]
    }
    if "OIDC_USERS" in values:
        realm["smtpServer"] = {"host": "mailpit", "port": "1025", "from": "pacc@example.invalid"}
        realm["clients"].append({
            "clientId": "pacc-usuarios", "publicClient": False, "secret": values["OIDC_USERS"],
            "defaultClientScopes": ["basic", "roles", "kc-admin-api"],
            "serviceAccountsEnabled": True, "standardFlowEnabled": False, "directAccessGrantsEnabled": False
        })
        realm["users"].append({
            "username": "service-account-pacc-usuarios", "enabled": True,
            "serviceAccountClientId": "pacc-usuarios", "clientRoles": {"realm-management": ["manage-users"]}
        })
    return realm


def check_database():
    # pg_isready y el acceso por loopback dentro de PostgreSQL no prueban la clave.
    result = subprocess.run(COMPOSE + [
        "exec", "-T", "postgres", "sh", "-c",
        'PGPASSWORD="$APP_PASSWORD" psql -w -h postgres -U pacc_app -d pacc -c "SELECT 1"'
    ], stdout=subprocess.DEVNULL)
    if result.returncode:
        raise SystemExit(
            "No se pudo conectar como pacc_app. Si falló la autenticación, compruebe "
            "COMPOSE_PROJECT_NAME y restaure el .local/dev.env original del volumen. "
            "Para empezar con volúmenes nuevos sin borrar los anteriores, consulte "
            "«Recuperación local» en README.md."
        )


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
    parser.add_argument("action", choices=["init", "up", "down", "ps", "check", "verify", "serve", "stop"])
    action = parser.parse_args().action
    os.chdir(ROOT)
    if action == "stop":
        (LOCAL / "gateway.pid").unlink(missing_ok=True)
        return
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
    if action != "serve":
        subprocess.run(["dotnet", "build", "Pacc.sln"], check=True)
        # Las variables del shell tienen prioridad sobre --env-file.
        subprocess.run(COMPOSE + ["up", "-d", "--wait", "--build"],
                       env=os.environ | values, check=True)
    check_database()
    from migrate import prepare_db
    prepare_db(COMPOSE + ["exec", "-T", "postgres"], srs=True)
    from services import cluster
    config = service_config(values)
    try:
        with cluster(BASE, config) as processes:
            gateway = processes["Gateway"]
            print(wait_ready(process=gateway), flush=True)
            if action == "verify":
                subprocess.run([sys.executable, "tests/Pacc.IntegrationTests/test_local.py", "-v"], check=True)
                subprocess.run([sys.executable, __file__, "check"], check=True)
                return
            # La copia de escritorio también puede cerrarse sin una terminal interactiva.
            control = LOCAL / "gateway.pid"
            owner = str(os.getpid())
            control.write_text(owner, encoding="ascii")
            while control.is_file() and control.read_text(encoding="ascii") == owner:
                time.sleep(2)
                processes.recover()
    except KeyboardInterrupt:
        pass
    finally:
        control = LOCAL / "gateway.pid"
        if control.is_file() and control.read_text(encoding="ascii") == str(os.getpid()):
            control.unlink()


def service_config(values):
    config = {
        "PaccLocalPassword": values["PG_APP"], "LocalProbes": "true",
        "Avisos__TodasActivas": "true",
        "Oidc__Issuer": "http://127.0.0.1:18080/realms/pacc",
        "Oidc__Audience": "pacc-api", "Oidc__ClientId": "pacc-spa",
        "Oidc__UsersSecret": values["OIDC_USERS"], "Oidc__Origin": "http://localhost:5173",
        "Oidc__MembershipsPath": str(ROOT / "tests/Fixtures/membresias.json"),
    }
    # Conservar los ajustes públicos del arranque local sin heredar el entorno completo.
    overrides = {key.lower(): value for key, value in os.environ.items()}
    for key in ("Planes__PublicacionInterna", "Avisos__Puerto", "Reportes__Fuente"):
        if key.lower() in overrides:
            config[key] = overrides[key.lower()]
    storage = LOCAL / "objetos.env"
    if storage.is_file():
        config.update(dict(row.split("=", 1) for row in storage.read_text().splitlines() if row))
    return config


if __name__ == "__main__":
    main()

"""QA-01-01. Ejecuta los recorridos OIDC del portal con servicios de ensayo desechables."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

from test_oidc import CLIENT, ROOT, database, dev, keycloak, server, theme_endpoints
from test_usuarios import mailpit


ORIGIN = "http://localhost:5211"


def configure(realm):
    realm["accessTokenLifespan"] = 300
    client = next(c for c in realm["clients"] if c["clientId"] == CLIENT)
    client["redirectUris"].append(ORIGIN + "/*")
    client["webOrigins"].append(ORIGIN)
    client["attributes"]["post.logout.redirect.uris"] = ORIGIN + "/*"


def run(frontend):
    if not (frontend / "playwright.oidc.config.ts").is_file():
        raise SystemExit("Indique la raíz de la copia local del frontend PACC.")
    accounts = {key: secrets.token_hex(24) for key in ("USER_A", "USER_B", "ADMIN_A", "PLATFORM")}
    service = secrets.token_hex(24)
    with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp, mailpit() as (network, _):
        folder = Path(tmp)
        with keycloak(folder, accounts | {"OIDC_USERS": service},
                      configure, network) as issuer:
            directory = json.loads((ROOT / "tests/Fixtures/membresias.json").read_text(encoding="utf-8"))
            directory["emisor"] = issuer
            grants = folder / "membresias.json"
            grants.write_text(json.dumps(directory), encoding="utf-8")
            config = {"Oidc__Issuer": issuer, "Oidc__Audience": "pacc-api", "Oidc__ClientId": CLIENT,
                      "Oidc__Origin": ORIGIN, "Oidc__MembershipsPath": str(grants), "NO_PROXY": "localhost,127.0.0.1"}
            # La recuperación pendiente y la retirada de permisos no deben afectar a la otra matriz.
            for mode, secret, selector in (("offline", "", "--grep"), ("online", service, "--grep-invert")):
                with database() as db, server("Development", config | {
                        "ConnectionStrings__Pacc": db.connection_string, "Oidc__UsersSecret": secret}) as base:
                    # La SPA recibe solo las cuentas de ensayo. El cliente de usuarios queda en la API.
                    env = os.environ | accounts | {"VITE_OIDC_AUTHORITY": issuer, "VITE_API_BASE_URL": base + "/api/v1",
                                                   "VITE_OIDC_CLIENT_ID": CLIENT, "PACC_USERS_DEMO": mode, "PACC_ROLES_WEB": "1",
                                                   "NO_PROXY": "localhost,127.0.0.1"}
                    npm = "npm.cmd" if os.name == "nt" else "npm"
                    output = tempfile.mkdtemp(prefix=f"qa-roles-{mode}-", dir=dev.LOCAL)
                    print(f"Capturas locales en {output}", flush=True)
                    subprocess.run([npm, "run", "test:oidc", "--", "--output", output,
                                    selector, "sin proveedor", "institutions.spec.ts", "session.spec.ts",
                                    "users.spec.ts"], cwd=frontend, env=env, check=True)
                # El tema consulta la misma URL del gateway en los dos ensayos consecutivos.
                theme_endpoints[issuer] = base


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frontend", type=Path, help="Copia local del frontend con npm ci y Chromium instalados.")
    run(parser.parse_args().frontend.resolve())

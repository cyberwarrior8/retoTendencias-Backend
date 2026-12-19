"""QA-04-01 · Conciliar el formulario de FE-04-02 y una extracción CSV de ensayo."""
import argparse
import csv
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

from test_oidc import CLIENT, ORIGIN, ROOT, database, dev, keycloak, server


def exportar(db, output):
    # El ensayo de FE-04-02 guarda 10.01 en 2, corrige el precio en 3 y lo restablece en 4.
    # Leer las revisiones del formulario y del envío en el ámbito de A con el rol de aplicación.
    data = db.sql("""BEGIN;
        SELECT pacc.fijar_contexto(101);
        COPY (
            SELECT l.revision,v.estado,e.moneda,l.precio_unitario,
                l.cantidad_t1::numeric(18,4) AS cantidad_t1,l.cantidad_t2::numeric(18,4) AS cantidad_t2,
                l.cantidad_t3::numeric(18,4) AS cantidad_t3,l.cantidad_t4::numeric(18,4) AS cantidad_t4,
                l.importe_t1,l.importe_t2,l.importe_t3,l.importe_t4,l.importe_anual
            FROM pacc.linea_requerimiento l
            JOIN pacc.revision_requerimiento v USING (tenant_id,ejercicio_id,requerimiento_id,revision)
            JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
            WHERE l.tenant_id=101 AND l.codigo_insumo='PAPEL'
            ORDER BY l.revision
        ) TO STDOUT WITH (FORMAT CSV, HEADER);
        COMMIT;""", "pacc_app")
    path = output / "trimestres-ensayo.csv"
    path.write_text(data + "\n", encoding="utf-8")
    with path.open(encoding="utf-8", newline="") as source:
        rows = list(csv.reader(source))
    expected = []
    for revision in ("2", "3", "4", "5"):
        changed = revision == "3"
        expected.append([revision, "en_revision" if revision == "5" else "borrador", "DOP",
                         "10.02" if changed else "10.01", "0.5000", "1.5000", "0.0000", "0.0000", "5.01",
                         "15.03" if changed else "15.02", "0.00", "0.00", "20.04" if changed else "20.03"])
    if rows[1:] != expected:
        raise AssertionError(f"La extracción de prueba no coincide con el formulario: {rows}")
    print(f"Exportación CSV de ensayo verificada en {path}")


def run(frontend):
    fixture = frontend / "tests/fixtures/lines.sql"
    if not fixture.is_file():
        raise SystemExit("Se necesita el portal de FE-04-02 con tests/fixtures/lines.sql.")
    accounts = {key: secrets.token_hex(24) for key in ("USER_A", "USER_B", "ADMIN_A")}
    with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp, database() as db:
        folder = Path(tmp)
        for path in (ROOT / "tests/Fixtures/cabeceras.sql", fixture):
            db.sql(path.read_text(encoding="utf-8"))
        with keycloak(folder, accounts, lambda realm: realm.update(accessTokenLifespan=300)) as issuer:
            directory = json.loads((ROOT / "tests/Fixtures/membresias.json").read_text(encoding="utf-8"))
            directory["emisor"] = issuer
            grants = folder / "membresias.json"
            grants.write_text(json.dumps(directory), encoding="utf-8")
            config = {"ConnectionStrings__Pacc": db.connection_string, "Oidc__Issuer": issuer,
                      "Oidc__Audience": "pacc-api", "Oidc__ClientId": CLIENT, "Oidc__Origin": ORIGIN,
                      "Oidc__MembershipsPath": str(grants), "NO_PROXY": "localhost,127.0.0.1"}
            with server("Development", config) as base:
                env = os.environ | accounts | {"VITE_OIDC_AUTHORITY": issuer, "VITE_API_BASE_URL": base + "/api/v1",
                                               "VITE_OIDC_CLIENT_ID": CLIENT, "PACC_LINEAS_DEMO": "1",
                                               "NO_PROXY": "localhost,127.0.0.1"}
                npm = "npm.cmd" if os.name == "nt" else "npm"
                output = Path(tempfile.mkdtemp(prefix="qa-trimestres-", dir=dev.LOCAL))
                subprocess.run([npm, "run", "test:oidc", "--", "--output", str(output),
                                "--grep", "ESC-013/017/024", "lines.spec.ts"], cwd=frontend, env=env, check=True)
                exportar(db, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frontend", type=Path, help="Copia local del frontend con npm ci y Chromium instalados.")
    run(parser.parse_args().frontend.resolve())

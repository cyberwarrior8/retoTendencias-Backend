"""PostgreSQL temporal de ensayo con roles reales, migraciones y dos instituciones."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infra"))
import dev
import migrate


class TestDatabase:
    def __init__(self, container, password):
        self.command = ["docker", "exec", "-i", container]
        address = subprocess.check_output(["docker", "port", container, "5432/tcp"], text=True)
        port = int(address.strip().split(":")[-1])
        self.connection_string = (f"Host=127.0.0.1;Port={port};Database=pacc;"
                                  f"Username=pacc_app;Password={password};Timeout=3")

    def sql(self, statement, user="pacc_migration"):
        return subprocess.check_output(self.command + [
            "psql", "-X", "-qtA", "-v", "ON_ERROR_STOP=1", "-U", user, "-d", "pacc",
        ], input=statement.encode("utf-8")).decode("utf-8").strip()

    def reapply(self, *series):
        # Las pruebas históricas que recrean tablas se ejecutan antes de repartir los datos.
        def apply(name):
            ddl = (migrate.MIGRATIONS / (name + ".sql")).read_text(encoding="utf8")
            self.sql("BEGIN;\n" + ddl + "\nCOMMIT;")

        schemas = "040_esquemas"
        if schemas not in series:
            series = (*series, schemas)
        if {"012_organizacion", "026_avisos"}.intersection(series) and "044_avisos_pendientes" not in series:
            series = (*series, "044_avisos_pendientes")
        if {"008_techos", "020_lineas", "024_resoluciones", "025_presupuesto_aprobacion"}.intersection(series) and "045_reparto" not in series:
            series = (*series, "045_reparto")
        if "046_primer_administrador" not in series:
            series = (*series, "046_primer_administrador")
        if "047_claves_temporales" not in series:
            series = (*series, "047_claves_temporales")
        if "048_calendario" not in series:
            series = (*series, "048_calendario")
        if "049_ubicacion" not in series:
            series = (*series, "049_ubicacion")
        if "051_moneda_catalogo" not in series:
            series = (*series, "051_moneda_catalogo")
        if "052_preparacion_ejercicio" not in series:
            series = (*series, "052_preparacion_ejercicio")
        if "053_periodos_sin_solapamiento" not in series:
            series = (*series, "053_periodos_sin_solapamiento")
        for name in reversed(series):
            apply(name + ".down")
        for name in series:
            apply(name)


@contextmanager
def database(*, srs=False):
    # Aplicar a los ensayos la misma capacidad de bloqueos que al servicio local.
    model = subprocess.check_output(dev.COMPOSE + ["config", "--no-interpolate", "--format", "json"],
                                    cwd=ROOT)
    postgres = json.loads(model)["services"]["postgres"]
    values = {key: secrets.token_hex(24) for key in ("POSTGRES_PASSWORD", "APP_PASSWORD", "MIGRATION_PASSWORD")}
    container = subprocess.check_output([
        "docker", "run", "--rm", "-d", "-p", "127.0.0.1::5432",
        "-e", "POSTGRES_DB=pacc", "-e", "POSTGRES_PASSWORD", "-e", "APP_PASSWORD",
        "-e", "MIGRATION_PASSWORD", "-v", f"{ROOT / 'infra/init.sql'}:/docker-entrypoint-initdb.d/init.sql:ro",
        postgres["image"], *postgres["command"],
    ], env=os.environ | values, text=True).strip()
    try:
        db = TestDatabase(container, values["APP_PASSWORD"])
        for _ in range(60):
            if not subprocess.run(db.command + ["pg_isready", "-q", "-h", "127.0.0.1",
                                               "-U", "postgres", "-d", "pacc"]).returncode:
                break
            time.sleep(1)
        else:
            raise RuntimeError("PostgreSQL no inició")
        migrate.prepare_db(db.command, srs=srs)
        yield db
    finally:
        subprocess.run(["docker", "stop", container], check=True, stdout=subprocess.DEVNULL)

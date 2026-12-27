"""Migraciones de la copia de desarrollo. Exclusivamente bases sintéticas."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "src/Pacc.Infrastructure/Persistence/Migrations"
FIXTURES = ROOT / "tests/Fixtures"


def demo_script(*, srs=False):
    # Las inclusiones de psql se expanden antes de enviar el lote por stdin.
    sample = (FIXTURES / "aislamiento.sql").read_text(encoding="utf-8")
    for name in ("instituciones.sql", "organizacion.sql"):
        sample = sample.replace(f"\\ir {name}", (FIXTURES / name).read_text(encoding="utf-8"))
    lines = [r"""
SELECT pg_advisory_xact_lock(7020102);
DO $$
BEGIN
    IF to_regnamespace('pacc') IS NOT NULL AND to_regclass('pacc_dev.migracion') IS NULL THEN
        RAISE EXCEPTION 'Esquema pacc gestionado fuera de dev.py. Use otra copia con volúmenes independientes.';
    END IF;
END $$;
CREATE SCHEMA IF NOT EXISTS pacc_dev;
CREATE TABLE IF NOT EXISTS pacc_dev.migracion (archivo text PRIMARY KEY);
"""]
    scripts = {p.name: p.read_text(encoding="utf-8") for p in sorted(MIGRATIONS.glob("[0-9]*.sql"))
               if not p.name.endswith(".down.sql")}
    scripts["demo-aislamiento"] = sample
    scripts["demo-usuarios"] = (FIXTURES / "usuarios.sql").read_text(encoding="utf-8")
    scripts["demo-permisos"] = (FIXTURES / "permisos.sql").read_text(encoding="utf-8")
    scripts["demo-catalogo"] = (FIXTURES / "catalogo.sql").read_text(encoding="utf-8")
    scripts["demo-modalidades"] = (FIXTURES / "modalidades.sql").read_text(encoding="utf-8")
    if srs:
        scripts["demo-modalidades-srs"] = (FIXTURES / "modalidades_srs.sql").read_text(encoding="utf-8")
    for name, sql in scripts.items():
        lines.extend([f"SELECT NOT EXISTS(SELECT FROM pacc_dev.migracion WHERE archivo='{name}') AS aplicar \\gset",
                      r"\if :aplicar", sql, f"INSERT INTO pacc_dev.migracion VALUES ('{name}');", r"\endif"])
    return "\n".join(lines)


def prepare_db(command, *, srs=False):
    subprocess.run(command + ["psql", "-X", "-q", "-1", "-v", "ON_ERROR_STOP=1",
                              "-U", "pacc_migration", "-d", "pacc", "-f", "-"],
                   input=demo_script(srs=srs).encode("utf-8"), check=True)

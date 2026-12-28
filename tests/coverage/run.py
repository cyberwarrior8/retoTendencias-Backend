"""QA-01-02. Ejecutar las pruebas en una copia desechable del commit solicitado."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from informe import GROUPS, SMOKE, summarize

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOCAL = Path(".local")
DLL = "src/Pacc.Api/bin/Debug/net10.0/Pacc.*.dll"


def isolate_environment(env):
    # Las pruebas inyectan sus propios destinos después de limpiar la configuración heredada.
    sections = {"CONNECTIONSTRINGS", "AVISOS", "OIDC", "OBJETOS", "KESTREL", "REPORTES", "PLANES",
                "PACCLOCALPASSWORD", "PACCCONTRACTKEY", "S3_A", "S3_B", "PACC_ACTUALIZAR_MUESTRA",
                "PACC_TEST_RELEASE", "PACC_GATEWAY"}
    for key in list(env):
        name = key.upper().removeprefix("ASPNETCORE_").removeprefix("DOTNET_")
        section = name.replace("__", ":").split(":", 1)[0]
        if section in sections or "CONNSTR_" in name or name.startswith("COMPOSE_"):
            del env[key]


def groups_for(root):
    # Cada revisión conserva las suites que existían en su árbol.
    groups = GROUPS.copy()
    for group, suite in (("identidad", "esquemas"), ("edicion", "gap07")):
        if not (root / f"tests/Pacc.IntegrationTests/test_{suite}.py").is_file():
            groups[group] = " ".join(name for name in groups[group].split() if name != suite)
    return groups


def test(name):
    section = {"contract": "Contract", "layers": "Architecture"}.get(name, "Integration")
    file = f"tests/Pacc.{section}Tests/test_{name}.py"
    with (LOCAL / f"{name}.txt").open("wb") as log:
        result = subprocess.run([sys.executable, file], stdout=log, stderr=subprocess.STDOUT)
    print(f"{file} -> {result.returncode}", flush=True)
    result.check_returncode()


def group(name):
    if Path.cwd().parent != ROOT / LOCAL or (Path.cwd() / ".git").exists():
        raise RuntimeError("La cobertura se ejecuta desde una copia temporal")
    os.environ["PACC_MUESTRAS_EXPORTACION"] = str(Path.cwd() / LOCAL / "muestras-exportacion")
    if name == "local":
        import servicios
        servicios.run()
    else:
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(test, (groups_for(Path.cwd()) | SMOKE)[name].split()))


def collect(args):
    collector = shutil.which(args.collector)
    if not collector:
        raise SystemExit("Indique la ruta de Microsoft.CodeCoverage.Console con --collector")
    collector = str(Path(collector).resolve())
    ref = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "--verify", "--end-of-options",
                                   args.ref + "^{commit}"], text=True).strip()
    (ROOT / LOCAL).mkdir(exist_ok=True)
    target = Path(tempfile.mkdtemp(prefix="cobertura-", dir=ROOT / LOCAL))
    print(f"Commit {ref}. Resultados en {target / LOCAL}", flush=True)
    archive = target / "codigo.zip"
    subprocess.run(["git", "-C", ROOT, "archive", "--format=zip", "--output", archive, ref], check=True)
    with ZipFile(archive) as source:
        source.extractall(target)
    paths = [str(Path(p).resolve()) for p in os.getenv("PYTHONPATH", "").split(os.pathsep) if p]
    os.environ.update(PYTHONPATH=os.pathsep.join([*paths, str(ROOT / LOCAL / "python")]),
                      NO_PROXY="127.0.0.1,localhost", PYTHONIOENCODING="utf-8")
    os.chdir(target)
    subprocess.run([sys.executable, "infra/dev.py", "init"], check=True)
    subprocess.run(["dotnet", "build", "Pacc.sln", "-m:1"], check=True)
    test("layers")
    groups = SMOKE if args.smoke else groups_for(target)
    reports = []
    for name in groups:
        report = LOCAL / f"{name}.xml"
        print(f"Grupo {name}", flush=True)
        log_file = LOCAL / f"grupo-{name}.txt"
        with log_file.open("wb") as log:
            subprocess.run([collector, "collect", "-f", "cobertura", "-o", report, "-s", HERE / "static.config",
                            "-if", DLL, "--", sys.executable, HERE / "run.py", "--group", name],
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        reports.append(report)
    subprocess.run([collector, "merge", *reports, "-f", "cobertura", "-o", LOCAL / "final.xml"], check=True)
    summarize(LOCAL, ref, groups, args.smoke)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD", help="Commit local del backend")
    parser.add_argument("--collector", default="Microsoft.CodeCoverage.Console.exe")
    parser.add_argument("--smoke", action="store_true", help="Solo arquitectura, contrato y servicios locales")
    parser.add_argument("--group", choices=GROUPS | SMOKE, help=argparse.SUPPRESS)
    options = parser.parse_args()
    isolate_environment(os.environ)
    if options.group:
        group(options.group)
    else:
        collect(options)

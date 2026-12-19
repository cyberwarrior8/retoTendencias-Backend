"""Inicializar MinIO local de INF-01-01. Las claves de servicio se guardan fuera de Git."""
import argparse
import os
import secrets
import time
import subprocess
import dev


def provision():
    os.chdir(dev.ROOT)
    values = dev.prepare()
    subprocess.run(["docker", "build", "-t", "pacc-mc:20250813", "infra/mc"], check=True)
    subprocess.run(dev.COMPOSE + ["up", "-d", "--wait", "minio"], check=True, env=os.environ | values)
    container = subprocess.check_output(dev.COMPOSE + ["ps", "-q", "minio"], text=True).strip()
    if not container:
        raise SystemExit("MinIO no disponible")
    path = dev.LOCAL / "objetos.env"
    if not path.exists():
        with path.open("x") as out:
            for key in ["S3_A", "S3_B"]:
                out.write(f"{key}={secrets.token_hex(24)}\n")
    services = dict(line.split("=", 1) for line in path.read_text().splitlines())
    for _ in range(60):
        try:
            with dev.HTTP.open("http://127.0.0.1:19000/minio/health/ready", timeout=2):
                break
        except OSError:
            time.sleep(1)
    else:
        raise SystemExit("MinIO no respondió")
    subprocess.run(["docker", "run", "--rm", "--network", f"container:{container}",
                    "-e", "S3_PASSWORD", "-e", "S3_A", "-e", "S3_B", "-i",
                    "pacc-mc:20250813", "sh", "-s"],
                   input=(dev.ROOT / "infra/mc/configurar.sh").read_text().encode(),
                   env=os.environ | {"S3_PASSWORD": values["S3_PASSWORD"]} | services, check=True)
    return services


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    keys = provision()
    if args.verify:
        subprocess.run(["dotnet", "run", "--project", "tests/Pacc.IntegrationTests/Objetos"],
                       env=os.environ | keys, check=True)

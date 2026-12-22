import json
import os
import socket
from urllib.error import HTTPError
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "infra"))
import check_csv
import dev


class Copies(unittest.TestCase):
    def test_independent_volumes(self):
        env = os.environ.copy()
        env.pop("COMPOSE_PROJECT_NAME", None)

        def volumes(folder):
            root = Path(folder)
            (root / "infra").mkdir(exist_ok=True)
            for name in ("dev.py", ".env.example", "compose.yaml"):
                (root / "infra" / name).write_bytes((dev.ROOT / "infra" / name).read_bytes())
            subprocess.run([sys.executable, "infra/dev.py", "init"], cwd=root, env=env, check=True)
            config = subprocess.check_output(
                ["docker", "compose", "--env-file", ".local/dev.env", "-f",
                 "infra/compose.yaml", "config", "--format", "json"], cwd=root, env=env)
            return {key: entry["name"] for key, entry in json.loads(config)["volumes"].items()}

        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            original = volumes(first)
            self.assertEqual(original, volumes(first))
            other = volumes(second)
            for key in ("pg", "objects", "keycloak-data"):
                self.assertNotEqual(original[key], other[key])


class Limits(unittest.TestCase):
    def test_empty_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "demo.csv"
            for content in (b"h\n\n\n", b'h1,h2\r\n , \r\n"",\r\n'):
                path.write_bytes(content)
                with self.assertRaisesRegex(ValueError, "Faltan filas"):
                    check_csv.check(path)
            path.write_bytes(b"h\n\n0\n   \n" + b"a\n" * 4999 + b"\n")
            self.assertEqual(check_csv.check(path), 5000)

    def test_esc_016(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "demo.csv"
            path.write_bytes(b"h\n" + (b"a" * 999 + b"\n") * 4999 + b"b" * 998)
            self.assertEqual(path.stat().st_size, 5_000_000)
            self.assertEqual(check_csv.check(path), 5000)
            with path.open("ab") as file:
                file.write(b"x")
            with self.assertRaisesRegex(ValueError, "bytes"):
                check_csv.check(path)
            path.write_bytes(b"h\n" + b"a\n" * 5001)
            with self.assertRaisesRegex(ValueError, "filas"):
                check_csv.check(path)


class Services(unittest.TestCase):
    def test_puerto_correo_configurado(self):
        from services import cluster
        # Mantener el puerto reservado, sin servidor SMTP ni envíos de avisos.
        with socket.socket() as smtp, socket.socket() as gateway:
            smtp.bind(("127.0.0.1", 0))
            gateway.bind(("127.0.0.1", 0))
            base = f"http://127.0.0.1:{gateway.getsockname()[1]}"
            config = {"LocalProbes": "true", "PaccLocalPassword": dev.prepare()["PG_APP"],
                      "Avisos__Puerto": str(smtp.getsockname()[1])}
            gateway.close()
            with cluster(base, config):
                with self.assertRaises(HTTPError) as error:
                    dev.HTTP.open(base + "/health/ready", timeout=8)
                with error.exception as response:
                    self.assertEqual(response.code, 503)
                    self.assertIn("mailpit", json.load(response)["services"])

    def test_recovery(self):
        self.assertEqual(dev.wait_ready(timeout=10), {"status": "ready"})
        try:
            subprocess.run(dev.COMPOSE + ["stop", "mailpit"], check=True, cwd=dev.ROOT)
            error = dev.wait_ready(503, timeout=12)
            self.assertEqual(error["services"], ["mailpit"])
            self.assertEqual(error["code"], "DEPENDENCY_UNAVAILABLE")
            self.assertTrue(error["correlationId"])
            with dev.HTTP.open(dev.BASE + "/health", timeout=5) as response:
                self.assertEqual(json.load(response), {"status": "alive"})
        finally:
            subprocess.run(dev.COMPOSE + ["start", "mailpit"], check=True, cwd=dev.ROOT)
        self.assertEqual(dev.wait_ready(), {"status": "ready"})


if __name__ == "__main__":
    unittest.main()

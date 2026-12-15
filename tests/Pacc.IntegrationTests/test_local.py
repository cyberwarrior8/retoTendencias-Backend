import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "infra"))
import check_csv
import dev


class Limits(unittest.TestCase):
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

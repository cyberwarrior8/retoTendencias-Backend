"""Regresión de la validación de AC-03 sin Docker ni instrumentación."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.sax.saxutils import quoteattr

from informe import passed, summarize
from run import isolate_environment

OK = "Ran 1 test in 0.01s\n\nOK\n"
GROUPS = {"a": "uno", "b": "dos"}


class Environment(unittest.TestCase):
    def test_destinos_y_muestra_aislados(self):
        keep = {"PATH": "python", "DOTNET_ROOT": "sdk", "PACC_BROWSER": "msedge",
                "PACC_MINIO_TEST_IMAGE": "local", "PYTHONPATH": "libs"}
        inherited = ["ConnectionStrings__Pacc", "SQLCONNSTR_Pacc", "CUSTOMCONNSTR_Pacc",
                     "ASPNETCORE_ConnectionStrings:Pacc", "DotNet_Avisos__Instituciones__0",
                     "AVISOS:Puerto", "Oidc__Issuer", "Objetos__Endpoint", "Kestrel__Endpoints__Api__Url",
                     "PACC_ACTUALIZAR_MUESTRA", "COMPOSE_PROJECT_NAME", "COMPOSE_FILE"]
        env = keep | dict.fromkeys(inherited, "1")
        isolate_environment(env)
        self.assertEqual(env, keep)


class Informe(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve() / ".local"
        self.folder.mkdir()
        tests = self.folder.parent / "tests" / "Pacc.IntegrationTests"
        tests.mkdir(parents=True)
        for name in ["uno", "dos", "layers"]:
            (self.folder / f"{name}.txt").write_text(OK, encoding="utf-8")
            (tests / f"test_{name}.py").touch()
        self.xml("a", "11000")
        self.xml("b", "01111")
        self.xml("final", "11111")

    def xml(self, group, hits, first=1):
        path = self.folder.parent / "src" / "Pacc.Application" / "Audit" / "Evento.cs"
        lines = "".join(f'<line number="{n}" hits="{h}"/>' for n, h in enumerate(hits, first))
        (self.folder / f"{group}.xml").write_text(f"""
<coverage lines-covered="{hits.count('1')}" lines-valid="{len(hits)}">
<packages><package name="Pacc.Application"><classes><class name="Evento" filename={quoteattr(str(path))}>
<methods><method name="Leer" signature="()"><lines>{lines}</lines></method></methods>
</class></classes></package></packages></coverage>""", encoding="utf-8")

    def test_union(self):
        summarize(self.folder, "test", GROUPS, False)
        result = json.loads((self.folder / "resumen.json").read_text(encoding="utf-8"))
        self.assertEqual(result["passed"], 3)
        self.assertEqual(result["cobertura"]["surfaces"]["Auditoría"], {"hits": 5, "lines": 5, "percent": 100})

    def test_limite_estricto_y_muestra(self):
        self.xml("b", "01110")
        self.xml("final", "11110")
        with self.assertRaisesRegex(SystemExit, "AC-03"):
            summarize(self.folder, "test", GROUPS, False)
        summarize(self.folder, "test", GROUPS, True)
        self.assertTrue(json.loads((self.folder / "resumen.json").read_text(encoding="utf-8"))["smoke"])

    def test_fusion_incorrecta_o_lineas_distintas(self):
        self.xml("final", "11110")
        with self.assertRaisesRegex(ValueError, "fusión"):
            summarize(self.folder, "test", GROUPS, False)
        self.xml("b", "01111", first=2)
        with self.assertRaisesRegex(ValueError, "conjunto"):
            summarize(self.folder, "test", GROUPS, False)

    def test_suite_no_incluida_o_duplicada(self):
        for groups in ({"a": "uno"}, {"a": "uno dos", "b": "dos"}):
            with self.assertRaises(ValueError):
                passed(self.folder, groups, False)

    def test_resumen_incompleto(self):
        for log in ("", OK + OK, OK.replace("OK", "OK (skipped=1)"), OK.replace("1 test", "0 tests")):
            (self.folder / "uno.txt").write_text(log, encoding="utf-8")
            with self.assertRaises(ValueError):
                passed(self.folder, GROUPS, False)


if __name__ == "__main__":
    unittest.main()

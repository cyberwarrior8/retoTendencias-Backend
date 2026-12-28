"""Regresión de la validación de AC-03 sin Docker ni instrumentación."""
from collections import Counter
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from xml.sax.saxutils import quoteattr

from informe import passed, summarize
from servicios import api_url, wait_for_api
from run import GROUPS as OFFICIAL_GROUPS, ROOT, groups_for, isolate_environment

OK = "Ran 1 test in 0.01s\n\nOK\n"
GROUPS = {"a": "uno", "b": "dos"}


class Inventory(unittest.TestCase):
    def test_inventario_actual_sin_omisiones_ni_duplicados(self):
        expected = Counter(p.stem[5:] for p in (ROOT / "tests").glob("Pacc.*Tests/test_*.py"))
        self.assertEqual(groups_for(ROOT), OFFICIAL_GROUPS)
        listed = ["layers"] + [name for group in OFFICIAL_GROUPS.values() for name in group.split()]
        self.assertEqual(Counter(listed), expected)

    def test_versiones_anteriores_a_esquemas_y_gap07(self):
        for schemas in (False, True):
            for gap in (False, True):
                with self.subTest(esquemas=schemas, gap07=gap), TemporaryDirectory() as directory:
                    folder = Path(directory) / "tests/Pacc.IntegrationTests"
                    folder.mkdir(parents=True)
                    if schemas:
                        (folder / "test_esquemas.py").touch()
                    if gap:
                        (folder / "test_gap07.py").touch()
                    historical = groups_for(Path(directory))
                    self.assertEqual("esquemas" in historical["identidad"].split(), schemas)
                    self.assertEqual("gap07" in historical["edicion"].split(), gap)
        self.assertIn("esquemas", OFFICIAL_GROUPS["identidad"].split())
        self.assertIn("gap07", OFFICIAL_GROUPS["edicion"].split())

    def test_api_local_respeta_otro_puerto_en_uso(self):
        with socket.socket() as occupied:
            address, first = api_url().rsplit(":", 1)
            self.assertEqual(address, "http://127.0.0.1")
            occupied.bind(("127.0.0.1", int(first)))
            occupied.listen()
            address, port = api_url().rsplit(":", 1)
            self.assertEqual(address, "http://127.0.0.1")
            self.assertIn(int(port), range(1, 65536))
            self.assertNotEqual(int(port), occupied.getsockname()[1])

    def test_diagnostico_del_proceso_local(self):
        dev = Mock(BASE="http://127.0.0.1:54321")
        dev.wait_ready.side_effect = SystemExit("La API terminó. Revise el puerto 15080.")
        api = Mock()
        api.poll.return_value = 1
        with self.assertRaises(SystemExit) as failure:
            wait_for_api(dev, api)
        self.assertIn(dev.BASE, str(failure.exception))
        self.assertIn("código 1", str(failure.exception))
        self.assertNotIn("15080", str(failure.exception))
        api.poll.return_value = None
        dev.wait_ready.side_effect = SystemExit("Fallo de disponibilidad de Mailpit")
        with self.assertRaisesRegex(SystemExit, "Mailpit"):
            wait_for_api(dev, api)


class Environment(unittest.TestCase):
    def test_destinos_y_muestra_aislados(self):
        keep = {"PATH": "python", "DOTNET_ROOT": "sdk", "PACC_BROWSER": "msedge",
                "PACC_MINIO_TEST_IMAGE": "local", "PYTHONPATH": "libs"}
        inherited = ["ConnectionStrings__Pacc", "SQLCONNSTR_Pacc", "CUSTOMCONNSTR_Pacc",
                     "ASPNETCORE_ConnectionStrings:Pacc", "DotNet_Avisos__Instituciones__0",
                     "AVISOS:Puerto", "Oidc__Issuer", "Objetos__Endpoint", "Kestrel__Endpoints__Api__Url",
                     "PACC_ACTUALIZAR_MUESTRA", "PACC_TEST_RELEASE", "PACC_GATEWAY", "COMPOSE_PROJECT_NAME", "COMPOSE_FILE"]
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

    def xml(self, group, hits, first=1, class_hits=None):
        path = self.folder.parent / "src" / "Pacc.Application" / "Audit" / "Evento.cs"
        lines = "".join(f'<line number="{n}" hits="{h}"/>' for n, h in enumerate(hits, first))
        duplicate = summary = ""
        if class_hits is not None:
            duplicate = '<method name="Otro" signature="()"><lines><line number="1" hits="0"/></lines></method>'
            rows = "".join(f'<line number="{n}" hits="{h}"/>' for n, h in enumerate(class_hits, first))
            summary = f"<lines>{rows}</lines>"
        (self.folder / f"{group}.xml").write_text(f"""
<coverage lines-covered="{hits.count('1')}" lines-valid="{len(hits)}">
<packages><package name="Pacc.Application"><classes><class name="Evento" filename={quoteattr(str(path))}>
<methods><method name="Leer" signature="()"><lines>{lines}</lines></method>{duplicate}</methods>{summary}
</class></classes></package></packages></coverage>""", encoding="utf-8")

    def test_union(self):
        summarize(self.folder, "test", GROUPS, False)
        result = json.loads((self.folder / "resumen.json").read_text(encoding="utf-8"))
        self.assertEqual(result["passed"], 3)
        self.assertEqual(result["unidad_lineas"], "metodo")
        self.assertEqual(result["cobertura"]["surfaces"]["Auditoría"], {"hits": 5, "lines": 5, "percent": 100})

    def test_clase_con_linea_compartida(self):
        for group, hits in [("a", "11000"), ("b", "01111"), ("final", "11111")]:
            self.xml(group, hits, class_hits=hits)
        summarize(self.folder, "test", GROUPS, False)
        result = json.loads((self.folder / "resumen.json").read_text(encoding="utf-8"))
        self.assertEqual(result["unidad_lineas"], "clase")
        self.assertEqual(result["cobertura"]["total"], {"hits": 5, "lines": 5, "percent": 100})
        self.xml("a", "11000", class_hits="01100")
        with self.assertRaisesRegex(ValueError, "Conteos incongruentes"):
            summarize(self.folder, "test", GROUPS, False)

    def test_no_mezcla_unidades_de_conteo(self):
        self.xml("b", "01111", class_hits="01111")
        with self.assertRaisesRegex(ValueError, "unidad de conteo"):
            summarize(self.folder, "test", GROUPS, False)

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

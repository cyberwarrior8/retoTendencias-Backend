"""Verifica las dependencias directas de proyectos descritas en DEC-02."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

SRC = Path(__file__).resolve().parents[2] / "src"
ALLOWED = {
    "SharedKernel": set(),
    "Domain": {"SharedKernel"},
    "Application": {"Domain", "SharedKernel"},
    "Infrastructure": {"Application", "Domain"},
    "Api": {"Application", "Infrastructure"},
}


class Layers(unittest.TestCase):
    def test_project_references(self):
        for layer, dependencies in ALLOWED.items():
            with self.subTest(layer=layer):
                folder = SRC / f"Pacc.{layer}"
                project = ET.parse(folder / f"Pacc.{layer}.csproj")
                allowed = {SRC / f"Pacc.{dep}" / f"Pacc.{dep}.csproj" for dep in dependencies}
                for item in project.iter("ProjectReference"):
                    target = (folder / item.attrib["Include"].replace("\\", "/")).resolve()
                    self.assertIn(target, allowed)
                    self.assertTrue(target.is_file())
                if layer in ("Domain", "SharedKernel"):
                    self.assertEqual(project.getroot().get("Sdk"), "Microsoft.NET.Sdk")
                    self.assertFalse(project.findall(".//FrameworkReference"))
                    for item in project.iter("PackageReference"):
                        self.assertNotRegex(item.attrib["Include"], "AspNetCore|EntityFrameworkCore")


if __name__ == "__main__":
    unittest.main()

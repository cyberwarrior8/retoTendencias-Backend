"""Unión independiente de las líneas Cobertura, con comprobación del resultado del colector."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from xml.etree import ElementTree

from superficies import surface

REFERENCE = "cb16f321ecf52676c220387d86d7db6b1b350a9b"
GROUPS = {
    "operacional": "operacional",
    "reportes": "exportaciones indicadores imagen_minio documentos auditoria parciales publicacion qa_presupuesto contract",
    "identidad": "instituciones usuarios organizacion permisos controls oidc periodos presupuesto catalogo esquemas",
    "edicion": "cabeceras lineas importaciones envio envio_techos gap07",
    "aprobacion": "aprobacion_presupuesto area qa_aprobacion resoluciones",
    "plan": "avisos consolidacion dgcp versiones",
    "compras": "ordenes procesos solicitudes",
    "local": "local",
}
SMOKE = {"contrato": "contract", "local": "local"}


def read_lines(file, src):
    report = ElementTree.parse(file).getroot()
    methods = {}
    classes = {}
    projected = {}
    for pkg in report.findall("packages/package"):
        for cls in pkg.findall("classes/class"):
            path = Path(cls.attrib["filename"]).relative_to(src).as_posix()
            scope = (pkg.attrib["name"], path, cls.attrib["name"])
            for method in cls.findall("methods/method"):
                key = (*scope, method.attrib["name"], method.attrib["signature"])
                for line in method.findall("lines/line"):
                    number = int(line.attrib["number"])
                    entry = (*key, number)
                    if entry in methods:
                        raise ValueError(f"Línea repetida en {file}")
                    hit = methods[entry] = int(line.attrib["hits"]) > 0
                    row = (*scope, number)
                    projected[row] = projected.get(row, False) or hit
            for line in cls.findall("lines/line"):
                row = (*scope, int(line.attrib["number"]))
                if row in classes:
                    raise ValueError(f"Línea de clase repetida en {file}")
                classes[row] = int(line.attrib["hits"]) > 0
    total = int(report.attrib["lines-valid"]), int(report.attrib["lines-covered"])
    if methods and (len(methods), sum(methods.values())) == total:
        return "metodo", methods
    # Las versiones recientes publican en la raíz la unión de los métodos por clase.
    if classes and classes == projected and (len(classes), sum(classes.values())) == total:
        return "clase", classes
    raise ValueError(f"Conteos incongruentes en {file}")


def measure(lines, group):
    total = Counter(group(key) for key in lines)
    hits = Counter(group(key) for key in lines if lines[key])
    return {k: {"hits": hits[k], "lines": n, "percent": round(100 * hits[k] / n, 4)}
            for k, n in sorted(total.items())}


def metrics(lines):
    return {**measure(lines, lambda key: "total"), **measure(lines, lambda key: key[0]),
            "surfaces": measure(lines, surface)}


def passed(folder, groups, smoke):
    tests = {}
    for group, files in {**groups, "arquitectura": "layers"}.items():
        for name in files.split():
            text = (folder / f"{name}.txt").read_text(encoding="utf-8")
            summaries = re.findall(r"(?m)^Ran (\d+) tests? in [0-9.]+s\n\s*([^\n]+)", text)
            if len(summaries) != 1 or summaries[0][1].strip() != "OK" or name in tests:
                raise ValueError(f"Falta un éxito único de {name}")
            count = int(summaries[0][0])
            if not count:
                raise ValueError(f"No se ejecutaron pruebas de {name}")
            tests[name] = {"group": group, "passed": count}
    if not smoke:
        expected = Counter(p.stem[5:] for p in (folder.parent / "tests").glob("Pacc.*Tests/test_*.py"))
        if Counter(tests.keys()) != expected:
            raise ValueError(f"Revisar los grupos de pruebas {expected - Counter(tests.keys())} "
                             f"{Counter(tests.keys()) - expected}")
    return tests


def summarize(folder, ref, groups, smoke):
    tests = passed(folder, groups, smoke)
    src = (folder.parent / "src").resolve()
    union = {}
    hashes = {}
    unit = None
    for name in [*groups, "final"]:
        file = folder / f"{name}.xml"
        layout, current = read_lines(file, src)
        if unit is not None and unit != layout:
            raise ValueError(f"Cambió la unidad de conteo de líneas en {file}")
        unit = layout
        hashes[name] = hashlib.sha256(file.read_bytes()).hexdigest()
        if union and union.keys() != current.keys():
            raise ValueError(f"Cambió el conjunto de líneas en {file}")
        if name == "final":
            if union != current:
                raise ValueError("La fusión del colector difiere de la unión de los grupos")
        else:
            for key, hit in current.items():
                union[key] = hit or union.get(key, False)
    physical = {}
    for key, hit in union.items():
        point = (key[0], key[1], key[-1])
        physical[point] = hit or physical.get(point, False)
    if ref == REFERENCE and unit == "metodo" and (len(union), len(physical)) != (8688, 6668):
        raise ValueError("El conjunto de líneas no coincide con la referencia cb16f32")
    results = {"commit": ref, "smoke": smoke, "passed": sum(case["passed"] for case in tests.values()),
               "tests": tests, "sha256_cobertura": hashes, "unidad_lineas": unit,
               "cobertura": metrics(union), "deduplicated": metrics(physical)}
    (folder / "resumen.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Pruebas aprobadas", results["passed"], "Cobertura", results["cobertura"]["total"])
    if not smoke and 5 * sum(union.values()) <= 4 * len(union):
        raise SystemExit("AC-03 exige una cobertura superior al 80 %")

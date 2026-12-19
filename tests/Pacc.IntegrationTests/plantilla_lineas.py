"""Crear las muestras académicas de BE-03-04 sin depender de una instalación de Excel."""
from io import BytesIO
from pathlib import Path
import sys
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED

HEADER = ("version_plantilla,codigo_insumo,rubro,descripcion_tecnica,precio_unitario,"
          "cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4\n")
ROW = "PACC-REQ-V1,PAPEL,Oficina,Resma,10.01,0.5,1.5,0,0\n"
CSV = (HEADER + ROW).encode()

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"
SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml."


def excel(control=None, short=False, changes=None):
    """Cada cambio indica la celda, su tipo XML y el valor o expresión de la prueba."""
    changes = changes or {}
    out = BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as book:
        sheets = {"Lineas": [text.strip().split(",")[int(short):] for text in [HEADER, ROW]]}
        if control:
            sheets["Control"] = [["version_plantilla", control]]
        types = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                 '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                 f'<Override PartName="/xl/workbook.xml" ContentType="{SHEET}sheet.main+xml"/>')
        manifest = f'<workbook xmlns="{MAIN}" xmlns:r="{RELS}"><sheets>'
        rels = f'<Relationships xmlns="{PACKAGE}">'
        book.writestr("_rels/.rels", rels + f'<Relationship Id="rId1" Type="{RELS}/officeDocument" '
                      'Target="xl/workbook.xml"/></Relationships>')
        for n, (name, rows) in enumerate(sheets.items(), start=1):
            path = f"worksheets/sheet{n}.xml"
            types += f'<Override PartName="/xl/{path}" ContentType="{SHEET}worksheet+xml"/>'
            manifest += f'<sheet name="{name}" sheetId="{n}" r:id="rId{n}"/>'
            rels += f'<Relationship Id="rId{n}" Type="{RELS}/worksheet" Target="{path}"/>'
            xml = f'<worksheet xmlns="{MAIN}"><sheetData>'
            for i, row in enumerate(rows, start=1):
                xml += f'<row r="{i}">'
                for j, value in enumerate(row):
                    ref = chr(65 + j) + str(i)
                    kind = "n" if name == "Lineas" and i > 1 and j >= 4 - int(short) else "inlineStr"
                    if name == "Lineas":
                        kind, value = changes.get(ref, (kind, value))
                    if kind == "f":
                        content = f'<f>{escape(value)}</f><v>99</v>'
                        kind = "n"
                    elif kind == "inlineStr":
                        content = f'<is><t>{escape(value)}</t></is>'
                    else:
                        content = f'<v>{escape(value)}</v>'
                    xml += f'<c r="{ref}" t="{kind}">{content}</c>'
                xml += '</row>'
            book.writestr("xl/" + path, xml + '</sheetData></worksheet>')
        book.writestr("[Content_Types].xml", types + '</Types>')
        book.writestr("xl/workbook.xml", manifest + '</sheets></workbook>')
        book.writestr("xl/_rels/workbook.xml.rels", rels + '</Relationships>')
    return out.getvalue()


if __name__ == "__main__":
    root = Path(sys.argv[1])
    root.mkdir(parents=True, exist_ok=True)
    (root / "lineas.csv").write_bytes(CSV)
    (root / "lineas.xlsx").write_bytes(excel())
    (root / "control.xlsx").write_bytes(excel("PACC-REQ-V1", True))
    (root / "errores.xlsx").write_bytes(excel(changes={
        "E2": ("e", "#VALUE!"), "G2": ("e", "#REF!"), "H2": ("f", "1+2")}))

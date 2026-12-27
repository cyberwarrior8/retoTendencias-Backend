"""GAP-07. Comparar el formulario y las plantillas con la muestra documentada en docs/GAP-07.md."""
import unittest
from uuid import uuid4

from plantilla_lineas import HEADER, excel
from test_cabeceras import A, ADMIN, OPTIONS, ROUTE, EscenarioBorrador, operation
import test_catalogo
import test_importaciones
from test_envio import balances
from test_lineas import ITEMS, PAPER, save

CODE = "ENS-ESCANER"
DETAIL = f"PACC-REQ-V1,{CODE},Tecnología,Escáner,10.01,0.5,1.5,0,0\n"
EXPECTED = ["5.01", "15.02", "0.00", "0.00", "20.03"]


class ExcelAcademico(EscenarioBorrador):
    upload = test_importaciones.Importaciones.upload

    def test_muestra(self):
        self.ejecutar("021_importaciones", self.flow)

    def flow(self, db):
        [period] = self.request(A, 200, OPTIONS)["periodos"]
        year = period["anio"]
        limit = self.request(ADMIN, 201, f"/api/v1/presupuesto/{period['ejercicioId']}/techos", "POST",
                             {"nivel": "INSTITUCIONAL", "moneda": "DOP", "monto": "100.00"})
        self.assertEqual(limit["disponible"], "100.00")
        before = balances(db)
        for kind, code, label in (("unspsc", "43211711", "Escáner"), ("unidades", "UND", "Unidad"),
                                  ("auxiliares", "2.6.1.3.01", "Equipo Computacional")):
            self.request(ADMIN, 200, "/api/v1/catalogo/referencias/gestion", "PUT",
                         {"tipo": kind, "codigo": code, "nombre": label, "activo": True, "revisionEsperada": 0})
        row = f"PACC-CAT-V1,{CODE},Escáner,,43211711,2.6.1.3.01,UND,10.01,ACTIVO,{year}-01-01\n"

        def catalog(content, status):
            return test_catalogo.Catalogo.upload(self, (test_catalogo.COLUMNS + content).encode(), status,
                                                 reference="gap07", user=ADMIN)

        bad = catalog(row * 2, 422)
        self.assertTrue(any(e["codigo"] == "CODIGO_INSUMO_DUPLICADO" and e["fila"] == 3 for e in bad["errores"]))
        lookup = ITEMS + "?vista=historial&codigo=" + CODE
        self.assertEqual(self.request(ADMIN, 200, lookup)["total"], 0)
        self.assertEqual(balances(db), before)
        receipt = catalog(row, 200)
        self.assertEqual(catalog(row, 200), receipt)
        self.assertEqual(self.request(ADMIN, 200, lookup)["total"], 1)

        def new():
            data = operation({k: period[k] for k in ("ejercicioId", "periodoId", "anio")}, departamentoId=11)
            return ROUTE + "/" + self.request(A, 201, ROUTE, "POST", data)["requerimientoId"]

        manual = PAPER | {"codigoInsumo": CODE, "rubro": "Tecnología", "descripcionTecnica": "Escáner"}
        [line] = self.request(A, 200, new() + "/lineas", "PUT", save(1, manual))["lineas"]
        self.assertEqual([line[f"importeT{i}"] for i in range(1, 5)] + [line["importeAnual"]], EXPECTED)
        self.assertEqual([line[k] for k in ("codigoUnspsc", "codigoAuxiliar", "codigoUnidad")],
                         ["43211711", "2.6.1.3.01", "UND"])
        variants = {"B2": ("inlineStr", CODE), "C2": ("inlineStr", "Tecnología"), "D2": ("inlineStr", "Escáner")}
        for fmt, content in (("csv", (HEADER + DETAIL).encode()), ("xlsx", excel(changes=variants))):
            path = new()
            self.path = path + "/importaciones"
            ref = str(uuid4())
            missing = (HEADER + DETAIL.replace("10.01", "")).encode() if fmt == "csv" else excel(
                changes=variants | {"E2": ("inlineStr", "")})
            invalid = self.upload(422, missing, fmt, ref=ref)
            self.assertEqual([(e["fila"], e["campo"]) for e in invalid["errores"]], [(2, "precio_unitario")])
            self.assertEqual(self.request(A, 200, path + "/lineas")["lineas"], [])
            self.assertEqual(balances(db), before)
            preview = self.upload(content=content, fmt=fmt, ref=ref)
            args = dict(content=content, fmt=fmt, ref=ref, preview=preview)
            result = self.upload(**args)
            self.assertEqual(result, self.upload(**args))
            [saved] = self.request(A, 200, path + "/lineas")["lineas"]
            self.assertEqual(saved | {"lineaId": line["lineaId"]}, line)
        self.assertEqual(balances(db), before)
        print(f"Ejercicio {year} · {CODE} · formulario, CSV y XLSX · {EXPECTED}")


if __name__ == "__main__":
    unittest.main(verbosity=2)

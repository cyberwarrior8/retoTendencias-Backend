"""BE-07-03. ESC-034/035. Recepciones, facturas y pagos a partir de una orden real."""
from decimal import Decimal
import unittest

from escenario_aprobacion import B
from escenario_ejecucion import DosInstituciones, documento
from test_cabeceras import operation
from test_envio import balances


class Parciales(DosInstituciones):
    def test_parciales(self):
        self.ejecutar("036_parciales", self.flujo)

    def flujo(self, db):
        self.publicar_dos()
        a = self.solicitud(self.oficina(self.lineas()))
        b = self.publicar_b(db)
        saldo = balances(db)
        historial = []

        def guardar(*args):
            datos = documento(a, *args)
            r = self.registrar(a, datos)
            self.assertEqual(self.registrar(a, datos), r)
            for key in ("expedienteId", "tipo", "origenId", "moneda", "importe", "fecha", "referenciaOperacion"):
                self.assertEqual(r[key], datos[key])
            self.assertEqual(r["usuarioId"], self.users["compras-a"])
            historial.append(r)
            return r["registroId"]

        def rechazar(datos, status, code=None):
            error = self.registrar(a, datos, status)
            if code:
                self.assertEqual(error["code"], code)
            self.assertEqual(self.historial(a)["registros"], historial)

        orden = guardar("orden", "OC-1", "7.51", "1.5")
        contrato = guardar("contrato", "CT-1", "7.51", "1.5", orden, "02-02")
        recepcion = documento(a, "recepcion", "REC-1", "4.00", "0.75", contrato, "02-03")
        rechazar(recepcion | {"origenId": orden}, 409, "ORIGEN_INCOMPATIBLE")
        rechazar(recepcion | {"fecha": f"{a['anio']}-02-01"}, 422, "FECHA_INCOMPATIBLE")
        rechazar(recepcion | {"cantidad": None}, 422)
        r1 = guardar("recepcion", "REC-1", "4.00", "0.75", contrato, "02-03")
        rechazar(operation(recepcion, numero="REC-2"), 409, "IMPORTE_EXCEDIDO")
        rechazar(operation(recepcion, numero="REC-2", cantidad="0.7501", importe="3.51"), 409, "CANTIDAD_EXCEDIDA")
        r2 = guardar("recepcion", "REC-2", "3.51", "0.75", contrato, "02-04")
        f1 = guardar("factura", "FAC-1", "4.00", None, r1, "02-05")
        f2 = documento(a, "factura", "fac-1", "3.51", None, r2, "02-05")
        rechazar(f2, 409, "NUMERO_DUPLICADO")
        rechazar(f2 | {"numero": "FAC-2", "importe": "3.52"}, 409, "IMPORTE_EXCEDIDO")
        rechazar(f2 | {"numero": "FAC-2", "cantidad": "1"}, 422)
        f2 = guardar("factura", "FAC-2", "3.51", None, r2, "02-05")

        # Dos pagos compiten por la misma factura con intenciones distintas.
        left = documento(a, "pago", "P-1", "3.00", None, f1, "02-06")
        right = operation(left, numero="P-2")
        (ok, saved), (conflict, error) = self.solapar(db, left, right, ejecucion_de=a["solicitudId"])
        self.assertEqual((ok, conflict, error["code"]), (200, 409, "IMPORTE_EXCEDIDO"))
        historial.append(saved)
        self.assertEqual(self.historial(a)["registros"], historial)
        rechazar(operation(left, numero="P-3", moneda="USD"), 422, "MONEDA_INCOMPATIBLE")
        rechazar(operation(left, numero="P-3", fecha=f"{a['anio']+1}-02-08"), 422, "FECHA_INCOMPATIBLE")
        rechazar(operation(left, numero="P-3", importe="1.01"), 409, "IMPORTE_EXCEDIDO")
        guardar("pago", "P-3", "1.00", None, f1, "02-07")
        guardar("pago", "P-4", "2.00", None, f2, "02-08")
        registros = self.historial(a)["registros"]
        self.assertEqual(registros, historial)
        for tipo, total in (("orden", "7.51"), ("contrato", "7.51"), ("recepcion", "7.51"),
                            ("factura", "7.51"), ("pago", "6.00")):
            self.assertEqual(sum(Decimal(r["importe"]) for r in registros if r["tipo"] == tipo), Decimal(total))
        self.assertEqual(sum(Decimal(r["cantidad"]) for r in registros if r["tipo"] == "recepcion"), Decimal("1.5"))

        # Sin contrato, B puede recibir sobre su propia orden. No se admite mezclar las dos vías.
        ob = self.registrar(b, documento(b, "orden", "OC-1", "2.50", "1"), actor=B)["registroId"]
        rb = self.registrar(b, documento(b, "recepcion", "REC-1", "2.50", "1", ob), actor=B)["registroId"]
        self.registrar(b, documento(b, "contrato", "CT-1", "2.50", "1", ob), 409, B)
        rechazar(documento(a, "factura", "FAC-3", "2.50", None, rb), 404)
        otro = self.registrar(b, documento(b, "factura", "FAC-1", "2.50", None, rb), actor=B)
        rechazar(operation(left, numero="P-5", origenId=otro["registroId"]), 404)
        self.assertEqual(len(self.historial(b, actor=B)["registros"]), 3)
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.evento_auditoria
            WHERE entidad='registro_ejecucion' AND tenant_id=101"""), str(len(historial)))
        self.assertEqual(balances(db), saldo)


if __name__ == "__main__":
    unittest.main()

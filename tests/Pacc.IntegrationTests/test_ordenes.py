"""BE-07-01. ESC-035 con orden y contrato, dos expedientes y dos instituciones."""
from concurrent.futures import ThreadPoolExecutor
import unittest

from escenario_aprobacion import ADMIN, B
from escenario_compras import SEGUNDO
from escenario_ejecucion import DosInstituciones, documento
from test_cabeceras import operation
from test_envio import balances


class Ordenes(DosInstituciones):
    def test_ordenes(self):
        self.ejecutar("035_ejecucion", self.flujo)

    def flujo(self, db):
        self.publicar_dos()
        a = self.solicitud(self.oficina(self.lineas()))
        self.assertEqual((a["importe"], a["cantidad"], a["codigoUnidad"], a["registros"]), ("7.51", "1.5000", "RES", []))
        b = self.publicar_b(db)
        antes = balances(db)
        orden = documento(a, "orden", "oc-2027/01", "6.50", "1.2500")
        self.historial(a, 403, ADMIN)
        self.historial(a, 404, B)
        self.registrar(a, orden, 403, ADMIN)
        self.registrar(a, orden, 404, B)
        self.registrar(a, orden | {"expedienteId": b["expedienteId"]}, 404)
        self.registrar(a, orden | {"tenantId": 202}, 400)
        self.registrar(a, {k: v for k, v in orden.items() if k != "fecha"}, 400)
        for fecha in ("0001-01-01", "9999-12-31"):
            self.assertEqual(self.registrar(a, orden | {"fecha": fecha}, 422)["code"], "FECHA_INCOMPATIBLE")
        for patch in ({"numero": " A"}, {"numero": "Z" * 51}, {"tipo": "otro"}, {"origenId": 1},
                      {"importe": "0.00"}, {"importe": "0.001"}, {"cantidad": "0.00001"}, {"cantidad": None},
                      {"moneda": "USD"}, {"fecha": f"{a['anio']-1}-01-01"}):
            self.registrar(a, orden | patch, 422)
        for patch, code in [({"importe": "7.52"}, "IMPORTE_EXCEDIDO"), ({"cantidad": "1.5001"}, "CANTIDAD_EXCEDIDA")]:
            self.assertEqual(self.registrar(a, orden | patch, 409)["code"], code)
        self.assertEqual(self.historial(a), a)

        with ThreadPoolExecutor(2) as pool:
            first, again = pool.map(lambda item: self.registrar(a, item), [orden, orden])
        self.assertEqual(first, again)
        self.assertEqual((first["numero"], first["usuarioId"]), ("OC-2027/01", self.users["compras-a"]))
        self.assertEqual(self.registrar(a, orden, 409, SEGUNDO)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.registrar(a, operation(orden, numero="OC-2027/01"), 409)["code"], "NUMERO_DUPLICADO")
        self.assertEqual(self.registrar(a, operation(orden, numero="OC-2", importe="1.02", cantidad="0.25"), 409)
                         ["code"], "IMPORTE_EXCEDIDO")
        otro = self.registrar(b, documento(b, "orden", first["numero"], "2.50", "1"), actor=B)
        self.assertEqual(otro["numero"], first["numero"])
        self.assertNotEqual(otro["expedienteId"], first["expedienteId"])
        contrato = documento(a, "contrato", "ct-01", "6.50", "1.25", first["registroId"], "02-03")
        self.registrar(a, contrato | {"origenId": otro["registroId"]}, 404)
        self.registrar(a, contrato | {"fecha": f"{a['anio']}-01-31"}, 422)
        self.registrar(a, contrato | {"importe": "6.51"}, 409)
        self.registrar(a, contrato | {"cantidad": "1.26"}, 409)
        db.sql("""ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT simular
                    CHECK (accion<>'RegistrarContrato') NOT VALID""")
        try:
            self.assertEqual(self.registrar(a, contrato, 503)["code"], "AUDITORIA_NO_DISPONIBLE")
        finally:
            db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT simular")
        self.assertEqual(self.historial(a), a | {"registros": [first]})
        second = self.registrar(a, contrato)
        self.assertEqual(second["origenId"], first["registroId"])
        self.assertEqual(self.registrar(a, contrato), second)
        self.assertEqual(self.registrar(a, operation(contrato, origenId=second["registroId"]), 409)["code"],
                         "ORIGEN_INCOMPATIBLE")
        self.assertEqual(self.historial(a, actor=SEGUNDO), a | {"registros": [first, second]})
        self.assertEqual(self.historial(b, actor=B), b | {"registros": [otro]})
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE entidad='registro_ejecucion'"), "3")
        self.assertEqual(antes, balances(db))


if __name__ == "__main__":
    unittest.main()

"""CU-050. Resolver la segunda escritura aunque el expediente ya se haya confirmado."""
import unittest

from escenario_aprobacion import ADMIN, B
from escenario_compras import COMPRAS, SEGUNDO, PROCESOS, EscenarioCompras, compra
from test_cabeceras import operation
from test_envio import balances
from test_lineas import PAPER

SOLICITUDES = "/api/v1/compras/solicitudes"


class Solicitudes(EscenarioCompras):
    def test_solicitudes(self):
        self.ejecutar("033_solicitudes", self.flujo)

    def generar(self, proceso, payload, status=200, actor=COMPRAS):
        return self.request(actor, status, f"{PROCESOS}/{proceso}/solicitud", "POST", payload)

    def flujo(self, db):
        self.publicar_dos()
        antes = balances(db)
        self.assertEqual(self.request(COMPRAS, 200, PROCESOS), [])
        libre = self.oficina(self.lineas())
        self.assertEqual(libre["procesosActivos"], [])
        alta = compra(libre)
        proceso = self.iniciar(alta)
        pid = proceso["procesoId"]
        pendiente = {"proceso": proceso, "solicitud": None}
        self.assertEqual(self.request(COMPRAS, 200, PROCESOS), [pendiente])
        self.assertEqual(self.oficina(self.lineas())["procesosActivos"], [pid])
        self.assertEqual(self.recibo(alta), proceso)
        op = operation({"revisionEsperada": proceso["revision"]})
        self.generar(pid, op, 403, ADMIN)
        self.generar(pid, op, 404, B)
        self.generar(pid + 999, op, 404)
        self.generar(pid, op | {"revisionEsperada": 0}, 422)
        self.generar(pid, op | {"referenciaOperacion": "00000000-0000-0000-0000-000000000000"}, 422)
        for campo in ("expedienteId", "versionId", "tenantId", "modalidad", "importe", "procesoId"):
            self.generar(pid, op | {campo: 202}, 400)
        self.assertEqual(self.generar(pid, op | {"revisionEsperada": 2}, 409)["code"], "REVISION_OBSOLETA")

        db.sql("""ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT simular
            CHECK (accion<>'GenerarSolicitud') NOT VALID""")
        try:
            self.assertEqual(self.generar(pid, op, 503)["code"], "AUDITORIA_NO_DISPONIBLE")
        finally:
            db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT simular")
        self.assertEqual(self.request(COMPRAS, 200, PROCESOS), [pendiente])
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.solicitud_compra"), "0")
        self.assertEqual(self.iniciar(alta), proceso)

        # La respuesta puede perderse con el expediente ya confirmado. Ambas llamadas deben converger.
        (ok, ficha), (again, copia) = self.solapar(db, op, op, solicitud_de=pid)
        self.assertEqual((ok, again, copia), (200, 200, ficha))
        self.assertEqual(ficha["proceso"], proceso)
        solicitud = ficha["solicitud"]
        sid = solicitud["solicitudId"]
        self.assertEqual(solicitud["numero"], f"SC-{sid}")
        self.assertTrue(solicitud["creada"])
        self.assertEqual(solicitud["referenciaOperacion"], op["referenciaOperacion"])
        path = f"{SOLICITUDES}/{sid}"
        self.assertEqual(self.request(COMPRAS, 200, path), ficha)
        self.assertEqual(self.request(SEGUNDO, 200, PROCESOS), [ficha])
        self.assertEqual(self.generar(pid, op), ficha)
        self.assertEqual(self.generar(pid, op, 409, SEGUNDO)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.generar(pid, operation(op), 409, SEGUNDO)["code"], "SOLICITUD_EXISTENTE")
        self.request(B, 404, path)
        self.request(ADMIN, 403, path)
        self.assertEqual(self.request(B, 200, PROCESOS), [])
        self.request(ADMIN, 403, PROCESOS)
        self.assertEqual(balances(db), antes)

        otro = self.iniciar(compra(self.oficina(self.lineas(), trimestre=2), "DEMO-B"))
        segundo = otro["procesoId"]
        self.assertEqual(self.generar(segundo, op, 409)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.aprobar_presupuesto(self.aprobar_area(11, PAPER))
        nueva = self.consolidar(self.nueva())["version"]
        self.publicar_version(nueva["versionId"])
        linea = self.oficina(self.lineas())
        self.assertNotEqual(linea["versionId"], proceso["versionId"])
        self.assertEqual((linea["importe"], linea["procesosActivos"]), ("12.52", [pid]))
        self.assertEqual(self.iniciar(compra(linea), 409)["code"], "PROCESO_ACTIVO")
        self.assertEqual(self.request(COMPRAS, 200, path), ficha)
        self.assertEqual(self.generar(pid, op), ficha)
        (creado, nueva_ficha), (fallo, error) = self.solapar(db, operation(op), operation(op), solicitud_de=segundo)
        self.assertEqual((creado, fallo, error["code"]), (200, 409, "SOLICITUD_EXISTENTE"))
        self.assertEqual(nueva_ficha["proceso"], otro)
        self.assertNotEqual(nueva_ficha["solicitud"]["solicitudId"], sid)
        self.assertEqual(self.request(COMPRAS, 200, PROCESOS), [nueva_ficha, ficha])
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.solicitud_compra;
            SELECT count(*) FROM pacc.expediente;
            SELECT count(*) FROM pacc.evento_auditoria WHERE accion='GenerarSolicitud'"""), "2\n2\n2")


if __name__ == "__main__":
    unittest.main()

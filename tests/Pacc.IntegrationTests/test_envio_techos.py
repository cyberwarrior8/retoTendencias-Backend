"""BE-04-01. Límites simultáneos de dos líneas, sin reserva durante el envío."""
import unittest

from test_cabeceras import A, ADMIN, ROUTE, EscenarioBorrador, operation
from test_envio import CONTEXT, QUEUE, balances, send, setup_draft
from test_lineas import EXTRA, ITEM, ITEMS, PAPER, save


class TechosEnvio(EscenarioBorrador):
    def test_techos_simultaneos(self):
        self.ejecutar("022_envio", self.comprobar, ("026_avisos",))

    def comprobar(self, db):
        self.request(ADMIN, 201, ITEMS, "POST", operation(ITEM))
        datos = setup_draft(self)
        ejercicio, proyecto, fuente = (datos[k] for k in ("ejercicioId", "proyectoId", "fuenteId"))
        rid = self.request(A, 201, ROUTE, "POST", operation(datos))["requerimientoId"]
        url = f"{ROUTE}/{rid}"
        enviar = url + "/acciones"
        detalle = self.request(A, 200, url + "/lineas", "PUT", save(1, PAPER, EXTRA))
        self.assertEqual(detalle["montoAnual"], "95.03")
        accion = send(2, motivo="Dos líneas")
        recibo = enviar + "/" + accion["referenciaOperacion"]
        self.request(A, 400, enviar, "POST", accion | {"montoAnual": "0.01"})

        def rechazar(nivel, codigo="PRESUPUESTO_INSUFICIENTE"):
            antes = balances(db)
            error = self.request(A, 409, enviar, "POST", accion)
            self.assertEqual(error["code"], codigo)
            self.assertIn(nivel, error["errors"]["montoAnual"][0])
            self.request(A, 404, recibo)
            self.assertEqual(self.request(A, 200, url + "/lineas"), detalle)
            self.assertEqual(self.request(A, 200, QUEUE), [])
            self.assertEqual(balances(db), antes)
            self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='EnviarRevision'"), "0")

        db.sql(CONTEXT + f"""
            INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,departamento_id,proyecto_id,monto,sujeto)
            VALUES (101,{ejercicio},'DOP','INSTITUCIONAL',NULL,NULL,500,'ensayo'),
                   (101,{ejercicio},'DOP','DEPARTAMENTAL',11,NULL,200,'ensayo'),
                   (101,{ejercicio},'DOP','PROYECTO',NULL,{proyecto},100,'ensayo');""")
        # El techo general no reemplaza al específico. Cero y ausencia son resultados distintos.
        rechazar("PROYECTO", "TECHO_NO_CONFIGURADO")
        db.sql(CONTEXT + f"""
            INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,proyecto_id,fuente_id,monto,sujeto)
            VALUES (101,{ejercicio},'DOP','PROYECTO',{proyecto},{fuente},0,'ensayo');""")
        rechazar("PROYECTO")

        # Cada techo, por separado, impide el envío por un centavo. El resto alcanza.
        db.sql(CONTEXT + "UPDATE pacc.techo SET monto=95.03,revision=revision+1 WHERE tenant_id=101")
        limites = db.sql("SELECT techo_id,nivel FROM pacc.techo WHERE tenant_id=101 ORDER BY techo_id").splitlines()
        self.assertEqual(len(limites), 4)
        for fila in limites:
            clave, nivel = fila.split("|")
            with self.subTest(techo=clave, nivel=nivel):
                cambio = CONTEXT + f"""UPDATE pacc.techo SET monto={{}},revision=revision+1
                    WHERE tenant_id=101 AND techo_id={int(clave)}"""
                db.sql(cambio.format("95.02"))
                rechazar(nivel)
                db.sql(cambio.format("95.03"))

        antes = balances(db)
        envio = self.request(A, 200, enviar, "POST", accion)
        self.assertEqual((envio["estado"], envio["revisionActual"], envio["montoAnual"]), ("en_revision", 3, "95.03"))
        self.assertEqual(balances(db), antes)
        # El mismo UUID recupera la decisión ya confirmada aunque el saldo actual no alcance.
        db.sql(CONTEXT + """UPDATE pacc.techo SET monto=10,revision=revision+1
            WHERE tenant_id=101 AND fuente_id IS NOT NULL""")
        despues = balances(db)
        self.assertNotEqual(antes, despues)
        self.assertEqual(self.request(A, 200, recibo), envio)
        self.assertEqual(self.request(A, 200, enviar, "POST", accion), envio)
        self.assertEqual(balances(db), despues)
        [pendiente] = self.request(A, 200, QUEUE)
        self.assertEqual(pendiente["requerimientoId"], rid)
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.evento_auditoria
            WHERE accion='EnviarRevision' AND revision=3 AND anterior->>'estado'='borrador'
            AND posterior->>'estado'='en_revision'"""), "1")
        self.assertEqual(db.sql("""SELECT count(*),sum(importe_anual) FROM pacc.linea_requerimiento
            WHERE revision=3 AND tenant_id=101"""), "2|95.03")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.transicion_requerimiento"), "1")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.movimiento_presupuestario"), "0")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.operacion_presupuestaria"), "0")


if __name__ == "__main__":
    unittest.main(verbosity=2)

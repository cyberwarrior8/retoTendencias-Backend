"""BE-09-02 · RF-023. Filtros, páginas estables y conciliación de dos instituciones."""
from datetime import datetime, timedelta, timezone
from time import perf_counter
import unittest

from escenario_aprobacion import A
from escenario_compras import COMPRAS
from escenario_ejecucion import documento
from escenario_operacional import EscenarioOperacional, NORTE, SOLO_B, SUR, TALLER
from escenario_reportes import AUDITOR, AUTORIDAD_B, CONSULTOR
from test_envio import balances


def totales(orden="0.00", contrato="0.00", recepcion="0.00", factura="0.00", pago="0.00"):
    return {"orden": orden, "contrato": contrato, "recepcion": recepcion, "factura": factura, "pago": pago}


TOTAL = totales("27.54", "4.00", "12.51", "11.00", "6.00")
DEPTO_11 = totales("7.51", "4.00", "7.50", "7.00", "5.00")
DEPTO_12 = totales("20.03", "0.00", "5.01", "4.00", "1.00")
COMBINADO = totales("4.00", "4.00", "4.00", "2.00", "1.00")


class Operacional(EscenarioOperacional):
    def test_operacional(self):
        self.ejecutar("038_operacional", self.verificar)

    def verificar(self, db):
        self.muestra(db)
        saldo = balances(db)
        self.ordenes(db)
        inicio = perf_counter()
        actual = self.compras(limite=100)
        print(f"Reporte operativo con {actual['totalFilas']} filas en {(perf_counter()-inicio)*1000:.1f} ms.")
        self.assertEqual(actual["periodo"]["moneda"], "DOP")
        self.assertEqual(actual["versionId"], self.publicacion["versionId"])
        self.assertEqual((actual["totalFilas"], actual["totales"]), (18, TOTAL))
        self.assertEqual(self.panel(corte=actual["corte"])["total"]["ejecutado"], TOTAL["pago"])
        self.assertEqual(self.compras(AUDITOR, corte=actual["corte"], limite=100), actual)
        self.filas(actual)
        self.paginas(actual)
        self.aislamiento()
        self.cortes(actual)
        self.assertEqual(balances(db), saldo)

        nueva = self.nueva_publicacion()
        vigente = self.compras(limite=100)
        self.assertNotEqual(nueva["versionId"], actual["versionId"])
        self.assertEqual(vigente["versionId"], nueva["versionId"])
        self.assertEqual(vigente["filas"], actual["filas"])
        self.assertEqual(self.compras(corte=actual["corte"], limite=100), actual)

    def ordenes(self, db):
        cab, original = self.cabecera_11, self.orden_11
        ficha = self.historial(cab)
        partidas = {r["partidaId"] for r in ficha["partidas"]}
        self.assertTrue({self.partida_11, self.partida_12} <= partidas)
        self.assertFalse({self.partida_usd, self.partida_b} & partidas)
        registros = ficha["registros"]
        primera = registros[0]
        self.assertEqual((primera["numero"], primera["proveedor"], primera["partidaId"]),
                         ("OC-1", NORTE, self.partida_11))
        self.assertEqual(self.registrar(cab, original), primera)
        for patch in ({"proveedor": SUR}, {"partidaId": self.partida_12}):
            error = self.registrar(cab, original | patch, 409)
            self.assertEqual(error["code"], "CONFLICTO_IDEMPOTENCIA")
        for patch in ({"proveedor": NORTE}, {"partidaId": self.partida_11}):
            hijo = documento(cab, "contrato", "CT-INVALIDO", "1.00", "0.1", primera["registroId"], **patch)
            self.registrar(cab, hijo, 422)
        self.assertEqual(self.historial(cab)["registros"], registros)

        # El cierre posterior no deshace un vínculo confirmado ni invalida su recibo.
        db.sql(f"""UPDATE pacc.partida SET activo=false
            WHERE tenant_id=101 AND ejercicio_id={self.draft['ejercicioId']} AND partida_id={self.partida_11}""")
        self.assertEqual(self.registrar(cab, original), primera)
        # Una solicitud libre descarta que el rechazo se deba al saldo de OC-1.
        libre = self.solicitud(self.oficina(self.lineas(), 11, 2))
        self.assertNotIn(self.partida_11, [p["partidaId"] for p in libre["partidas"]])
        for proveedor in ("", " Oficina", "A\nB", "x" * 121):
            datos = documento(libre, "orden", "OC-INVALIDA", "1.00", "0.1", proveedor=proveedor)
            self.registrar(libre, datos, 422)
        for partida in (self.partida_b, self.partida_usd, self.partida_11):
            datos = documento(libre, "orden", "OC-AJENA", "1.00", "0.1", proveedor=NORTE, partidaId=partida)
            self.registrar(libre, datos, 404)
        self.assertEqual(self.historial(libre)["registros"], [])

    def filas(self, actual):
        filas = actual["filas"]
        self.assertEqual(len({r["registroId"] for r in filas}), 18)
        self.assertEqual(filas, sorted(filas, key=lambda r: (r["fecha"], r["registroId"])))
        self.assertEqual([r["numero"] for r in filas], [
            "OC-1", "OC-2", "CT-1", "REC-1", "REC-2", "REC-3", "FAC-1", "FAC-3", "P-1", "P-4",
            "OC-3", "REC-4", "FAC-4", "P-5", "FAC-2", "OC-4", "P-2", "P-3"])
        por_id = {r["registroId"]: r for r in filas}
        dimensiones = {
            "OC-1": (NORTE, self.partida_11, "PT-11"),
            "OC-2": (SUR, self.partida_11, "PT-11"),
            "OC-3": (TALLER, self.partida_12, "PT-12"),
            "OC-4": (None, None, None),
        }
        for row in filas:
            self.assertRegex(row["importe"], r"^[0-9]+\.[0-9]{2}$")
            self.assertEqual(row["versionId"], self.publicacion["versionId"])
            self.assertEqual((row["codigoAuxiliar"], row["rubro"]), ("211101", "Oficina"))
            self.assertEqual(row["trimestre"], 1 + (int(row["fecha"][5:7]) - 1) // 3)
            project = self.proyecto_11 if row["departamentoId"] == 11 else self.proyecto_12
            self.assertEqual([p["proyectoId"] for p in row["proyectos"]], [project])
            if row["tipo"] == "orden":
                self.assertIsNone(row["origenId"])
                expected = dimensiones[row["numero"]]
            else:
                source = por_id[row["origenId"]]
                for key in ("solicitudId", "expedienteId", "grupoId", "departamentoId"):
                    self.assertEqual(row[key], source[key])
                expected = (source["proveedor"], source["partidaId"], source["partida"])
            self.assertEqual((row["proveedor"], row["partidaId"], row["partida"]), expected)

    def paginas(self, actual):
        filters = self.combinacion()
        primera = self.compras(**filters, limite=2)
        for key, value in filters.items():
            self.assertEqual((primera["periodo"] if key in ("periodoId", "moneda") else primera)[key], value)
        inicio = perf_counter()
        pages = [primera] + [self.compras(**filters, limite=2, pagina=n, corte=primera["corte"]) for n in (2, 3)]
        print(f"Cinco filtros y seis filas. Páginas 2 y 3 en {(perf_counter()-inicio)*1000:.1f} ms.")
        for n, page in enumerate(pages, start=1):
            self.assertEqual((page["pagina"], page["limite"], page["totalFilas"]), (n, 2, 6))
            self.assertEqual(page["corte"], primera["corte"])
            self.assertEqual(page["totales"], COMBINADO)
        joined = [r for page in pages for r in page["filas"]]
        self.assertEqual([r["numero"] for r in joined], ["OC-1", "CT-1", "REC-1", "REC-2", "FAC-1", "P-1"])
        self.assertEqual(joined, [r for r in actual["filas"] if r["trimestre"] == 1 and r["proveedor"] == NORTE])
        for invalid in ({"pagina": 0}, {"pagina": 2}, {"limite": 0}, {"limite": 101}, {"moneda": "USD"},
                        {"trimestre": 5}, {"corte": "2026-01-01T00:00:00"}):
            self.compras(status=422, **invalid)

    def aislamiento(self):
        for actor in (A, COMPRAS):
            self.compras(actor, 403)
        self.compras(AUTORIDAD_B, 404)
        for foreign in ({"periodoId": self.periodo_b}, {"proyectoId": self.proyecto_b}, {"departamentoId": 22},
                        {"partidaId": self.partida_b}, {"partidaId": self.partida_usd}):
            self.compras(status=404, **foreign)
        otro = self.compras(AUTORIDAD_B, periodoId=self.periodo_b)
        self.assertEqual((otro["totalFilas"], otro["totales"]), (4, totales("2.50", "0.00", "2.50", "2.50", "2.50")))
        self.assertEqual({(r["departamentoId"], r["proveedor"], r["partidaId"]) for r in otro["filas"]},
                         {(22, SOLO_B, self.partida_b)})
        scope = self.compras(CONSULTOR, limite=100)
        self.assertEqual((scope["departamentoId"], scope["totalFilas"], scope["totales"]), (11, 13, DEPTO_11))
        self.assertEqual({r["departamentoId"] for r in scope["filas"]}, {11})
        self.assertCountEqual(scope["opciones"]["proveedores"], [NORTE, SUR])
        self.assertEqual([p["proyectoId"] for p in scope["opciones"]["proyectos"]], [self.proyecto_11])
        self.assertEqual([p["partidaId"] for p in scope["opciones"]["partidas"]], [self.partida_11])
        for foreign in ({"departamentoId": 12}, {"partidaId": self.partida_12}, {"proyectoId": self.proyecto_12}):
            self.compras(CONSULTOR, 404, **foreign)
        for filters, expected in (({"partidaId": self.partida_11}, DEPTO_11),
                                  ({"proyectoId": self.proyecto_12}, DEPTO_12), ({"departamentoId": 12}, DEPTO_12)):
            self.assertEqual(self.compras(**filters)["totales"], expected)
        for empty in (self.compras(CONSULTOR, proveedor=TALLER), self.compras(proveedor=SOLO_B),
                      self.compras(proveedor="Sin coincidencias"), self.compras(departamentoId=self.sin_datos),
                      self.compras(periodoId=self.periodo_usd, moneda="USD"), self.compras(trimestre=4)):
            self.assertEqual((empty["totalFilas"], empty["filas"], empty["totales"]), (0, [], totales()))

    def cortes(self, actual):
        previo = self.compras(corte=self.antes_de_pagar, partidaId=self.partida_11)
        self.assertEqual(previo["totales"], DEPTO_11 | {"pago": "0.00"})
        primero = datetime.fromisoformat(self.primer_pago["creado"].replace("Z", "+00:00"))
        local = primero.astimezone(timezone(timedelta(hours=-4)))
        justo = self.compras(corte=local.isoformat(), partidaId=self.partida_11)
        self.assertEqual(justo, self.compras(corte=primero.isoformat(), partidaId=self.partida_11))
        self.assertEqual(justo["totales"], DEPTO_11 | {"pago": "1.00"})
        self.assertEqual(justo["totalFilas"], previo["totalFilas"] + 1)
        # P-5 cae el 31/03, FAC-2 y OC-4 el 01/04. P-2 y P-3 también cruzan de trimestre.
        corte = datetime.fromisoformat(actual["corte"].replace("Z", "+00:00"))
        for trimestre, numeros in ((1, ["P-5"]), (2, ["FAC-2", "OC-4", "P-2"]), (3, ["P-3"])):
            consulta = self.compras(corte=corte.isoformat(), trimestre=trimestre, limite=100)
            self.assertEqual(consulta, self.compras(corte=corte.astimezone(local.tzinfo).isoformat(),
                                                    trimestre=trimestre, limite=100))
            self.assertEqual([r["numero"] for r in consulta["filas"]][-len(numeros):], numeros)


if __name__ == "__main__":
    unittest.main()

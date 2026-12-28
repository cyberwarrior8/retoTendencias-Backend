"""BE-09-01 · ESC-043. Control manual por periodo, departamento, trimestre y corte."""
from concurrent.futures import ThreadPoolExecutor
import time
from datetime import datetime, timedelta, timezone
import unittest

from escenario_aprobacion import A, ADMIN, USERS
from escenario_compras import COMPRAS, compra
from escenario_ejecucion import documento
from test_lineas import PAPER
from escenario_reportes import AUDITOR, AUTORIDAD, AUTORIDAD_B, CONSULTOR, OPCIONES, EscenarioReportes
from test_envio import CONTEXT, balances


def cifras(plan, ejecutado, desviacion, porcentaje, variacion, pendiente, cumplimiento, dias, lineas, importe):
    return {"estado": "con_datos" if plan is not None else "sin_datos", "planificado": plan,
            "ejecutado": ejecutado, "desviacion": desviacion, "porcentajeEjecucion": porcentaje,
            "variacion": variacion, "pendientePago": pendiente, "cumplimiento": cumplimiento,
            "tiempoMedioDias": dias, "lineasPendientesInicio": lineas,
            "importePendienteInicio": importe}


VACIO = cifras(None, None, None, None, None, None, None, None, None, None)
# La única orden completa es OC-1. Las primeras recepciones tardan 2, 5 y 7 días.
TOTAL = cifras("50.06", "6.00", "-44.06", "11.99", "-88.01", "5.00", "25.00", "4.67", 4, "22.52")
D11 = cifras("30.03", "5.00", "-25.03", "16.65", "-83.35", "2.00", "50.00", "3.50", 4, "22.52")
D12 = cifras("20.03", "1.00", "-19.03", "4.99", "-95.01", "3.00", "0.00", "7.00", 0, "0.00")
TRIMESTRES = {
    1: cifras("20.02", "4.00", "-16.02", "19.98", "-80.02", "4.50", "33.33", "4.67", 3, "7.50"),
    2: cifras("30.04", "0.50", "-29.54", "1.66", "-98.34", "0.50", "0.00", None, 1, "15.02"),
    3: cifras("0.00", "1.50", "1.50", None, None, "0.00", None, None, 0, "0.00"),
    4: VACIO,
}


class Indicadores(EscenarioReportes):
    def test_indicadores(self):
        self.ejecutar("037_reportes", self.verificar)

    def test_dos_lineas(self):
        self.ejecutar("037_reportes", self.dos_lineas)

    def test_inicio_sin_pago(self):
        self.ejecutar("037_reportes", self.inicio_sin_pago)

    def inicio_sin_pago(self, db):
        self.muestra(db)
        rows = self.lineas()
        self.assertEqual((len(rows), sum(r["elegible"] for r in rows)), (7, 4))
        self.assertCountEqual([r["bloqueo"] for r in rows], [None] * 4 + ["PROCESO_ACTIVO"] * 3)
        before = self.panel()
        self.assertEqual(before["total"], TOTAL)
        saldo = balances(db)
        libre = self.oficina(rows, trimestre=2)
        self.assertTrue(libre["elegible"])
        self.iniciar(compra(libre))
        rows = self.lineas()
        self.assertEqual((len(rows), sum(r["elegible"] for r in rows)), (7, 3))
        self.assertCountEqual([r["bloqueo"] for r in rows], [None] * 3 + ["PROCESO_ACTIVO"] * 4)
        self.assertEqual(self.panel()["total"], TOTAL | {"lineasPendientesInicio": 3, "importePendienteInicio": "7.50"})
        self.assertEqual(self.panel(CONSULTOR)["total"], D11 | {"lineasPendientesInicio": 3, "importePendienteInicio": "7.50"})
        self.assertEqual(self.panel(trimestre=2)["total"], TRIMESTRES[2] | {
            "lineasPendientesInicio": 0, "importePendienteInicio": "0.00"})
        self.assertEqual(self.panel(departamentoId=12)["total"], D12)
        self.assertEqual(self.panel(corte=before["corte"]), before)
        self.assertEqual(balances(db), saldo)

    def dos_lineas(self, db):
        self.aprobar_presupuesto(self.aprobar_area(11, PAPER))
        version = self.consolidar(self.nueva())["version"]
        self.perfil(AUTORIDAD, "autoridad")
        self.publicar_version(version["versionId"])
        reserved = balances(db)
        rows = self.lineas()
        self.assertEqual(len(rows), 2)
        self.assertEqual(self.panel()["total"]["lineasPendientesInicio"], 2)
        cab = self.solicitud(self.oficina(rows))
        order = self.registrar(cab, documento(cab, "orden", "OC", "5.01", "0.5"))
        receipt = self.registrar(cab, documento(cab, "recepcion", "REC", "5.01", "0.5", order["registroId"]))
        self.registrar(cab, documento(cab, "factura", "FAC", "5.01", None, receipt["registroId"]))
        before = self.panel()
        self.assertEqual(before["total"]["lineasPendientesInicio"], 1)
        self.assertEqual(before["total"]["importePendienteInicio"], "15.02")
        self.assertEqual(before["total"]["pendientePago"], "5.01")
        self.assertEqual(self.panel(CONSULTOR, trimestre=2)["total"]["lineasPendientesInicio"], 1)
        self.iniciar(compra(self.oficina(rows, trimestre=2)))
        after = self.panel()
        self.assertEqual(after["total"]["lineasPendientesInicio"], 0)
        self.assertEqual(after["total"]["importePendienteInicio"], "0.00")
        self.assertEqual(after["total"]["pendientePago"], "5.01")
        self.assertEqual(self.panel(corte=before["corte"]), before)
        self.assertEqual(balances(db), reserved)
        self.nueva_publicacion()
        self.assertEqual(self.panel()["total"], after["total"] | {
            "planificado": "40.06", "desviacion": "-40.06"})

    def verificar(self, db):
        self.muestra(db)
        saldo = balances(db)
        self.assertEqual(db.sql("""SELECT tipo,sum(importe) FROM pacc.registro_ejecucion
            WHERE tenant_id=101 AND tipo IN ('factura','pago') GROUP BY tipo ORDER BY tipo"""),
            "factura|11.00\npago|6.00")
        opciones = self.request(AUTORIDAD, 200, OPCIONES)
        self.assertEqual(self.request(AUDITOR, 200, OPCIONES), opciones)
        self.assertCountEqual([d["departamentoId"] for d in opciones["departamentos"]], [11, 12, self.sin_datos])
        periodos = {p["periodoId"]: p for p in opciones["periodos"]}
        self.assertEqual(set(periodos), {self.periodo_a, self.periodo_usd})
        anio = self.draft["anio"]
        self.assertEqual(periodos[self.periodo_a], {
            "periodoId": self.periodo_a, "ejercicioId": self.draft["ejercicioId"], "anio": anio,
            "moneda": "DOP", "desde": f"{anio}-01-01", "hasta": f"{anio}-12-31"})
        self.assertEqual(periodos[self.periodo_usd]["moneda"], "USD")
        actual = self.panel(moneda="DOP")
        self.assertEqual(actual["periodo"], periodos[self.periodo_a])
        self.assertEqual(actual["versionId"], self.publicacion["versionId"])
        self.assertIsNone(actual["departamentoId"])
        self.assertIsNone(actual["trimestre"])
        self.assertEqual(actual["total"], TOTAL)
        self.assertEqual(actual["trimestres"], [{"trimestre": n, "total": t} for n, t in TRIMESTRES.items()])
        departamentos = {11: D11, 12: D12, self.sin_datos: VACIO}
        self.assertCountEqual(actual["departamentos"],
                              [d | {"total": departamentos[d["departamentoId"]]} for d in opciones["departamentos"]])
        self.desgloses(departamentos)
        self.aislamiento(periodos)
        self.cortes(actual)
        self.assertEqual(balances(db), saldo)

        # El plan publicado cambia. Los procesos del corte anterior conservan sus pagos originales.
        nueva = self.nueva_publicacion()
        vigente = self.panel()
        self.assertNotEqual(nueva["versionId"], actual["versionId"])
        self.assertEqual(vigente["versionId"], nueva["versionId"])
        self.assertEqual(vigente["total"], cifras("70.09", "6.00", "-64.09", "8.56", "-91.44", "5.00", "25.00", "4.67", 4, "37.54"))
        self.assertEqual(self.panel(corte=actual["corte"]), actual)

        self.corte_en_espera(db, actual)

    def corte_en_espera(self, db, anterior):
        # Retener el COMMIT hasta que la consulta del panel esté esperando al escritor de 035.
        barrera = CONTEXT + f"""
            BEGIN;
            SELECT pacc.registrar_ejecucion(101,'{self.subjects[COMPRAS]}',solicitud_id,expediente_id,
                'pago','P-6',registro_id,'DOP',1.00,NULL,'{self.draft["anio"]}-09-10',gen_random_uuid())
            FROM pacc.registro_ejecucion WHERE tenant_id=101 AND tipo='factura' AND numero='FAC-4';
            SELECT pg_advisory_xact_lock(3709,1);
            DO $$
            DECLARE hasta timestamptz := clock_timestamp()+interval '7 seconds';
            BEGIN
                LOOP
                    PERFORM pg_stat_clear_snapshot();
                    EXIT WHEN EXISTS (SELECT FROM pg_stat_activity WHERE datname=current_database()
                        AND usename='pacc_app' AND wait_event_type='Lock' AND query LIKE '%pacc.exigir_reportes(%');
                    IF clock_timestamp()>hasta THEN RAISE EXCEPTION 'La consulta no esperó al pago'; END IF;
                    PERFORM pg_sleep(0.02);
                END LOOP;
            END $$;
            COMMIT;"""
        with ThreadPoolExecutor(1) as pool:
            en_curso = pool.submit(db.sql, barrera, "postgres")
            limite = time.monotonic() + 5
            while db.sql("""SELECT EXISTS (SELECT FROM pg_locks WHERE locktype='advisory'
                    AND classid=3709 AND objid=1 AND granted)""") != "t":
                if en_curso.done():
                    en_curso.result()
                self.assertLess(time.monotonic(), limite)
                time.sleep(0.025)
            consulta = self.panel()
            en_curso.result()
        self.assertEqual(consulta["total"]["ejecutado"], "7.00")
        self.assertEqual(self.panel(corte=consulta["corte"]), consulta)
        self.assertEqual(self.panel(corte=anterior["corte"]), anterior)

    def desgloses(self, departamentos):
        for dept, total in departamentos.items():
            with self.subTest(departamento=dept):
                result = self.panel(departamentoId=dept)
                self.assertEqual(result["departamentoId"], dept)
                [row] = result["departamentos"]
                self.assertEqual((row["departamentoId"], row["total"], result["total"]), (dept, total, total))
                self.assertEqual(len(result["trimestres"]), 4)
        for quarter, total in TRIMESTRES.items():
            with self.subTest(trimestre=quarter):
                result = self.panel(trimestre=quarter)
                self.assertEqual((result["trimestre"], result["total"]), (quarter, total))
                self.assertEqual(result["trimestres"], [{"trimestre": quarter, "total": total}])
                self.assertCountEqual([d["departamentoId"] for d in result["departamentos"]], departamentos)
        # La factura de abril solo tiene saldo de 0.50 tras el pago de julio.
        combined = self.panel(AUDITOR, departamentoId=11, trimestre=2, moneda="DOP")
        expected = cifras("15.02", "0.50", "-14.52", "3.33", "-96.67", "0.50", None, None, 1, "15.02")
        self.assertEqual(combined["total"], expected)
        self.assertEqual(combined["trimestres"], [{"trimestre": 2, "total": expected}])
        [item] = combined["departamentos"]
        self.assertEqual((item["departamentoId"], item["total"]), (11, expected))
        self.assertEqual(self.panel(departamentoId=12, trimestre=3)["total"], VACIO)

    def aislamiento(self, periodos):
        for actor in (A, COMPRAS):
            self.request(actor, 403, OPCIONES)
            self.panel(actor, 403)
        [visible] = self.request(CONSULTOR, 200, OPCIONES)["departamentos"]
        self.assertEqual(visible["departamentoId"], 11)
        scoped = self.panel(CONSULTOR)
        self.assertEqual(scoped["departamentoId"], 11)
        self.assertEqual(scoped["total"], D11)
        self.assertEqual(scoped["departamentos"], [visible | {"total": D11}])
        self.assertEqual(scoped["trimestres"][0]["total"],
                         cifras("15.01", "3.00", "-12.01", "19.99", "-80.01", "1.50", "50.00", "3.50", 3, "7.50"))
        self.panel(CONSULTOR, 404, departamentoId=12)
        self.panel(AUTORIDAD_B, 404, periodoId=self.periodo_a)
        self.panel(status=404, periodoId=self.periodo_b)
        self.panel(status=404, departamentoId=22)
        other = self.panel(AUTORIDAD_B, periodoId=self.periodo_b)
        self.assertEqual(other["total"], cifras("2.50", "2.50", "0.00", "100.00", "0.00", "0.00", "100.00", "0.00", 0, "0.00"))
        self.assertEqual([d["departamentoId"] for d in other["departamentos"]], [22])
        empty = self.panel(periodoId=self.periodo_usd, moneda="USD")
        self.assertEqual(empty["periodo"], periodos[self.periodo_usd])
        self.assertIsNone(empty["versionId"])
        self.assertEqual(empty["total"], VACIO)
        self.assertEqual([t["total"] for t in empty["trimestres"]], [VACIO] * 4)
        self.assertEqual([d["total"] for d in empty["departamentos"]], [VACIO] * 3)
        self.panel(status=422, periodoId=self.periodo_usd, moneda="DOP")
        for invalid in ({"moneda": "USD"}, {"trimestre": 0}, {"trimestre": 5}, {"corte": "2026-01-01T12:00:00"}):
            self.panel(status=422, **invalid)

        # La misma sesión de auditor deja de tener acceso al retirar solo reportes.consultar.
        user = f"{USERS}/{self.users[AUDITOR]}"
        revision = self.request(ADMIN, 200, user)["revision"]
        self.request(ADMIN, 200, user + "/permisos", "PUT", {
            "rol": "auditor", "permisos": ["auditoria.consultar"], "revisionEsperada": revision})
        self.request(AUDITOR, 403, OPCIONES)
        self.panel(AUDITOR, 403)

    def cortes(self, actual):
        # El instante de consolidación es anterior a la publicación.
        before = self.panel(corte=self.publicacion["corte"])
        self.assertIsNone(before["versionId"])
        self.assertEqual(before["total"], VACIO)
        published = self.panel(corte=self.publicacion["instante"])
        self.assertEqual(published["versionId"], self.publicacion["versionId"])
        self.assertEqual(published["total"], cifras("50.06", "0.00", "-50.06", "0.00", "-100.00", "0.00", None, None, 7, "50.06"))
        self.assertEqual(self.panel(corte=self.antes_de_pagar)["total"],
                         cifras("50.06", "0.00", "-50.06", "0.00", "-100.00", "11.00", "25.00", "4.67", 4, "22.52"))
        first = datetime.fromisoformat(self.primer_pago["creado"].replace("Z", "+00:00"))
        local = first.astimezone(timezone(timedelta(hours=-4)))
        paid = self.panel(corte=local.isoformat())
        self.assertEqual((paid["total"]["ejecutado"], paid["total"]["pendientePago"]), ("1.00", "10.00"))
        self.assertEqual(datetime.fromisoformat(paid["corte"].replace("Z", "+00:00")), first)
        self.assertEqual(self.panel(corte=actual["corte"]), actual)


if __name__ == "__main__":
    unittest.main()

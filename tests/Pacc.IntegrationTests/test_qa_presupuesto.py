"""QA-04-01. Reconciliación de las aprobaciones y los cinco techos efectivos en DOP."""
from decimal import Decimal
import unittest

from escenario_aprobacion import A, DIRECTOR, PRESUPUESTO
from test_aprobacion_presupuesto import EscenarioPresupuesto, LINE, decision
from test_area import approve
from test_cabeceras import ROUTE, operation
from test_envio import balances, send
from test_lineas import EXTRA, PAPER, save

LEVELS = ("INSTITUCIONAL", "DEPARTAMENTAL", "PROYECTO", "PARTICIPACION", "PROYECTO")
BASE = (500, 200, 100, 100, 100)


class PresupuestoQA(EscenarioPresupuesto):
    def test_esc_017_a_022(self):
        self.ejecutar("025_presupuesto_aprobacion", self.run_cases)

    def run_cases(self, db):
        self.budget = f"/api/v1/presupuesto/{self.draft['ejercicioId']}"
        self.decimal_limits(db)
        self.limits(db)
        for index in range(len(LEVELS)):
            with self.subTest(nivel=LEVELS[index], fuente=index == 4):
                self.contest(db, index)
        self.assertEqual(self.counts(db), (7, 35, 7, 7))
        self.missing_or_zero(db)

    def draft_route(self, **patch):
        draft = self.request(A, 201, ROUTE, "POST", operation(self.draft, **patch))
        return ROUTE + "/" + draft["requerimientoId"]

    def decimal_limits(self, db):
        route = self.draft_route()
        path = route + "/lineas"
        before = balances(db)
        product = PAPER | {"precioUnitario": "100000000.00", "cantidadT1": "100000000.0000", "cantidadT2": "0"}
        annual = PAPER | {"precioUnitario": "1000000000000000.00", "cantidadT1": "6", "cantidadT2": "5"}
        for lines, field in [
            ([product], "lineas[0].importeT1"),
            ([annual], "lineas[0].importeAnual"),
            ([annual | {"cantidadT2": "0"}, annual | {"cantidadT1": "0"}], "lineas[1].montoAnual"),
        ]:
            error = self.request(A, 422, path, "PUT", save(1, *lines))
            self.assertEqual(error["code"], "MONTO_FUERA_DE_RANGO")
            self.assertIn(field, error["errors"])
        self.assertEqual(self.request(A, 200, path)["lineas"], [])
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.linea_requerimiento"), "0")
        zero = PAPER | {"cantidadT1": "0", "cantidadT2": "0"}
        self.assertEqual(self.request(A, 200, path, "PUT", save(1, zero))["montoAnual"], "0.00")
        self.assertEqual(self.request(A, 422, route + "/acciones", "POST", send(2))["code"], "DETALLE_INCOMPLETO")
        self.assertEqual(balances(db), before)

    def availability(self, project=None):
        path = (self.budget + "/disponibilidad?departamentoId=11"
                f"&proyectoId={project or self.draft['proyectoId']}&fuenteId={self.draft['fuenteId']}")
        return self.request(PRESUPUESTO, 200, path)

    def missing_or_zero(self, db):
        project = self.request(PRESUPUESTO, 201, self.budget + "/clasificadores/proyecto", "POST",
                               {"codigo": "QA", "nombre": "Proyecto de ensayo"})["id"]
        self.configure_balances(BASE)
        general = {"nivel": "PROYECTO", "moneda": "DOP", "proyectoId": project, "monto": "10.00"}
        self.request(PRESUPUESTO, 201, self.budget + "/techos", "POST", general)
        self.request(PRESUPUESTO, 201, self.budget + "/techos", "POST",
                     general | {"nivel": "PARTICIPACION", "departamentoId": 11})
        route = self.draft_route(proyectoId=project)
        ten = save(1, PAPER | {"precioUnitario": "5.00"})
        self.assertEqual(self.request(A, 200, route + "/lineas", "PUT", ten)["montoAnual"], "10.00")
        limit = {"nivel": "PROYECTO", "moneda": "DOP", "proyectoId": project,
                 "fuenteId": self.draft["fuenteId"], "monto": "0.00"}
        for status, amount, code in [("TECHO_NO_CONFIGURADO", None, "TECHO_NO_CONFIGURADO"),
                                     ("CERO", "0.00", "PRESUPUESTO_INSUFICIENTE")]:
            if status == "CERO":
                self.request(PRESUPUESTO, 201, self.budget + "/techos", "POST", limit)
            before = balances(db)
            if status == "TECHO_NO_CONFIGURADO":
                for invalid in [{"moneda": "USD"}, {"proyectoId": 999999}, {"fuenteId": 999999}]:
                    self.request(PRESUPUESTO, 422, self.budget + "/techos", "POST", limit | invalid)
            row = self.availability(project)[-1]
            self.assertEqual((row["condicion"], row["disponible"]), (status, amount))
            error = self.request(A, 409, route + "/acciones", "POST", send(2))
            self.assertEqual(error["code"], code)
            self.assertIn("PROYECTO", error["errors"]["montoAnual"][0])
            self.assertEqual(self.request(A, 200, route)["revision"], 2)
            self.assertEqual(balances(db), before)

    def check_available(self, amounts):
        rows = self.availability()
        self.assertEqual(tuple(r["nivel"] for r in rows), LEVELS)
        self.assertEqual([r["fuenteId"] for r in rows], [None, None, None, None, self.draft["fuenteId"]])
        self.assertEqual([(r["moneda"], r["disponible"], r["condicion"]) for r in rows],
                         [("DOP", f"{n:.2f}", "DISPONIBLE" if n else "AGOTADO") for n in amounts])

    def configure_balances(self, amounts):
        # Cada caso fija la disponibilidad de partida, conservando todas las reservas anteriores.
        rows = list(zip(self.availability(), amounts, strict=True))
        # Aumentar primero los padres y reducir primero los hijos.
        changes = [(row, target) for row, target in rows if target > Decimal(row["disponible"])]
        changes += [(row, target) for row, target in reversed(rows) if target < Decimal(row["disponible"])]
        for row, target in changes:
            delta = Decimal(target) - Decimal(row["disponible"])
            if delta:
                self.request(PRESUPUESTO, 200, self.budget + "/techos/" + str(row["techoId"]), "PUT",
                             {"revisionEsperada": row["revision"], "moneda": "DOP",
                              "monto": f"{Decimal(row['monto']) + delta:.2f}"})
        self.check_available(amounts)

    def area(self, line):
        path = self.enviar(line) + "/acciones"
        self.assertEqual(self.request(DIRECTOR, 200, path, "POST", approve())["estado"], "aprobado_area")
        return path

    def history(self, path):
        return self.request(PRESUPUESTO, 200, path.removesuffix("/acciones") + "/cronologia")

    @staticmethod
    def counts(db):
        values = db.sql("""SELECT (SELECT count(*) FROM pacc.operacion_presupuestaria),
            (SELECT count(*) FROM pacc.movimiento_presupuestario),
            (SELECT count(*) FROM pacc.transicion_requerimiento WHERE accion='AprobarPresupuesto'),
            (SELECT count(*) FROM pacc.evento_auditoria WHERE accion='AprobarPresupuesto')""")
        return tuple(map(int, values.split("|")))

    @staticmethod
    def reduce_level(amounts, index, value):
        amounts[index] = value
        amounts[1] = min(amounts[0], amounts[1])
        amounts[2] = min(amounts[0], amounts[2])
        amounts[3] = min(amounts[1], amounts[2], amounts[3])
        amounts[4] = min(amounts[2], amounts[4])

    def limits(self, db):
        self.configure_balances(BASE)
        path = self.area(EXTRA)
        history = self.history(path)
        for index, level in enumerate(LEVELS):
            effective = list(BASE)
            self.reduce_level(effective, index, 60)
            self.configure_balances(effective)
            before = balances(db)
            error = self.request(PRESUPUESTO, 409, path, "POST", decision())
            self.assertEqual(error["code"], "PRESUPUESTO_INSUFICIENTE")
            self.assertIn(level, error["errors"]["montoAnual"][0])
            self.assertEqual(balances(db), before)
            self.assertEqual(self.history(path), history)
            self.assertEqual(self.counts(db), (0, 0, 0, 0))
        for amount in (75, 100):
            self.configure_balances(BASE)
            if amount == 100:
                path = self.area(PAPER | {"precioUnitario": "50.00"})
            data = decision()
            receipt = self.request(PRESUPUESTO, 200, path, "POST", data)
            self.reconcile(db, path, data, receipt, amount, BASE)
        self.assertEqual(self.counts(db), (2, 10, 2, 2))

    def contest(self, db, index):
        initial = [500, 200, 150, 140, 140]
        self.reduce_level(initial, index, 100)
        self.configure_balances(initial)
        actions = [(self.area(LINE), decision()), (self.area(LINE), decision())]
        previous = {path: self.history(path) for path, _ in actions}
        counts = self.counts(db)
        winner, loser = self.compete(db, actions)
        self.assertEqual([winner[0], loser[0]], [200, 409], (winner, loser))
        _, error, path, data = loser
        self.assertEqual(error["code"], "PRESUPUESTO_INSUFICIENTE")
        self.assertIn(LEVELS[index], error["errors"]["montoAnual"][0])
        self.assertEqual(self.history(path), previous[path])
        self.assertEqual(previous[path][-1]["estado"], "aprobado_area")
        self.request(PRESUPUESTO, 404, path + "/" + data["referenciaOperacion"])
        _, receipt, path, data = winner
        self.reconcile(db, path, data, receipt, 60, initial)
        self.assertEqual(self.counts(db), tuple(n + diff for n, diff in zip(counts, (1, 5, 1, 1))))
        amounts = [f"{n - 60:.2f}" for n in initial]
        print(f"{LEVELS[index]} fuente={index == 4} 200/409 DOP {amounts}")

    def reconcile(self, db, path, data, receipt, amount, initial):
        reference = data["referenciaOperacion"]
        self.assertEqual((receipt["estado"], receipt["revisionActual"], receipt["montoAnual"]),
                         ("aprobado_presupuesto", 5, f"{amount:.2f}"))
        self.assertEqual(path, ROUTE + "/" + receipt["requerimientoId"] + "/acciones")
        self.assertEqual(receipt["referenciaOperacion"], reference)
        self.check_available([n - amount for n in initial])
        self.assertEqual(db.sql(f"""SELECT count(DISTINCT m.techo_id),count(*)
            FROM pacc.operacion_presupuestaria o
            JOIN pacc.movimiento_presupuestario m USING (tenant_id,ejercicio_id,operacion_id)
            JOIN pacc.techo c USING (tenant_id,ejercicio_id,techo_id)
            JOIN pacc.transicion_requerimiento t ON t.tenant_id=o.tenant_id AND t.ejercicio_id=o.ejercicio_id
                AND t.requerimiento_id=o.requerimiento_id AND t.sujeto=o.sujeto AND t.referencia::text=o.referencia_operacion
            JOIN pacc.evento_auditoria e ON e.tenant_id=t.tenant_id AND e.clave=t.requerimiento_id
                AND e.revision=t.revision AND e.accion=t.accion AND e.sujeto=t.sujeto
            WHERE o.tenant_id=101 AND o.requerimiento_id='{receipt['requerimientoId']}'
                AND o.referencia_operacion='{reference}' AND o.sujeto='{self.subjects[PRESUPUESTO]}'
                AND o.moneda='DOP' AND o.revision_requerimiento=4 AND o.monto={amount}
                AND t.accion='AprobarPresupuesto' AND t.revision=5 AND t.monto=o.monto
                AND m.tipo='RESERVA' AND m.importe=-o.monto AND m.saldo_resultante=c.disponible
                AND m.revision_techo=c.revision AND c.reservado+c.disponible=c.monto
                AND e.entidad='requerimiento' AND e.anterior->>'estado'='aprobado_area'
                AND e.posterior->>'estado'='aprobado_presupuesto'"""), "5|5")
        after = balances(db)
        history = self.history(path)
        self.assertEqual([entry["estado"] for entry in history[-2:]], ["aprobado_area", "aprobado_presupuesto"])
        self.assertEqual(self.request(PRESUPUESTO, 200, path + "/" + reference), receipt)
        self.assertEqual(self.request(PRESUPUESTO, 200, path, "POST", data), receipt)
        for action in ("Cancelar", "Liberar", "Ajustar"):
            self.request(PRESUPUESTO, 422, path, "POST", decision(5, accion=action))
        for action in ("Observar", "Rechazar", "Corregir"):
            actor = A if action == "Corregir" else PRESUPUESTO
            self.request(actor, 409, path, "POST", decision(5, accion=action, motivo="Fuera de etapa"))
        self.assertEqual(self.history(path), history)
        self.assertEqual(balances(db), after)


if __name__ == "__main__":
    unittest.main(verbosity=2)

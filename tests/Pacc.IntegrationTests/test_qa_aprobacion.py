"""QA-01-01 · ESC-003. Una aprobación debe corresponder al área del expediente."""
import unittest

from escenario_aprobacion import A, ADMIN, AJENO, B, DIRECTOR, OTRO, PRESUPUESTO, USERS, EscenarioAprobacion
from test_cabeceras import ROUTE, operation
from test_envio import QUEUE, balances

ORGANIZATION = "/api/v1/organizacion"
APPROVED = ROUTE + "/aprobados-area"
APPROVE = "aprobaciones.aprobar_area"


class MatrizAprobacion(EscenarioAprobacion):
    def test_esc_003(self):
        self.ejecutar("024_resoluciones", self.comprobar)

    def comprobar(self, db):
        # El director de 12 también tiene un área propia y el permiso de decisión.
        unit = self.request(ADMIN, 201, ORGANIZATION, "POST", {
            "tipo": "unidad", "codigo": "U12", "nombre": "Unidad de A2", "padreId": 12, "responsableId": None})
        area = self.request(ADMIN, 201, ORGANIZATION, "POST", {
            "tipo": "area", "codigo": "AR12", "nombre": "Área de A2", "padreId": unit["nodoId"],
            "responsableId": self.users[AJENO]})
        self.assertEqual(area["responsableId"], self.users[AJENO])
        for actor, department in ((DIRECTOR, 11), (OTRO, 11), (AJENO, 12)):
            session = self.request(actor, 200, "/api/v1/sesion")
            self.assertEqual((session["tenantId"], session["departamentoId"], session["rol"]),
                             (101, department, "director"))
            self.assertIn(APPROVE, session["permisos"])

        before = balances(db)
        route = self.enviar()
        detail, log, actions = (route + suffix for suffix in ("/detalle-revision", "/cronologia", "/acciones"))
        [pending] = self.request(DIRECTOR, 200, QUEUE)
        original = self.request(DIRECTOR, 200, detail)
        history = self.request(DIRECTOR, 200, log)
        self.assertEqual((original["revision"], original["estado"], original["moneda"], original["montoAnual"]),
                         (3, "en_revision", "DOP", "20.03"))
        [line] = original["lineas"]
        self.assertEqual((line["codigoInsumo"], line["importeT1"], line["importeT2"]), ("PAPEL", "5.01", "15.02"))
        self.assertEqual([r["revision"] for r in history], [1, 2, 3])

        def unchanged():
            self.assertEqual(self.request(A, 200, detail), original)
            self.assertEqual(self.request(A, 200, log), history)
            self.assertEqual(self.request(A, 200, QUEUE), [pending])
            self.assertEqual(self.request(PRESUPUESTO, 200, APPROVED), [])
            self.assertEqual(db.sql("""SELECT (SELECT count(*) FROM pacc.transicion_requerimiento),
                (SELECT count(*) FROM pacc.evento_auditoria WHERE accion='AprobarArea')"""), "1|0")
            self.assertEqual(balances(db), before)

        decision = operation({"accion": "AprobarArea", "revisionEsperada": 3, "motivo": "Revisado por el área"})
        confirm = actions + "/" + decision["referenciaOperacion"]
        for actor, status in ((AJENO, 404), (OTRO, 403), (B, 403)):
            with self.subTest(actor=actor):
                self.assertEqual(self.request(actor, 200, QUEUE), [])
                self.request(actor, 404, detail)
                self.request(actor, 404, log)
                self.request(actor, status, actions, "POST", decision)
                self.request(actor, 404, confirm)
                unchanged()

        # ESC-002. Se conserva el mismo JWT. Retirar solo la decisión permite seguir leyendo.
        user = f"{USERS}/{self.users[DIRECTOR]}"
        grants = self.grants["director"]

        def assign(permissions):
            revision = self.request(ADMIN, 200, user)["revision"]
            self.request(ADMIN, 200, user + "/permisos", "PUT", {
                "rol": "director", "permisos": permissions, "revisionEsperada": revision})

        assign([grant for grant in grants if grant != APPROVE])
        self.assertNotIn(APPROVE, self.request(DIRECTOR, 200, "/api/v1/sesion")["permisos"])
        self.assertEqual(self.request(DIRECTOR, 200, detail), original)
        self.request(DIRECTOR, 403, actions, "POST", decision)
        self.request(DIRECTOR, 404, confirm)
        unchanged()

        assign(grants)
        receipt = self.request(DIRECTOR, 200, actions, "POST", decision)
        self.assertEqual((receipt["revisionActual"], receipt["estado"], receipt["montoAnual"]),
                         (4, "aprobado_area", "20.03"))
        self.assertEqual(self.request(DIRECTOR, 200, confirm), receipt)
        self.assertEqual(self.request(DIRECTOR, 200, QUEUE), [])
        approved = original | {"revision": 4, "estado": "aprobado_area"}
        self.assertEqual(self.request(PRESUPUESTO, 200, detail), approved)
        self.assertEqual(self.request(PRESUPUESTO, 200, log)[-1]["motivo"], decision["motivo"])
        for path in (detail, log, confirm):
            self.request(AJENO, 404, path)
        self.assertEqual(self.request(AJENO, 200, APPROVED), [])
        self.assertEqual(self.request(A, 200, detail), approved)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.transicion_requerimiento"), "2")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='AprobarArea'"), "1")
        self.assertEqual(db.sql(f"""SELECT count(*) FROM pacc.transicion_requerimiento t
            JOIN pacc.evento_auditoria a ON a.tenant_id=t.tenant_id AND a.clave=t.requerimiento_id
                AND a.revision=t.revision AND a.accion=t.accion AND a.sujeto=t.sujeto
            WHERE t.tenant_id=101 AND t.revision=4 AND t.accion='AprobarArea'
                AND t.sujeto='{self.subjects[DIRECTOR]}' AND t.referencia='{decision["referenciaOperacion"]}'
                AND a.posterior->>'departamentoId'='11' AND a.posterior->>'areaId'='15'"""), "1")
        self.assertEqual(balances(db), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)

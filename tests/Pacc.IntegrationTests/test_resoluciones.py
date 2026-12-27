"""BE-04-02. Decisiones HTTP con tres roles reales, revisiones inmutables y saldo sin cambios."""
from concurrent.futures import ThreadPoolExecutor
import json
import unittest
from urllib.error import HTTPError
from urllib.request import Request

from escenario_aprobacion import A, B, ADMIN, DIRECTOR, OTRO, PRESUPUESTO, USERS, EscenarioAprobacion
from test_cabeceras import ROUTE, operation, dev
from test_envio import CONTEXT, balances, send
from test_lineas import PAPER, save

QUEUE = ROUTE + "/correcciones"


def decide(action, version, reason=None):
    data = operation({"accion": action, "revisionEsperada": version, "motivo": reason})
    if action == "Observar":
        data["ubicacion"] = {"seccion": "cabecera"}
    return data


class Resoluciones(EscenarioAprobacion):
    def test_resoluciones(self):
        self.ejecutar("024_resoluciones", self.check_flow)

    def check_flow(self, db):
        before = balances(db)
        route = self.enviar()
        path, log = route + "/acciones", route + "/cronologia"
        detail = route + "/detalle-revision"
        self.assertEqual(self.request(A, 200, QUEUE), [])
        self.request(DIRECTOR, 403, QUEUE)
        self.request(ADMIN, 403, log)
        for actor in (B, OTRO, PRESUPUESTO):
            self.request(actor, 404, log)
            self.request(actor, 404, detail)
        self.assertEqual(self.request(DIRECTOR, 200, detail)["montoAnual"], "20.03")
        data = decide("Observar", 3, "  Aclarar cantidad  ")
        data["ubicacion"] = {"seccion": "cantidad", "linea": 1, "trimestre": 3}
        for invalid in (None, {}, {"seccion": "otro"}, {"seccion": "linea"}, {"seccion": "linea", "linea": 0},
                        {"seccion": "linea", "linea": 2}, {"seccion": "cantidad", "linea": 1, "trimestre": 5},
                        {"seccion": "cantidad", "linea": 1}, {"seccion": "cabecera", "linea": 1}):
            result = self.request(DIRECTOR, 422, path, "POST", data | {"ubicacion": invalid})
            self.assertEqual(result["code"], "UBICACION_INVALIDA")
        self.request(DIRECTOR, 422, path, "POST", {k: v for k, v in data.items() if k != "ubicacion"})
        self.request(DIRECTOR, 422, path, "POST", data | {"motivo": "📦" * 1001})
        self.request(DIRECTOR, 422, path, "POST", data | {"accion": "Rechazar"})
        self.request(DIRECTOR, 422, path, "POST", data | {"accion": "AprobarArea"})
        self.request(A, 403, path, "POST", data)
        self.request(OTRO, 403, path, "POST", data)
        self.request(PRESUPUESTO, 409, path, "POST", data)
        self.request(B, 404, path, "POST", decide("Corregir", 3, "Respuesta"))
        for action in ("Observar", "Rechazar"):
            self.assertEqual(self.request(DIRECTOR, 422, path, "POST", decide(action, 3, " \t "))["code"],
                             "MOTIVO_REQUERIDO")
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (accion<>'Observar') NOT VALID")
        self.assertEqual(self.request(DIRECTOR, 503, path, "POST", data)["code"], "AUDITORIA_NO_DISPONIBLE")
        self.assertEqual(len(self.request(A, 200, log)), 3)
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")
        observed = self.request(DIRECTOR, 200, path, "POST", data)
        self.assertEqual(observed["estado"], "observado")
        self.assertEqual(self.request(DIRECTOR, 200, path, "POST", data), observed)
        other = data | {"ubicacion": {"seccion": "linea", "linea": 1}}
        self.assertEqual(self.request(DIRECTOR, 409, path, "POST", other)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.request(DIRECTOR, 409, path, "POST", data | {"motivo": "Otro"})["code"],
                         "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.request(DIRECTOR, 409, path, "POST", decide("Rechazar", 3, "No"))["code"],
                         "REVISION_OBSOLETA")
        self.assertEqual(self.request(A, 409, path, "POST", send(4))["code"], "TRANSICION_NO_DISPONIBLE")
        self.assertEqual(self.request(A, 422, path, "POST", decide("Corregir", 4))["code"], "MOTIVO_REQUERIDO")
        self.assertEqual(self.request(A, 200, QUEUE)[0]["revisionActual"], 4)
        self.assertEqual(self.request(B, 200, QUEUE), [])
        self.assertEqual(self.request(A, 200, route)["estado"], "observado")
        # Guardar lo mismo con claves nuevas no constituye una corrección.
        self.request(A, 200, route + "/lineas", "PUT", save(4, PAPER))
        self.assertEqual(self.request(A, 422, path, "POST", decide("Corregir", 5))["code"], "MOTIVO_REQUERIDO")
        edit = operation(self.draft, revisionEsperada=5)
        self.assertEqual(self.request(A, 200, route + "/cabecera", "PUT", edit)["estado"], "observado")
        self.request(A, 422, path, "POST", decide("Corregir", 6))
        different = PAPER | {"cantidadT2": "1.0"}
        self.request(A, 200, route + "/lineas", "PUT", save(6, different))
        self.assertEqual(self.request(A, 200, QUEUE)[0]["revisionActual"], 7)
        fixed = self.request(A, 200, path, "POST", decide("Corregir", 7))
        self.assertEqual((fixed["estado"], fixed["montoAnual"]), ("corregido", "15.02"))
        self.assertEqual(self.request(A, 200, route + "/lineas")["revision"], 8)
        self.assertEqual(self.request(A, 200, path, "POST", send(8))["estado"], "en_revision")
        self.assertEqual(self.request(A, 200, QUEUE), [])
        self.request(A, 409, route + "/lineas", "PUT", save(9, PAPER))
        self.request(DIRECTOR, 200, path, "POST", decide("AprobarArea", 9, "Conforme"))
        self.assertEqual(self.request(PRESUPUESTO, 200, detail)["revision"], 10)
        self.request(DIRECTOR, 409, path, "POST", decide("Rechazar", 10, "Fuera de etapa"))
        budget = decide("Observar", 10, "Justificar precio")
        self.request(PRESUPUESTO, 422, path, "POST", budget | {"ubicacion": None})
        self.request(PRESUPUESTO, 422, path, "POST", budget | {"motivo": "  "})
        self.request(PRESUPUESTO, 422, path, "POST", budget | {"motivo": "x" * 1001})
        self.request(PRESUPUESTO, 200, path, "POST", budget | {"ubicacion": {"seccion": "linea", "linea": 1}})
        self.request(A, 200, path, "POST", decide("Corregir", 11, "Cotización vigente"))
        self.assertEqual(self.request(A, 200, path, "POST", send(12))["estado"], "en_revision")
        self.request(PRESUPUESTO, 409, path, "POST", decide("Rechazar", 13, "Sin área"))
        self.request(DIRECTOR, 200, path, "POST", decide("AprobarArea", 13))
        rejected = self.request(PRESUPUESTO, 200, path, "POST", decide("Rechazar", 14, "No procede"))
        self.assertEqual(rejected["estado"], "rechazado")
        self.request(A, 409, path, "POST", decide("Corregir", 15, "Fuera de etapa"))
        self.request(A, 409, path, "POST", send(15))
        self.request(A, 409, route + "/lineas", "PUT", save(15, PAPER))
        self.assertEqual(self.request(A, 200, QUEUE)[0]["estado"], "rechazado")
        history = self.request(A, 200, log)
        self.assertEqual([e["revision"] for e in history], list(range(1, 16)))
        self.assertEqual([(e["revision"], e["ubicacion"]) for e in history if e["ubicacion"]],
                         [(4, "Línea 1, cantidad del T3"), (11, "Línea 1")])
        self.assertEqual([e["motivo"] for e in history if e["motivo"]],
                         ["Aclarar cantidad", "Conforme", "Justificar precio", "Cotización vigente", "No procede"])
        self.assertEqual(len({history[i]["autor"] for i in (3, 7, 10)}), 3)
        self.assertEqual(history[-1]["estadoAnterior"], "aprobado_area")
        self.assertEqual(history[-1]["estado"], "rechazado")
        self.assertEqual(history, self.request(PRESUPUESTO, 200, log))
        self.request(B, 404, log)
        self.assertEqual(self.request(DIRECTOR, 200, path + "/" + data["referenciaOperacion"]), observed)
        self.revocation(DIRECTOR, path, observed, "director", "consultor")
        self.revocation(PRESUPUESTO, path, rejected, "presupuesto", "presupuesto")
        self.revert()
        self.transfer()
        self.race()
        closed = self.enviar()
        self.request(DIRECTOR, 200, closed + "/acciones", "POST", decide("Observar", 3, "Verificar"))
        self.assertEqual(balances(db), before)
        self.reservation(db)
        before = balances(db)
        self.request(ADMIN, 200, "/api/v1/periodos/" + str(self.draft["periodoId"]) + "/estado", "PUT",
                     {"accion": "suspender", "motivo": "Revisión institucional", "revisionEsperada": 1})
        self.assertEqual(self.request(A, 409, closed + "/acciones", "POST",
                                      decide("Corregir", 4, "Conforme"))["code"], "PERIODO_NO_DISPONIBLE")
        self.assertEqual(self.request(A, 200, closed)["revision"], 4)
        self.assertEqual(balances(db), before)
        # Una cuenta duplicada en otro emisor no debe heredar comentarios ni recibos.
        db.sql(CONTEXT + f"""
            INSERT INTO pacc.usuario(tenant_id,nombre,correo,departamento_id,emisor,cuenta,sujeto,estado,resultado,actor)
            VALUES (101,'Externo','externo@example.invalid',11,'otro','externo',
                '{self.subjects[PRESUPUESTO]}','activo','ALTA_DEMO','demo')""")
        self.request(PRESUPUESTO, 404, log)
        self.request(PRESUPUESTO, 404, detail)
        self.request(PRESUPUESTO, 404, path + "/" + rejected["referenciaOperacion"])
        self.request(PRESUPUESTO, 403, path, "POST", decide("Rechazar", 15, "Sin acceso"))

    def revocation(self, actor, path, receipt, role, downgraded):
        confirm = path + "/" + receipt["referenciaOperacion"]
        resource = f"{USERS}/{self.users[actor]}/permisos"
        self.assertEqual(self.request(actor, 200, confirm), receipt)
        changed = self.request(ADMIN, 200, resource, "PUT", {
            "revisionEsperada": 2, "rol": downgraded, "permisos": ["requerimientos.consultar"]})
        self.request(actor, 404, confirm)
        self.request(ADMIN, 200, resource, "PUT", {"revisionEsperada": changed["revision"],
                                                  "rol": role, "permisos": self.grants[role]})
        self.assertEqual(self.request(actor, 200, confirm), receipt)

    def revert(self):
        route = self.enviar()
        path = route + "/acciones"
        self.request(DIRECTOR, 200, path, "POST", decide("Observar", 3, "Revisar importe"))
        self.request(A, 200, route + "/lineas", "PUT", save(4, PAPER | {"precioUnitario": "9.00"}))
        self.request(A, 200, path, "POST", decide("Corregir", 5))
        restored = self.request(A, 200, route + "/lineas", "PUT", save(6, PAPER))
        self.assertEqual(restored["estado"], "observado")
        self.assertEqual(self.request(A, 409, path, "POST", send(7))["code"], "TRANSICION_NO_DISPONIBLE")
        self.assertEqual(self.request(A, 422, path, "POST", decide("Corregir", 7))["code"], "MOTIVO_REQUERIDO")
        self.request(A, 200, path, "POST", decide("Corregir", 7, "Precio confirmado"))
        edit = operation(self.draft, revisionEsperada=8)
        self.assertEqual(self.request(A, 200, route + "/cabecera", "PUT", edit)["estado"], "observado")
        self.request(A, 409, path, "POST", send(9))
        self.request(A, 200, path, "POST", decide("Corregir", 9, "Cabecera confirmada"))
        self.request(A, 200, path, "POST", send(10))

    def transfer(self):
        owner = self.users[OTRO]
        created = self.request(A, 201, ROUTE, "POST", operation(self.draft, responsableId=owner))
        route = ROUTE + "/" + created["requerimientoId"]
        path = route + "/acciones"
        self.request(A, 200, route + "/lineas", "PUT", save(1, PAPER))
        self.request(A, 200, path, "POST", send(2))

        def move(version, department):
            updated = self.request(ADMIN, 200, f"{USERS}/{owner}", "PUT", {
                "nombre": "Responsable", "departamentoId": department, "revisionEsperada": version})
            return updated["revision"]

        moved = move(2, 12)
        for action in ("Observar", "Rechazar"):
            payload = decide(action, 3, "Verificar adscripción")
            error = self.request(DIRECTOR, 422, path, "POST", payload)
            self.assertIn("responsableId", error["errors"])
            self.request(DIRECTOR, 404, path + "/" + payload["referenciaOperacion"])
        self.assertEqual(len(self.request(A, 200, route + "/cronologia")), 3)
        restored = move(moved, 11)
        self.request(DIRECTOR, 200, path, "POST", decide("Observar", 3, "Actualizar responsable"))
        move(restored, 12)
        self.request(A, 422, path, "POST", decide("Corregir", 4, "Respuesta"))
        self.request(A, 200, route + "/cabecera", "PUT", operation(self.draft, revisionEsperada=4))
        self.request(A, 200, path, "POST", decide("Corregir", 5))

    def reservation(self, db):
        route = self.enviar()
        path = route + "/acciones"
        self.request(DIRECTOR, 200, path, "POST", decide("AprobarArea", 3))
        # Simular una reserva anterior a la integración de presupuesto en una base desechable.
        db.sql(CONTEXT + f"""SELECT pacc.reservar_presupuesto(
            101,{self.draft['ejercicioId']},'DOP',11,{self.draft['proyectoId']},{self.draft['fuenteId']},
            '{route.rsplit('/', 1)[1]}',4,20.03,'reserva-anterior','presupuesto')""")
        before = balances(db)
        for action in ("Observar", "Rechazar", "AprobarPresupuesto"):
            error = self.request(PRESUPUESTO, 409, path, "POST", decide(action, 4, "Revisar saldo"))
            self.assertEqual(error["code"], "RESERVA_EXISTENTE")
        self.assertEqual(len(self.request(A, 200, route + "/cronologia")), 4)
        self.assertEqual(before, balances(db))

    def race(self):
        route = self.enviar()

        def post(reason):
            req = Request(self.base + route + "/acciones", method="POST",
                          headers={"Authorization": "Bearer " + self.tokens[DIRECTOR],
                                   "Content-Type": "application/json"},
                          data=json.dumps(decide("Rechazar", 3, reason)).encode())
            try:
                response = dev.HTTP.open(req, timeout=10)
            except HTTPError as error:
                response = error
            with response:
                return response.status, json.load(response), reason

        with ThreadPoolExecutor(2) as workers:
            first, second = sorted(workers.map(post, ["Duplicado", "No procede"]), key=lambda x: x[0])
        self.assertEqual((first[0], second[0], second[1]["code"]), (200, 409, "REVISION_OBSOLETA"))
        log = self.request(A, 200, route + "/cronologia")
        self.assertEqual((len(log), log[-1]["motivo"], log[-1]["estado"]), (4, first[2], "rechazado"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

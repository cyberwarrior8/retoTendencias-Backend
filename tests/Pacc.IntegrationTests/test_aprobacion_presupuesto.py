"""BE-04-04. Operaciones HTTP solapadas con PostgreSQL, OIDC y saldos sintéticos."""
from concurrent.futures import ThreadPoolExecutor
import json
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request

from escenario_aprobacion import A, ADMIN, AJENO, B, DIRECTOR, PRESUPUESTO, USERS, EscenarioAprobacion
from test_area import NEXT, approve
from test_cabeceras import OPTIONS, ROUTE, operation
from test_envio import CONTEXT, balances
from test_lineas import PAPER, save
from test_oidc import dev

LINE = PAPER | {"precioUnitario": "30.00"}  # T1 15.00, T2 45.00


def decision(revision=4, **patch):
    if patch.get("accion") == "Observar":
        patch.setdefault("ubicacion", {"seccion": "cabecera"})
    return operation({"accion": "AprobarPresupuesto", "revisionEsperada": revision}, **patch)


class EscenarioPresupuesto(EscenarioAprobacion):
    def compete(self, db, requests):
        # La barrera solo libera el primer techo cuando ambas transacciones esperan los bloqueos.
        barrier = """BEGIN;
            SELECT FROM pacc.techo WHERE tenant_id=101 AND nivel='INSTITUCIONAL' FOR UPDATE;
            SELECT pg_advisory_xact_lock(2504,404);
            DO $$
            DECLARE hasta timestamptz := clock_timestamp()+interval '7 seconds';
            BEGIN
                LOOP
                    PERFORM pg_stat_clear_snapshot();
                    EXIT WHEN (SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()
                        AND usename='pacc_app' AND wait_event_type='Lock'
                        AND query LIKE '%pacc.aprobar_presupuesto%')=2;
                    IF clock_timestamp()>hasta THEN RAISE EXCEPTION 'Las aprobaciones no se solaparon'; END IF;
                    PERFORM pg_sleep(0.02);
                END LOOP;
            END $$;
            COMMIT;"""

        def post(pair):
            path, data = pair
            req = Request(self.base + path, method="POST", headers={
                "Authorization": "Bearer " + self.tokens[PRESUPUESTO], "Content-Type": "application/json"
            }, data=json.dumps(data).encode())
            try:
                response = dev.HTTP.open(req, timeout=12)
            except HTTPError as error:
                response = error
            with response:
                return response.status, json.load(response), path, data

        with ThreadPoolExecutor(3) as workers:
            pending = workers.submit(db.sql, barrier, "postgres")
            deadline = time.monotonic() + 5
            while db.sql("""SELECT EXISTS (SELECT FROM pg_locks WHERE locktype='advisory'
                    AND classid=2504 AND objid=404 AND granted)""") != "t":
                if pending.done():
                    self.fail(pending.result())
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.03)
            result = sorted(workers.map(post, requests), key=lambda item: item[0])
            pending.result()
            return result


class AprobacionPresupuesto(EscenarioPresupuesto):
    def test_aprobacion(self):
        self.ejecutar("025_presupuesto_aprobacion", self.check_flow)

    def check_flow(self, db):
        self.assertEqual(db.sql("""SELECT has_function_privilege('pacc_app',
            'pacc.reservar_presupuesto(bigint,bigint,text,bigint,bigint,bigint,text,bigint,numeric,text,text)',
            'EXECUTE')"""), "f")
        db.sql(CONTEXT + """UPDATE pacc.techo SET monto=100,revision=revision+1
            WHERE tenant_id=101 AND fuente_id IS NOT NULL""")
        before = balances(db)
        first, second = [self.enviar(LINE) + "/acciones" for _ in range(2)]
        self.assertEqual(self.request(PRESUPUESTO, 409, first, "POST", decision(3))["code"],
                         "TRANSICION_NO_DISPONIBLE")
        for path in (first, second):
            receipt = self.request(DIRECTOR, 200, path, "POST", approve())
            self.assertEqual((receipt["revisionActual"], receipt["montoAnual"]), (4, "60.00"))
        pending = self.request(PRESUPUESTO, 200, NEXT)
        self.assertEqual(len(pending), 2)
        self.assertEqual(balances(db), before)
        data = decision(motivo="Disponibilidad comprobada")
        confirm = first + "/" + data["referenciaOperacion"]
        for actor in (A, B, ADMIN, DIRECTOR, AJENO):
            self.request(actor, 403, first, "POST", data)
        self.request(PRESUPUESTO, 400, first, "POST", data | {"monto": "0.01"})
        self.assertEqual(self.request(PRESUPUESTO, 409, first, "POST", decision(3))["code"], "REVISION_OBSOLETA")
        [other] = self.request(B, 200, OPTIONS)["periodos"]
        draft = operation({k: other[k] for k in ("ejercicioId", "periodoId", "anio")}, departamentoId=22)
        foreign = self.request(B, 201, ROUTE, "POST", draft)
        self.request(PRESUPUESTO, 404, ROUTE + "/" + foreign["requerimientoId"] + "/acciones", "POST", decision(1))

        # Retirar solo el permiso de aprobación mantiene la lectura de la bandeja.
        permissions = f"{USERS}/{self.users[PRESUPUESTO]}/permisos"
        grants = self.grants["presupuesto"]
        changed = self.request(ADMIN, 200, permissions, "PUT", {
            "revisionEsperada": 2, "rol": "presupuesto",
            "permisos": [p for p in grants if p != "aprobaciones.aprobar_presupuesto"]})
        self.request(PRESUPUESTO, 403, first, "POST", data)
        self.assertEqual(self.request(PRESUPUESTO, 200, NEXT), pending)
        restored = self.request(ADMIN, 200, permissions, "PUT", {
            "revisionEsperada": changed["revision"], "rol": "presupuesto", "permisos": grants})
        self.assertEqual(before, balances(db))

        period = f"/api/v1/periodos/{self.draft['periodoId']}/estado"
        self.request(ADMIN, 200, period, "PUT", {"accion": "suspender", "motivo": "Revisión institucional", "revisionEsperada": 1})
        self.assertEqual(self.request(PRESUPUESTO, 409, first, "POST", data)["code"], "PERIODO_NO_DISPONIBLE")
        self.request(ADMIN, 200, period, "PUT", {"accion": "reanudar", "motivo": "Revisión institucional", "revisionEsperada": 2})
        db.sql(CONTEXT + """UPDATE pacc.techo SET monto=59.99,revision=revision+1
            WHERE tenant_id=101 AND fuente_id IS NOT NULL""")
        reduced = balances(db)
        error = self.request(PRESUPUESTO, 409, first, "POST", data)
        self.assertEqual(error["code"], "PRESUPUESTO_INSUFICIENTE")
        self.assertIn("PROYECTO", error["errors"]["montoAnual"][0])
        self.assertEqual(balances(db), reduced)
        db.sql(CONTEXT + """UPDATE pacc.techo SET monto=100,revision=revision+1
            WHERE tenant_id=101 AND fuente_id IS NOT NULL""")
        before = balances(db)

        # El fallo ocurre después de reservar y antes de confirmar la transacción.
        db.sql("""ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo
            CHECK (accion<>'AprobarPresupuesto') NOT VALID""")
        self.assertEqual(self.request(PRESUPUESTO, 503, first, "POST", data)["code"], "AUDITORIA_NO_DISPONIBLE")
        self.request(PRESUPUESTO, 404, confirm)
        self.assertEqual(self.request(PRESUPUESTO, 200, NEXT), pending)
        self.assertEqual(before, balances(db))
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")

        winner, loser = self.compete(db, [(first, data), (second, decision())])
        status, approved, path, request = winner
        self.assertEqual(status, 200, winner)
        self.assertEqual((approved["estado"], approved["revisionActual"], approved["montoAnual"]),
                         ("aprobado_presupuesto", 5, "60.00"))
        self.assertEqual((loser[0], loser[1]["code"]), (409, "PRESUPUESTO_INSUFICIENTE"))
        self.assertIn("PROYECTO", loser[1]["errors"]["montoAnual"][0])
        self.request(PRESUPUESTO, 404, loser[2] + "/" + loser[3]["referenciaOperacion"])
        [waiting] = self.request(PRESUPUESTO, 200, NEXT)
        self.assertEqual(waiting["revisionActual"], 4)
        self.assertEqual(loser[2], ROUTE + "/" + waiting["requerimientoId"] + "/acciones")
        after = balances(db)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.operacion_presupuestaria"), "1")
        self.assertEqual(db.sql("""SELECT string_agg(disponible::text,',' ORDER BY techo_id)
            FROM pacc.techo WHERE tenant_id=101 AND reservado=60"""), "440.00,140.00,40.00,40.00,40.00")
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.movimiento_presupuestario m
            JOIN pacc.techo t USING (tenant_id,ejercicio_id,techo_id)
            WHERE m.tipo='RESERVA' AND m.importe=-60 AND m.saldo_resultante=t.disponible
                AND m.revision_techo=t.revision"""), "5")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='AprobarPresupuesto'"), "1")
        self.assertEqual(db.sql(f"""SELECT count(*) FROM pacc.operacion_presupuestaria o
            JOIN pacc.transicion_requerimiento t USING (tenant_id,ejercicio_id,requerimiento_id,sujeto)
            JOIN pacc.evento_auditoria e ON e.tenant_id=t.tenant_id AND e.clave=t.requerimiento_id
                AND e.revision=t.revision AND e.accion=t.accion AND e.sujeto=t.sujeto
            WHERE t.tenant_id=101 AND t.sujeto='{self.subjects[PRESUPUESTO]}'
                AND t.accion='AprobarPresupuesto' AND o.revision_requerimiento=4 AND t.revision=5
                AND o.referencia_operacion=t.referencia::text AND t.referencia='{request["referenciaOperacion"]}'
                AND t.monto=60 AND o.monto=60 AND o.moneda='DOP' AND e.entidad='requerimiento'
                AND e.anterior->>'estado'='aprobado_area' AND e.posterior->>'estado'='aprobado_presupuesto'
                AND e.anterior->>'revision'='4' AND e.posterior->>'revision'='5'"""), "1")

        # Respuesta perdida, mismo UUID con datos distintos y nueva referencia después de la decisión.
        receipt = path + "/" + request["referenciaOperacion"]
        self.assertEqual(self.request(PRESUPUESTO, 200, receipt), approved)
        self.request(DIRECTOR, 404, receipt)
        self.request(B, 404, receipt)
        self.assertEqual(self.request(PRESUPUESTO, 200, path, "POST", request), approved)
        self.assertEqual(self.request(PRESUPUESTO, 409, path, "POST", request | {"motivo": "Cambio"})["code"],
                         "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.request(PRESUPUESTO, 409, loser[2], "POST", request)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.request(PRESUPUESTO, 409, path, "POST", decision(5))["code"], "TRANSICION_NO_DISPONIBLE")
        self.request(PRESUPUESTO, 422, path, "POST", decision(5, accion="Liberar"))
        for action in ("Observar", "Rechazar"):
            forbidden = decision(5, accion=action, motivo="Fuera de etapa")
            self.assertEqual(self.request(PRESUPUESTO, 409, path, "POST", forbidden)["code"],
                             "TRANSICION_NO_DISPONIBLE")
        history = self.request(PRESUPUESTO, 200, path.removesuffix("/acciones") + "/cronologia")
        self.assertEqual([entry["estado"] for entry in history[-2:]], ["aprobado_area", "aprobado_presupuesto"])
        self.assertEqual(after, balances(db))
        after = self.missing_limit(db)
        self.request(ADMIN, 200, period, "PUT", {"accion": "suspender", "motivo": "Revisión institucional", "revisionEsperada": 3})
        self.assertEqual(self.request(PRESUPUESTO, 200, path, "POST", request), approved)
        self.assertEqual(self.request(PRESUPUESTO, 409, loser[2], "POST", loser[3])["code"], "PERIODO_NO_DISPONIBLE")
        self.request(ADMIN, 200, permissions, "PUT", {
            "revisionEsperada": restored["revision"], "rol": "presupuesto", "permisos": ["requerimientos.consultar"]})
        self.request(PRESUPUESTO, 404, receipt)
        self.request(PRESUPUESTO, 403, path, "POST", request)
        self.assertEqual(after, balances(db))
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.transicion_requerimiento WHERE accion='AprobarPresupuesto'"), "1")

    def missing_limit(self, db):
        # Reproducir un expediente histórico importado con aprobación pero sin techo de fuente.
        project = int(db.sql(f"""INSERT INTO pacc.proyecto(tenant_id,ejercicio_id,codigo,nombre)
            VALUES (101,{self.draft["ejercicioId"]},'LEG','Histórico de prueba') RETURNING proyecto_id"""))
        self.request(A, 422, ROUTE, "POST", operation(self.draft, proyectoId=project))
        db.sql(CONTEXT + f"""INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,departamento_id,proyecto_id,monto,sujeto)
            VALUES (101,{self.draft['ejercicioId']},'DOP','PROYECTO',NULL,{project},50,'presupuesto'),
                   (101,{self.draft['ejercicioId']},'DOP','PARTICIPACION',11,{project},50,'presupuesto')""")
        draft = self.request(A, 201, ROUTE, "POST", operation(self.draft, proyectoId=project))
        rid = draft["requerimientoId"]
        route = ROUTE + "/" + rid
        self.request(A, 200, route + "/lineas", "PUT", save(1, PAPER))
        db.sql(CONTEXT + f"""DO $$
            DECLARE r pacc.requerimiento; v pacc.revision_requerimiento;
            BEGIN
                SELECT * INTO STRICT r FROM pacc.requerimiento WHERE tenant_id=101 AND requerimiento_id='{rid}';
                SELECT * INTO STRICT v FROM pacc.revision_requerimiento
                    WHERE tenant_id=101 AND requerimiento_id='{rid}' AND revision=2;
                PERFORM pacc.registrar_transicion(r,v,'ensayo',gen_random_uuid(),'EnviarRevision','en_revision',NULL,20.03);
                SELECT * INTO STRICT v FROM pacc.revision_requerimiento
                    WHERE tenant_id=101 AND requerimiento_id='{rid}' AND revision=3;
                PERFORM pacc.registrar_transicion(r,v,'{self.subjects[DIRECTOR]}',gen_random_uuid(),
                    'AprobarArea','aprobado_area',NULL,20.03);
            END $$;""")
        before = balances(db)
        error = self.request(PRESUPUESTO, 409, route + "/acciones", "POST", decision())
        self.assertEqual(error["code"], "TECHO_NO_CONFIGURADO")
        self.assertIn("PROYECTO", error["errors"]["montoAnual"][0])
        self.assertEqual(before, balances(db))
        return before


if __name__ == "__main__":
    unittest.main(verbosity=2)

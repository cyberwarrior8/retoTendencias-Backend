"""BE-04-03. Decisión del director vigente y entrega a la bandeja de presupuesto."""
from concurrent.futures import ThreadPoolExecutor
import time
import unittest

from escenario_aprobacion import A, ADMIN, AJENO, B, DIRECTOR, OTRO, PRESUPUESTO, USERS, EscenarioAprobacion
from test_cabeceras import OPTIONS, ROUTE, operation
from test_envio import CONTEXT, QUEUE, balances

NEXT = ROUTE + "/aprobados-area"


def approve(revision=3, **patch):
    return operation({"accion": "AprobarArea", "revisionEsperada": revision}, **patch)


class Area(EscenarioAprobacion):
    def test_area(self):
        self.ejecutar("023_area", self.check_flow)

    def check_flow(self, db):
        route = self.enviar()
        path = route + "/acciones"
        data = approve(motivo="  Conforme al plan  ")
        confirm = path + "/" + data["referenciaOperacion"]
        before = balances(db)
        [pending] = self.request(DIRECTOR, 200, QUEUE)
        [period] = self.request(A, 200, OPTIONS)["periodos"]
        self.assertEqual(pending["contexto"], {"departamento": "D1 - Departamento A1",
                                              "desde": period["desde"], "hasta": period["hasta"]})
        self.assertEqual((pending["revisionActual"], pending["estado"]), (3, "en_revision"))
        self.assertEqual(self.request(PRESUPUESTO, 200, NEXT), [])
        for actor in (B, AJENO, OTRO):
            self.assertEqual(self.request(actor, 200, QUEUE), [])
        self.request(ADMIN, 403, NEXT)
        self.request(PRESUPUESTO, 422, NEXT + "?periodoId=0")
        for actor in (A, B, ADMIN, PRESUPUESTO, OTRO):
            self.request(actor, 403, path, "POST", data)
        self.request(AJENO, 404, path, "POST", data)
        self.request(AJENO, 404, route)
        self.request(AJENO, 404, route + "/lineas")
        self.request(DIRECTOR, 400, path, "POST", data | {"departamentoId": 12})
        self.request(DIRECTOR, 422, path, "POST", approve(motivo="x" * 1001))
        self.assertEqual(self.request(DIRECTOR, 409, path, "POST", approve(2))["code"], "REVISION_OBSOLETA")
        self.assertEqual(self.request(DIRECTOR, 200, QUEUE), [pending])
        self.assertEqual(before, balances(db))
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.transicion_requerimiento"), "1")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='AprobarArea'"), "0")

        # Una reasignación concurrente y los cambios de permiso surten efecto con la misma sesión.
        self.reasignacion(db, path, data)
        self.assertEqual(self.request(DIRECTOR, 200, QUEUE), [])
        self.assertEqual(self.request(OTRO, 200, QUEUE), [pending])
        self.asignar(None)
        self.request(OTRO, 403, path, "POST", data)
        self.asignar(DIRECTOR)
        grants = self.grants["director"]
        permissions = f"{USERS}/{self.users[DIRECTOR]}/permisos"
        changed = self.request(ADMIN, 200, permissions, "PUT", {
            "revisionEsperada": 2, "rol": "director",
            "permisos": [p for p in grants if p != "aprobaciones.aprobar_area"]})
        self.request(DIRECTOR, 403, path, "POST", data)
        self.assertEqual(self.request(DIRECTOR, 200, QUEUE), [pending])
        self.request(ADMIN, 200, permissions, "PUT", {
            "revisionEsperada": changed["revision"], "rol": "director", "permisos": grants})

        # Un saldo suficiente para enviar puede ser insuficiente al decidir.
        db.sql(CONTEXT + """UPDATE pacc.techo SET monto=20.02,revision=revision+1
            WHERE tenant_id=101 AND fuente_id IS NOT NULL""")
        reduced = balances(db)
        error = self.request(DIRECTOR, 409, path, "POST", data)
        self.assertEqual(error["code"], "PRESUPUESTO_INSUFICIENTE")
        self.assertIn("PROYECTO", error["errors"]["montoAnual"][0])
        self.assertEqual(reduced, balances(db))
        db.sql(CONTEXT + """UPDATE pacc.techo SET monto=20.03,revision=revision+1
            WHERE tenant_id=101 AND fuente_id IS NOT NULL""")
        before = balances(db)
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (accion<>'AprobarArea') NOT VALID")
        self.assertEqual(self.request(DIRECTOR, 503, path, "POST", data)["code"], "AUDITORIA_NO_DISPONIBLE")
        self.request(DIRECTOR, 404, confirm)
        self.assertEqual(self.request(DIRECTOR, 200, QUEUE), [pending])
        self.assertEqual(self.request(PRESUPUESTO, 200, NEXT), [])
        self.assertEqual(before, balances(db))
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")

        with ThreadPoolExecutor(2) as workers:
            accepted, repeated = workers.map(lambda _: self.request(DIRECTOR, 200, path, "POST", data), range(2))
        self.assertEqual(accepted, repeated)
        self.assertEqual((accepted["accion"], accepted["revisionActual"], accepted["estado"], accepted["montoAnual"]),
                         ("AprobarArea", 4, "aprobado_area", "20.03"))
        self.assertEqual(self.request(DIRECTOR, 200, confirm), accepted)
        self.request(OTRO, 404, confirm)
        self.request(B, 404, confirm)
        self.assertEqual(self.request(DIRECTOR, 409, path, "POST", data | {"motivo": None})["code"],
                         "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.request(DIRECTOR, 409, path, "POST", approve())["code"], "REVISION_OBSOLETA")
        self.assertEqual(self.request(DIRECTOR, 409, path, "POST", approve(4))["code"], "TRANSICION_NO_DISPONIBLE")
        self.assertEqual(self.request(DIRECTOR, 200, QUEUE), [])
        self.assertEqual(self.request(A, 200, QUEUE), [])
        for actor in (OTRO, AJENO, B):
            self.assertEqual(self.request(actor, 200, NEXT), [])
        period = self.draft["periodoId"]
        [approved] = self.request(PRESUPUESTO, 200, f"{NEXT}?periodoId={period}")
        self.assertEqual(self.request(PRESUPUESTO, 200, f"{NEXT}?periodoId={period + 1}"), [])
        self.assertEqual(approved["requerimientoId"], pending["requerimientoId"])
        self.assertEqual((approved["revisionActual"], approved["estado"]), (4, "aprobado_area"))
        self.assertEqual(db.sql(f"""SELECT count(*) FROM pacc.transicion_requerimiento t
            JOIN pacc.evento_auditoria e ON e.tenant_id=t.tenant_id AND e.clave=t.requerimiento_id
                AND e.revision=t.revision AND e.accion=t.accion AND e.sujeto=t.sujeto
            WHERE t.tenant_id=101 AND t.sujeto='{self.subjects[DIRECTOR]}' AND t.accion='AprobarArea'
                AND t.motivo='Conforme al plan' AND t.monto=20.03 AND e.entidad='requerimiento'
                AND e.anterior->>'estado'='en_revision' AND e.posterior->>'estado'='aprobado_area'
                AND e.anterior->>'revision'='3' AND e.posterior->>'revision'='4'
                AND e.posterior->>'areaId'='15' AND e.posterior->>'departamentoId'='11'"""), "1")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='AprobarArea'"), "1")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.revision_requerimiento"), "4")
        # Otro director recibe el área después de la decisión e intenta actuar sobre la revisión anterior.
        self.asignar(OTRO)
        self.request(DIRECTOR, 404, confirm)
        self.assertEqual(self.request(OTRO, 409, path, "POST", approve())["code"], "REVISION_OBSOLETA")
        self.assertEqual(self.request(OTRO, 200, NEXT), [approved])
        self.asignar(DIRECTOR)
        second = self.enviar() + "/acciones"
        control = f"/api/v1/periodos/{period}/estado"
        self.request(ADMIN, 200, control, "PUT",
                     {"accion": "suspender", "motivo": "Revisión institucional", "revisionEsperada": 1})
        self.assertEqual(self.request(DIRECTOR, 409, second, "POST", approve())["code"], "PERIODO_NO_DISPONIBLE")
        self.assertEqual(self.request(PRESUPUESTO, 200, NEXT), [approved | {"estadoPeriodo": "suspendido"}])
        self.request(ADMIN, 200, control, "PUT",
                     {"accion": "reanudar", "motivo": "Revisión concluida", "revisionEsperada": 2})
        # Simular el fin del plazo sin transición manual. Las decisiones previas siguen consultables.
        db.sql(f"""UPDATE pacc.periodo SET desde='2000-01-01',hasta='2000-12-31'
                   WHERE tenant_id=101 AND periodo_id={period}""")
        self.assertEqual(self.request(DIRECTOR, 409, second, "POST", approve())["code"], "PERIODO_NO_DISPONIBLE")
        self.assertEqual(self.request(DIRECTOR, 200, path, "POST", data), accepted)
        expired = approved["contexto"] | {"desde": "2000-01-01", "hasta": "2000-12-31"}
        self.assertEqual(self.request(PRESUPUESTO, 200, NEXT),
                         [approved | {"estadoPeriodo": "cerrado", "contexto": expired}])
        self.assertEqual(self.request(DIRECTOR, 200, QUEUE)[0]["estadoPeriodo"], "cerrado")
        db.sql(f"""UPDATE pacc.periodo SET desde='{self.draft['anio']}-01-01',hasta='{self.draft['anio']}-12-31'
                   WHERE tenant_id=101 AND periodo_id={period}""")
        self.request(DIRECTOR, 200, second, "POST", approve())
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.transicion_requerimiento
            WHERE accion='AprobarArea' AND motivo IS NULL"""), "1")
        self.assertEqual(before, balances(db))

        [other] = self.request(B, 200, OPTIONS)["periodos"]
        draft = operation({k: other[k] for k in ("ejercicioId", "periodoId", "anio")}, departamentoId=22)
        foreign = self.request(B, 201, ROUTE, "POST", draft)
        self.request(DIRECTOR, 404, ROUTE + "/" + foreign["requerimientoId"] + "/acciones", "POST", approve(1))
        self.assertEqual(self.request(B, 200, ROUTE + "/" + foreign["requerimientoId"])["revision"], 1)
        self.sujeto_ambiguo(db, confirm)

    def sujeto_ambiguo(self, db, confirm):
        # El mismo sub en B no afecta la identidad de A. Un segundo emisor en A sí la vuelve ambigua.
        def alta(tenant, department):
            return f"""
                SET pacc.tenant_id='{tenant}';
                INSERT INTO pacc.usuario(tenant_id,nombre,correo,departamento_id,emisor,cuenta,sujeto,
                    estado,resultado,actor,rol,permisos)
                SELECT {tenant},'Z homónimo','homonimo@example.invalid',{department},
                    'https://otro-{tenant}.example.invalid','otro-{tenant}','{self.subjects[DIRECTOR]}',
                    'activo','ALTA_DEMO','demo',rol,permisos FROM pacc.rol_delegable WHERE rol='director';
            """

        db.sql(CONTEXT + alta(202, 22))
        path = self.enviar() + "/acciones"
        [pending] = self.request(DIRECTOR, 200, QUEUE)
        self.request(DIRECTOR, 200, confirm)
        before = balances(db)
        self.rechazo_concurrente(db, path, approve(), alta(101, 11))
        self.assertEqual(self.request(DIRECTOR, 200, QUEUE), [])
        self.assertEqual(self.request(DIRECTOR, 200, NEXT), [])
        self.request(DIRECTOR, 404, confirm)
        self.request(DIRECTOR, 403, path, "POST", approve())

        # El director conectado por OIDC sigue en su departamento. La otra cuenta recibe el área.
        self.users["homonimo"] = int(db.sql("SELECT usuario_id FROM pacc.usuario WHERE cuenta='otro-101'"))
        self.asignar("homonimo")
        self.assertEqual(self.request(DIRECTOR, 200, "/api/v1/sesion")["rol"], "director")
        self.assertEqual(self.request(DIRECTOR, 200, QUEUE), [])
        self.request(DIRECTOR, 404, confirm)
        self.request(DIRECTOR, 403, path, "POST", approve())
        self.assertEqual(self.request(A, 200, QUEUE), [pending])
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='AprobarArea'"), "2")
        self.assertEqual(before, balances(db))

    def reasignacion(self, db, path, data):
        self.rechazo_concurrente(db, path, data, f"""
            SELECT pacc.gestionar_nodo(101,'admin',nodo_id,revision,tipo,codigo,nombre,padre_id,
                {self.users[OTRO]},false) FROM pacc.organigrama WHERE tenant_id=101 AND nodo_id=15;
        """)

    def rechazo_concurrente(self, db, path, data, change):
        update = CONTEXT + "BEGIN;" + change + """
            SELECT pg_advisory_xact_lock(2304,403);
            DO $$
            DECLARE hasta timestamptz := clock_timestamp()+interval '7 seconds';
            BEGIN
                LOOP
                    PERFORM pg_stat_clear_snapshot();
                    EXIT WHEN EXISTS (SELECT FROM pg_stat_activity WHERE datname=current_database()
                        AND usename='pacc_app' AND pg_backend_pid()=ANY(pg_blocking_pids(pid)));
                    IF clock_timestamp()>hasta THEN RAISE EXCEPTION 'No se esperó el cambio concurrente'; END IF;
                    PERFORM pg_sleep(0.02);
                END LOOP;
            END $$;
            COMMIT;"""
        with ThreadPoolExecutor(1) as workers:
            pending = workers.submit(db.sql, update)
            deadline = time.monotonic() + 5
            while db.sql("""SELECT EXISTS (SELECT FROM pg_locks WHERE locktype='advisory'
                    AND classid=2304 AND objid=403 AND granted)""") != "t":
                if pending.done():
                    self.fail(pending.result())
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.03)
            self.request(DIRECTOR, 403, path, "POST", data)
            pending.result()


if __name__ == "__main__":
    unittest.main(verbosity=2)

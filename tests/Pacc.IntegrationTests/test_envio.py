"""BE-04-01. Precomprobación y transición con dos sesiones y base desechable."""
from concurrent.futures import ThreadPoolExecutor
from test_cabeceras import A, ADMIN, B, OPTIONS, ROUTE, EscenarioBorrador, operation
from test_lineas import ITEM, ITEMS, PAPER, save
import time
import unittest

QUEUE = ROUTE + "/en-revision"
CONTEXT = """SET pacc.tenant_id='101'; SET pacc.sujeto='presupuesto';
             SET pacc.correlacion='techo-demo'; SET pacc.ip='127.0.0.1';"""


def send(revision, **patch):
    return operation({"accion": "EnviarRevision", "revisionEsperada": revision}, **patch)


def setup_draft(case):
    options = case.request(A, 200, OPTIONS)
    [period] = options["periodos"]
    draft = {k: period[k] for k in ("ejercicioId", "periodoId", "anio")}
    draft["departamentoId"] = 11
    for table, field in [("areas", "areaId"), ("responsables", "responsableId"),
                         ("proyectos", "proyectoId"), ("fuentes", "fuenteId")]:
        draft[field] = options[table][0][field]
    return draft


def prepare_limits(db, draft):
    year = draft["ejercicioId"]
    project, source = draft["proyectoId"], draft["fuenteId"]
    db.sql(CONTEXT + f"""
        INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,departamento_id,proyecto_id,fuente_id,monto,sujeto)
        VALUES (101,{year},'DOP','INSTITUCIONAL',NULL,NULL,NULL,500,'presupuesto'),
               (101,{year},'DOP','DEPARTAMENTAL',11,NULL,NULL,200,'presupuesto'),
               (101,{year},'DOP','PROYECTO',NULL,{project},NULL,100,'presupuesto'),
               (101,{year},'DOP','PROYECTO',NULL,{project},{source},20.03,'presupuesto');""")


def balances(db):
    return db.sql("""SELECT techo_id,revision,monto,disponible,reservado FROM pacc.techo ORDER BY techo_id;
        SELECT count(*) FROM pacc.movimiento_presupuestario;
        SELECT count(*) FROM pacc.operacion_presupuestaria;""")


class Envio(EscenarioBorrador):
    def test_envio(self):
        self.ejecutar("022_envio", self.check_flow, ("026_avisos",))

    def check_flow(self, db):
        self.request(ADMIN, 201, ITEMS, "POST", operation(ITEM))
        draft = setup_draft(self)
        incomplete = self.request(A, 201, ROUTE, "POST", operation(draft, fuenteId=None))
        partial = ROUTE + "/" + incomplete["requerimientoId"] + "/acciones"
        self.assertIn("fuenteId", self.request(A, 422, partial, "POST", send(1))["errors"])

        def new():
            return ROUTE + "/" + self.request(A, 201, ROUTE, "POST", operation(draft))["requerimientoId"]

        route = new()
        path = route + "/acciones"
        self.assertEqual(self.request(A, 422, path, "POST", send(1))["code"], "DETALLE_INCOMPLETO")
        self.request(A, 200, route + "/lineas", "PUT", save(1, PAPER))
        data = send(2, motivo="Revisar papelería")
        confirm = path + "/" + data["referenciaOperacion"]
        self.request(B, 404, path, "POST", data)
        self.request(ADMIN, 403, path, "POST", data)
        self.request(A, 400, path, "POST", data | {"tenantId": 202})
        self.request(A, 422, path, "POST", send(2, accion="Publicar"))
        self.assertEqual(self.request(A, 409, path, "POST", data)["code"], "TECHO_NO_CONFIGURADO")
        self.request(A, 404, confirm)
        self.assertEqual(self.request(A, 200, QUEUE), [])

        prepare_limits(db, draft)
        before = balances(db)
        expensive = new()
        self.request(A, 200, expensive + "/lineas", "PUT", save(1, PAPER | {"precioUnitario": "10.02"}))
        denied = self.request(A, 409, expensive + "/acciones", "POST", send(2))
        self.assertEqual(denied["code"], "PRESUPUESTO_INSUFICIENTE")
        self.assertIn("PROYECTO", denied["errors"]["montoAnual"][0])
        self.assertEqual(self.request(A, 200, expensive)["estado"], "borrador")
        self.assertEqual(self.request(A, 200, expensive + "/lineas", "PUT", save(2, PAPER))["revision"], 3)
        self.assertEqual(before, balances(db))

        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (accion<>'EnviarRevision') NOT VALID")
        self.assertEqual(self.request(A, 503, path, "POST", data)["code"], "AUDITORIA_NO_DISPONIBLE")
        self.request(A, 404, confirm)
        self.assertEqual(self.request(A, 200, route)["revision"], 2)
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")
        with ThreadPoolExecutor(2) as workers:
            accepted, repeated = workers.map(lambda _: self.request(A, 200, path, "POST", data), range(2))
        self.assertEqual(accepted, repeated)
        self.assertEqual(self.request(A, 200, confirm), accepted)
        self.request(B, 404, confirm)
        self.assertEqual((accepted["estado"], accepted["revisionActual"], accepted["montoAnual"]),
                         ("en_revision", 3, "20.03"))
        self.request(A, 404, route)
        self.assertEqual(self.request(A, 409, path, "POST", send(2))["code"], "REVISION_OBSOLETA")
        self.assertEqual(self.request(A, 409, path, "POST", send(3))["code"], "TRANSICION_NO_DISPONIBLE")
        self.assertEqual(self.request(A, 409, path, "POST", data | {"motivo": None})["code"],
                         "CONFLICTO_IDEMPOTENCIA")
        pid = draft["periodoId"]
        [pending] = self.request(A, 200, QUEUE + "?periodoId=" + str(pid))
        self.assertEqual(pending["requerimientoId"], accepted["requerimientoId"])
        self.assertEqual(self.request(B, 200, QUEUE), [])
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.transicion_requerimiento"), "1")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='EnviarRevision'"), "1")
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.transicion_requerimiento t
            JOIN pacc.linea_requerimiento l USING (tenant_id,ejercicio_id,requerimiento_id,revision)
            JOIN pacc.linea_requerimiento d USING (tenant_id,ejercicio_id,requerimiento_id,linea_id)
            WHERE d.revision=t.revision-1 AND l.importe_anual=d.importe_anual AND l.rubro=d.rubro
              AND t.motivo='Revisar papelería'"""), "1")

        self.assertEqual(before, balances(db))
        self.competing_change(db, expensive + "/acciones")
        self.new_limit(db, draft)
        before = balances(db)
        self.request(ADMIN, 200, ITEMS + "/PAPEL", "PUT", operation(ITEM, revisionEsperada=1, estado="INACTIVO"))
        self.assertEqual(self.request(A, 409, expensive + "/acciones", "POST", send(3))["code"],
                         "INSUMO_ACTUALIZADO")
        self.request(ADMIN, 200, "/api/v1/periodos/" + str(pid) + "/estado", "PUT",
                     {"accion": "cerrar", "revisionEsperada": 1})
        self.assertEqual(self.request(A, 409, expensive + "/acciones", "POST", send(3))["code"],
                         "PERIODO_NO_DISPONIBLE")
        self.assertEqual(self.request(A, 200, path, "POST", data), accepted)
        self.assertEqual(before, balances(db))
        self.assertEqual(self.request(A, 200, expensive)["revision"], 3)

    def competing_change(self, db, path):
        # La misma transacción aumenta el límite y desactiva la unidad.
        # Antes falta saldo. Al terminar hay saldo pero el insumo ya no está vigente.
        db.sql(CONTEXT + """UPDATE pacc.techo SET monto=10,revision=revision+1
            WHERE tenant_id=101 AND fuente_id IS NOT NULL""")
        change = """
            UPDATE pacc.techo SET monto=20.03,revision=revision+1 WHERE tenant_id=101 AND fuente_id IS NOT NULL;
            UPDATE pacc.unidades_medida SET activo=false WHERE tenant_id=101 AND codigo_unidad='RES';
        """
        self.check_race(db, path, send(3), change, "INSUMO_ACTUALIZADO")
        db.sql("UPDATE pacc.unidades_medida SET activo=true WHERE tenant_id=101 AND codigo_unidad='RES'")

    def new_limit(self, db, draft):
        year, source = draft["ejercicioId"], draft["fuenteId"]
        project = int(db.sql(CONTEXT + f"""INSERT INTO pacc.proyecto(tenant_id,ejercicio_id,codigo,nombre)
            VALUES (101,{year},'P2','Segundo proyecto') RETURNING proyecto_id"""))
        db.sql(CONTEXT + f"""INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,proyecto_id,fuente_id,monto,sujeto)
            VALUES (101,{year},'DOP','PROYECTO',{project},{source},100,'presupuesto')""")
        created = self.request(A, 201, ROUTE, "POST", operation(draft, proyectoId=project))
        route = ROUTE + "/" + created["requerimientoId"]
        self.request(A, 200, route + "/lineas", "PUT", save(1, PAPER))
        db.sql("UPDATE pacc.unidades_medida SET activo=false WHERE tenant_id=101 AND codigo_unidad='RES'")
        # Barrera solo en la base desechable. La primera comprobación ya leyó todos los techos.
        original = db.sql("""SELECT pg_get_functiondef(
            'pacc.comprobar_saldo(pacc.requerimiento,pacc.revision_requerimiento,numeric)'::regprocedure)""")
        tail = original.rindex("END")
        db.sql(original[:tail] + "PERFORM pg_advisory_xact_lock(2204,401);\n" + original[tail:])
        change = f"""
            UPDATE pacc.unidades_medida SET activo=true WHERE tenant_id=101 AND codigo_unidad='RES';
            INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,proyecto_id,monto,sujeto)
                VALUES (101,{year},'DOP','PROYECTO',{project},0,'presupuesto');
        """
        try:
            error = self.check_race(db, route + "/acciones", send(2), change, "PRESUPUESTO_INSUFICIENTE")
            self.assertIn("PROYECTO", error["errors"]["montoAnual"][0])
            self.assertEqual(self.request(A, 200, route)["revision"], 2)
        finally:
            db.sql(original)

    def check_race(self, db, path, data, change, expected):
        update = CONTEXT + "BEGIN;" + change + """
            SELECT pg_advisory_xact_lock(2204,401);
            DO $$
            DECLARE hasta timestamptz := clock_timestamp()+interval '7 seconds';
            BEGIN
                LOOP
                    PERFORM pg_stat_clear_snapshot();
                    EXIT WHEN EXISTS (SELECT FROM pg_stat_activity WHERE datname=current_database()
                        AND usename='pacc_app' AND pg_backend_pid()=ANY(pg_blocking_pids(pid)));
                    IF clock_timestamp()>hasta THEN RAISE EXCEPTION 'Sin espera sobre el saldo'; END IF;
                    PERFORM pg_sleep(0.02);
                END LOOP;
            END $$;
            COMMIT;"""
        with ThreadPoolExecutor(1) as workers:
            pending = workers.submit(db.sql, update)
            deadline = time.monotonic() + 5
            while db.sql("""SELECT EXISTS (SELECT FROM pg_locks WHERE locktype='advisory'
                    AND classid=2204 AND objid=401 AND objsubid=2 AND granted)""") != "t":
                if pending.done():
                    self.fail(pending.result())
                if time.monotonic() > deadline:
                    self.fail("No se observó el bloqueo del techo")
                time.sleep(0.04)
            error = self.request(A, 409, path, "POST", data)
            pending.result()
        self.assertEqual(error["code"], expected)
        self.request(A, 404, path + "/" + data["referenciaOperacion"])
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.transicion_requerimiento"), "1")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.movimiento_presupuestario"), "0")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='EnviarRevision'"), "1")
        return error


if __name__ == "__main__":
    unittest.main(verbosity=2)

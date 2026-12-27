"""BE-03-04. Prevalidación y aplicación atómica por un planificador autenticado."""
from concurrent.futures import ThreadPoolExecutor
import json
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request
from uuid import uuid4

from plantilla_lineas import CSV, HEADER, ROW, excel
from test_cabeceras import A, ADMIN, B, OPTIONS, ROUTE, EscenarioBorrador, dev, operation
from test_lineas import ITEM, ITEMS, PAPER, save


class Importaciones(EscenarioBorrador):
    def test_importaciones(self):
        self.ejecutar("021_importaciones", self.check_flow)

    def upload(self, status=200, content=CSV, fmt="csv", revision=1, ref=None, preview=None,
               account=A, path=None, confirm=True):
        params = {"revisionEsperada": revision, "referenciaOperacion": ref or str(uuid4()), "formato": fmt}
        if preview is not None:
            params.update(huellaValidacion=preview["huellaValidacion"], confirmarReemplazo=str(confirm).lower())
        endpoint = (path or self.path) + ("/prevalidar" if preview is None else "")
        req = Request(self.base + endpoint + "?" + urlencode(params), method="POST", data=content, headers={
            "Authorization": "Bearer " + self.tokens[account], "Content-Type": "application/octet-stream"})
        try:
            result = dev.HTTP.open(req, timeout=60)
        except HTTPError as error:
            result = error
        with result:
            response = json.load(result)
            self.assertEqual(result.status, status, str(response)[:500])
            if status >= 400:
                self.assertEqual(result.headers.get_content_type(), "application/problem+json")
                self.assertTrue(response["correlationId"])
            if status == 422:
                self.assertEqual((response["estado"], response["confirmadas"]), ("RECHAZADO", 0))
            return response

    def check_flow(self, db):
        self.request(ADMIN, 201, ITEMS, "POST", operation(ITEM))
        [period] = self.request(A, 200, OPTIONS)["periodos"]
        draft = operation({key: period[key] for key in ("ejercicioId", "anio", "periodoId")}, departamentoId=11)

        def create():
            return ROUTE + "/" + self.request(A, 201, ROUTE, "POST", operation(draft))["requerimientoId"]

        header = create()
        self.path = header + "/importaciones"
        self.upload(403, account=ADMIN)
        self.upload(404, account=B)
        db.sql(f"""BEGIN;
            INSERT INTO pacc.requerimiento(tenant_id,ejercicio_id,requerimiento_id,periodo_id,departamento_id,creador)
              VALUES(101,{draft['ejercicioId']},'OTRO',{draft['periodoId']},12,'otro');
            INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,sujeto)
              VALUES(101,{draft['ejercicioId']},'OTRO',1,'otro');
            COMMIT;""")
        self.upload(404, path=ROUTE + "/OTRO/importaciones")
        self.bad_files()
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.importacion_lineas"), "0")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.operacion_lineas"), "0")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.linea_requerimiento"), "0")
        self.assertEqual(self.request(A, 200, header)["revision"], 1)

        self.pending_revision(db, create())
        self.exact_numbers(create)
        large = create()
        near = ("\ufeff" + HEADER + ROW.replace("Resma", "A" * 940) * 5000).encode()
        self.assertTrue(4_900_000 <= len(near) <= 5_000_000)
        batch = dict(content=near, path=large + "/importaciones", ref=str(uuid4()))
        preview = self.upload(**batch)
        self.assertEqual(preview["validadas"], 5000)
        large_result = self.upload(**batch, preview=preview)
        self.assertEqual((large_result["confirmadas"], large_result["montoAnual"]), (5000, "100150.00"))
        self.assertEqual(self.request(A, 200, large)["numeroLineas"], 5000)

        manual = self.request(A, 200, header + "/lineas", "PUT", save(1, PAPER))
        one = manual["lineas"][0]
        expected = {k: v for k, v in one.items() if k != "lineaId"}
        self.assertEqual([one[f"importeT{i}"] for i in range(1, 5)] + [one["importeAnual"]],
                         ["5.01", "15.02", "0.00", "0.00", "20.03"])
        self.assertEqual(self.upload(409)["code"], "REVISION_OBSOLETA")
        for fmt, content in [("xlsx", excel()), ("xlsx", excel("PACC-REQ-V1", True)),
                             ("xlsx", excel("PACC-REQ-V1"))]:
            detail = create()
            params = dict(content=content, fmt=fmt, path=detail + "/importaciones", ref=str(uuid4()))
            preview = self.upload(**params)
            self.assertEqual((preview["estado"], preview["lineasAnteriores"], preview["confirmadas"]), ("VALIDADO", 0, 0))
            self.assertEqual(self.upload(**params, preview=preview)["estado"], "CONFIRMADO")
            [saved] = self.request(A, 200, detail + "/lineas")["lineas"]
            self.assertEqual({k: v for k, v in saved.items() if k != "lineaId"}, expected)

        ref = str(uuid4())
        query = dict(ref=ref, revision=2)
        preview = self.upload(**query)
        self.assertEqual(preview["anio"], draft["anio"])
        self.assertEqual(preview["periodoId"], draft["periodoId"])
        self.assertEqual((preview["lineasAnteriores"], preview["montoAnual"]), (1, "20.03"))
        self.assertIsNone(preview["filas"][0]["lineaId"])
        self.assertEqual(preview["filas"][0]["estado"], "VALIDADA")
        operation_path = self.path + "/" + ref
        self.request(A, 404, operation_path)
        self.upload(422, **query, preview=preview, confirm=False)
        self.upload(409, **query, preview=preview, content=CSV.replace(b"Resma", b"Otra"))
        self.assertEqual(self.request(A, 200, header + "/lineas"), manual)

        # Una falla al auditar el lote, después de guardar las líneas, revierte ambas operaciones.
        db.sql("""ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT simular_error
            CHECK (accion<>'importar_lineas') NOT VALID""")
        self.assertEqual(self.upload(503, **query, preview=preview)["code"], "AUDITORIA_NO_DISPONIBLE")
        self.request(A, 404, operation_path)
        self.assertEqual(self.request(A, 200, header + "/lineas"), manual)
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT simular_error")
        with ThreadPoolExecutor(2) as executor:
            result, repeated = executor.map(lambda _: self.upload(**query, preview=preview), range(2))
        self.assertEqual(result, repeated)
        self.assertEqual((result["revision"], result["confirmadas"], result["validadas"]), (3, 1, 1))
        self.assertEqual(self.request(A, 200, operation_path), result)
        self.request(B, 404, operation_path)
        self.request(ADMIN, 403, operation_path)
        [saved] = self.request(A, 200, header + "/lineas")["lineas"]
        self.assertEqual({k: v for k, v in saved.items() if k != "lineaId"}, expected)
        self.assertEqual(result["filas"][0]["lineaId"], saved["lineaId"])
        self.assertNotEqual(saved["lineaId"], one["lineaId"])
        self.assertEqual(self.upload(409, content=b"otro", **query, preview=preview)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.upload(409, ref=ref, revision=3)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.upload(409, ref=ref, path=create() + "/importaciones")["code"], "CONFLICTO_IDEMPOTENCIA")

        mixed = (HEADER + ROW + ROW.replace("Resma", "Segunda")).encode()
        another = dict(ref=str(uuid4()), revision=3, content=mixed)
        proposal = self.upload(**another)
        changed = operation(ITEM, nombre="Resma reciclada", revisionEsperada=1)
        self.request(ADMIN, 200, ITEMS + "/PAPEL", "PUT", changed)
        self.assertEqual(self.upload(409, **another, preview=proposal)["code"], "PREVALIDACION_OBSOLETA")
        updated = self.upload(**another)
        self.assertEqual([row["revisionInsumo"] for row in updated["filas"]], [2, 2])
        complete = self.upload(**another, preview=updated)
        self.assertEqual([row["fila"] for row in complete["filas"]], [2, 3])
        self.assertEqual((complete["revision"], complete["montoAnual"], complete["confirmadas"]), (4, "40.06", 2))
        self.assertEqual(self.request(A, 200, header)["numeroLineas"], 2)
        deactivated = operation(changed, estado="INACTIVO", revisionEsperada=2)
        self.request(ADMIN, 200, ITEMS + "/PAPEL", "PUT", deactivated)
        self.assertEqual(self.upload(422, revision=4)["errores"][0]["codigo"], "INSUMO_INACTIVO")
        self.request(ADMIN, 200, f"/api/v1/periodos/{draft['periodoId']}/estado", "PUT",
                     {"accion": "suspender", "motivo": "Revisión institucional", "revisionEsperada": 1})
        self.assertEqual(self.upload(409, revision=4)["code"], "PERIODO_NO_DISPONIBLE")
        self.assertEqual(self.upload(**query, preview=preview), result)
        self.assertEqual(self.upload(**query), result)
        self.assertEqual(self.request(A, 200, operation_path), result)
        self.assertEqual(db.sql("SELECT count(*),sum(cardinality(filas)) FROM pacc.importacion_lineas"), "8|5008")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='importar_lineas'"), "8")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.movimiento_presupuestario"), "0")
        [planner] = self.request(ADMIN, 200, "/api/v1/usuarios")
        self.request(ADMIN, 200, f"/api/v1/usuarios/{planner['id']}/permisos", "PUT",
                     {"rol": "consultor", "permisos": ["requerimientos.consultar"],
                      "revisionEsperada": planner["revision"]})
        self.upload(403, **query, preview=preview)
        self.request(A, 403, operation_path)

    def exact_numbers(self, create):
        # Tanto la variante de columna como la de Control conservan el literal XML.
        for short, price, quantity, amount in [
                (False, "99999999999999.99", "1.0000", "99999999999999.99"),
                (True, "1.00", "99999999999999.9999", "100000000000000.00")]:
            detail = create()
            address = "DEF" if short else "EFG"
            cells = {key + "2": ("n", value) for key, value in zip(address, [price, quantity, "0"])}
            xlsx = excel("PACC-REQ-V1" if short else None, short, cells)
            args = dict(content=xlsx, fmt="xlsx", path=detail + "/importaciones", ref=str(uuid4()))
            csv = (HEADER + ROW.replace("10.01,0.5,1.5", f"{price},{quantity},0")).encode()
            self.assertEqual(self.upload(content=csv, path=args["path"])["montoAnual"], amount)
            proposal = self.upload(**args)
            self.assertEqual(proposal["montoAnual"], amount)
            self.assertEqual(self.upload(**args, preview=proposal)["montoAnual"], amount)
            [saved] = self.request(A, 200, detail + "/lineas")["lineas"]
            self.assertEqual((saved["precioUnitario"], saved["cantidadT1"]), (price, quantity))

    def pending_revision(self, db, detail):
        # Una edición todavía no confirmada mantiene bloqueada la cabecera. La prevalidación
        # debe contar las líneas de la revisión que encuentra tras adquirir ese bloqueo.
        rid = detail.rsplit("/", 1)[1]
        update = f"""BEGIN;
            SET LOCAL pacc.tenant_id='101';
            SET LOCAL pacc.ip='127.0.0.1';
            SET LOCAL pacc.correlacion='edicion-concurrente';
            SELECT pacc.guardar_lineas(101,'editor',11,'{rid}',1,gen_random_uuid(),'ensayo',
                '[{{"posicion":0,"codigo_insumo":"PAPEL","revision_insumo":1,"rubro":"Oficina",
                   "precio_unitario":10.01,"cantidad_t1":0.5,"cantidad_t2":1.5,
                   "cantidad_t3":0,"cantidad_t4":0,"importe_anual":20.03}}]'::jsonb);
            SELECT pg_advisory_xact_lock(2103,4);
            DO $$
            DECLARE limite timestamptz := clock_timestamp()+interval '8 seconds';
            BEGIN
                LOOP
                    PERFORM pg_stat_clear_snapshot();
                    EXIT WHEN EXISTS (SELECT FROM pg_stat_activity WHERE datname=current_database()
                        AND usename='pacc_app' AND pg_backend_pid()=ANY(pg_blocking_pids(pid)));
                    IF clock_timestamp()>limite THEN RAISE EXCEPTION 'La API no esperó la cabecera'; END IF;
                    PERFORM pg_sleep(0.02);
                END LOOP;
            END $$;
            COMMIT;"""
        with ThreadPoolExecutor(1) as workers:
            pending = workers.submit(db.sql, update)
            deadline = time.monotonic() + 6
            while db.sql("""SELECT EXISTS (SELECT FROM pg_locks WHERE locktype='advisory'
                    AND classid=2103 AND objid=4 AND objsubid=2 AND granted)""") != "t":
                if pending.done():
                    self.fail(pending.result())
                if time.monotonic() > deadline:
                    self.fail("No se observó la edición pendiente")
                time.sleep(0.04)
            preview = self.upload(revision=2, path=detail + "/importaciones")
            pending.result()
        self.assertEqual(preview["lineasAnteriores"], 1)
        self.assertEqual(self.request(A, 200, detail)["revision"], 2)

    def bad_files(self):
        for data, fmt, code in [
                (b"", "csv", "TAMANO_INVALIDO"), (b"\xff", "csv", "ARCHIVO_INVALIDO"),
                (HEADER.encode(), "csv", "SIN_FILAS"), (CSV, "xls", "FORMATO_INVALIDO"),
                (CSV.replace(b",", b";"), "csv", "CABECERA_INVALIDA"),
                (CSV.replace(b"V1", b"V0"), "csv", "PLANTILLA_VERSION_NO_SOPORTADA"),
                (CSV.replace(b"rubro", b"anio"), "csv", "CABECERA_INVALIDA"),
                ((HEADER + ROW * 5001).encode(), "csv", "LIMITE_FILAS"),
                (b"x" * 5_000_001, "csv", "TAMANO_INVALIDO"),
                (b"sin libro", "xlsx", "ARCHIVO_INVALIDO"),
                (excel("PACC-REQ-V0"), "xlsx", "PLANTILLA_VERSION_CONFLICTO")]:
            self.assertEqual(self.upload(422, data, fmt)["code"], code)
        bad = excel(changes={"E2": ("e", "#VALUE!"), "G2": ("e", "#REF!"), "H2": ("f", "1+2")})
        errors = self.upload(422, bad, "xlsx")["errores"]
        self.assertEqual([(e["fila"], e["campo"], e["codigo"]) for e in errors], [
            (2, "precio_unitario", "CELDA_ERROR"), (2, "cantidad_t2", "CELDA_ERROR"),
            (2, "cantidad_t3", "FORMULA_NO_PERMITIDA")])
        self.assertEqual([e["valor"] for e in errors], ["#VALUE!", "#REF!", "=1+2"])
        for address, field in [("E2", "precio_unitario"), ("F2", "cantidad_t1")]:
            tiny = excel(changes={address: ("n", "1e-400")})
            [error] = self.upload(422, tiny, "xlsx")["errores"]
            self.assertEqual((error["fila"], error["campo"], error["valor"]), (2, field, "1e-400"))
        data = (HEADER + ROW + ROW.replace("PAPEL", "DESCONOCIDO") + ROW.replace("10.01", '"10,01"')
                + ROW.replace("0.5", "0.00001") + ROW.replace("Resma", "@funcion")).encode()
        invalid = self.upload(422, data)
        self.assertEqual(invalid["filasValidadas"], [2])
        self.assertEqual([(e["fila"], e["campo"]) for e in invalid["errores"]], [
            (3, "codigo_insumo"), (4, "precio_unitario"), (5, "cantidad_t1"), (6, "descripcion_tecnica")])
        multiline = (HEADER + ROW.replace("Resma", '"Resma,\nblanca"') + "\n" + ROW.replace("1.5", "-1")).encode()
        bad_row = self.upload(422, multiline)["errores"][0]
        self.assertEqual((bad_row["fila"], bad_row["campo"]), (5, "cantidad_t2"))
        too_much = (HEADER + ROW.replace("10.01", "100000000").replace("0.5", "100000000")).encode()
        self.assertEqual(self.upload(422, too_much)["errores"][0]["codigo"], "MONTO_FUERA_DE_RANGO")
        peak = ROW.replace("10.01", "9999999999999999.99").replace("0.5,1.5", "1,0")
        overflow = self.upload(422, (HEADER + peak + ROW).encode())["errores"][0]
        self.assertEqual((overflow["fila"], overflow["campo"], overflow["codigo"]),
                         (3, "monto_anual", "MONTO_FUERA_DE_RANGO"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

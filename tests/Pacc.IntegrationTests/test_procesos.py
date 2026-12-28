"""BE-06-02 · RN-005. Un proceso y un expediente para cada conjunto de orígenes activos."""
from decimal import Decimal
import unittest

from escenario_aprobacion import A, ADMIN, B, DIRECTOR, OTRO, PRESUPUESTO
from local_db import database, migrate
from escenario_compras import COMPRAS, SEGUNDO, LINEAS, MODALIDADES, EscenarioCompras, compra
from test_auditoria import AUDIT
from test_cabeceras import ROOT, operation
from test_envio import CONTEXT, balances
from test_lineas import PAPER


class Procesos(EscenarioCompras):
    def test_procesos(self):
        self.ejecutar("031_procesos", self.check_flow)

    def test_preparacion_demo_srs(self):
        with database(srs=True) as db:
            vigentes = """SELECT tenant_id, string_agg(codigo, ',' ORDER BY codigo COLLATE "C")
                FROM pacc.modalidad_compra
                WHERE tenant_id IN (101,202)
                    AND (statement_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date
                        BETWEEN desde AND coalesce(hasta, 'infinity'::date)
                GROUP BY tenant_id ORDER BY tenant_id"""
            expected = "101|CD,CM,CP,EX,LPI,LPN,SO\n202|CD,CM,CP,EX,LPI,LPN,SO"
            self.assertEqual(db.sql(vigentes), expected)
            registro = "SELECT count(*) FROM pacc_dev.migracion WHERE archivo='demo-modalidades-srs'"
            self.assertEqual(db.sql(registro), "1")
            registros = "SELECT count(*) FROM pacc.modalidad_compra WHERE tenant_id IN (101,202)"
            self.assertEqual(db.sql(registros), "18")

            migrate.prepare_db(db.command, srs=True)
            self.assertEqual(db.sql(vigentes), expected)
            self.assertEqual(db.sql(registro), "1")
            self.assertEqual(db.sql(registros), "18")

    def check_flow(self, db):
        self.assertEqual(self.lineas(), [])
        version, published = self.publicar_dos()
        # UX-03. El mismo identificador en otra institución pertenece a un año diferente.
        fiscal_id, year = self.draft["ejercicioId"], self.draft["anio"]
        self.assertNotEqual(fiscal_id, year)
        other_year = 2027 if year != 2027 else 2028
        db.sql(f"""INSERT INTO pacc.ejercicio(tenant_id,ejercicio_id,anio,moneda)
                   VALUES (202,{fiscal_id},{other_year},'DOP')""")
        rows = self.lineas()
        self.assertEqual((len(rows), sum(r["origenes"] for r in rows)), (7, 8))
        self.assertEqual(sum(Decimal(r["importe"]) for r in rows), Decimal("50.06"))
        groups = {g["grupoId"]: g for g in version["grupos"]}
        self.assertCountEqual([r["grupoId"] for r in rows], groups.keys())
        for row in rows:
            self.assertEqual((row["ejercicioId"], row["anio"]), (fiscal_id, year))
            source = groups[row["grupoId"]]
            self.assertEqual(row["contexto"]["departamento"], source["departamento"])
            self.assertIn(row["contexto"]["departamento"], ("D1 - Departamento A1", "D2 - Departamento A2"))
            self.assertLessEqual(row["contexto"]["desde"], row["contexto"]["hasta"])
            for field in ("departamentoId", "trimestre", "codigoUnspsc", "rubro", "codigoUnidad",
                          "codigoAuxiliar", "moneda", "importe"):
                self.assertEqual(row[field], source[field])
            self.assertEqual(row["origenes"], len(source["origenes"]))
            self.assertEqual((row["ejercicioId"], row["periodoId"]),
                             (self.draft["ejercicioId"], self.draft["periodoId"]))
            self.assertEqual((row["versionId"], row["revisionPublicada"], row["corte"]),
                             (published["versionId"], 3, published["corte"]))
            self.assertEqual((row["elegible"], row["bloqueo"]), (True, None))
        first = self.oficina(rows)
        self.assertEqual((first["importe"], first["origenes"]), ("7.51", 2))
        before = balances(db)
        self.validar_acceso(db, first)
        self.validar_modalidades(db, first)
        self.validar_revocacion(db, first)
        self.contar(db, 0, 0)

        # ESC-033. Los fallos entre proceso, expediente y auditoría no dejan huérfanos.
        data = compra(first)
        self.fallo(db, data, "expediente", "false", "EXPEDIENTE_NO_DISPONIBLE")
        self.fallo(db, data, "evento_auditoria", "accion<>'IniciarCompra'", "AUDITORIA_NO_DISPONIBLE")
        (ok, result), (again, copy) = self.solapar(db, data, data)
        self.assertEqual((ok, again, copy), (200, 200, result))
        self.verificar_resultado(first, data, result)
        self.contar(db, 1, 2)
        self.verificar_recibo(data, result, first)
        original = self.vinculo(db, result)
        self.assertEqual(len(original.splitlines()), 2)

        # ESC-031. Dos UUID sobre la misma línea. El trimestre distinto de una misma línea sí es elegible.
        current = self.lineas()
        self.assertEqual(self.oficina(current), first | {"elegible": False, "bloqueo": "PROCESO_ACTIVO",
                                                       "procesosActivos": [result["procesoId"]]})
        other = self.oficina(current, trimestre=2)
        self.assertTrue(other["elegible"])
        left, right = compra(other), compra(other, "DEMO-B")
        (ok, saved), (conflict, error) = self.solapar(db, left, right)
        self.assertEqual((ok, conflict, error["code"]), (200, 409, "PROCESO_ACTIVO"))
        self.assertTrue(error["correlationId"])
        winner, loser = (left, right) if saved["referenciaOperacion"] == left["referenciaOperacion"] else (right, left)
        self.verificar_resultado(other, winner, saved)
        self.assertEqual(self.iniciar(winner), saved)
        self.recibo(loser, 404)
        self.assertNotEqual(result["numero"], saved["numero"])
        self.assertNotEqual(result["expedienteId"], saved["expedienteId"])
        self.contar(db, 2, 3)
        self.assertEqual(balances(db), before)
        self.entre_versiones(db, first, published, data, result, original)
        self.auditoria(db)
        self.modalidades_srs(db, data, result)

    def modalidades_srs(self, db, data, result):
        sql = (ROOT / "tests/Fixtures/modalidades_srs.sql").read_text(encoding="utf-8")
        db.sql("BEGIN; SET LOCAL TIME ZONE 'Pacific/Kiritimati';\n" + sql + "\nCOMMIT;")
        db.sql(sql)
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.modalidad_compra
            WHERE tenant_id IN (101,202) AND codigo IN ('DEMO-A','DEMO-B')
            AND hasta=(statement_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date - 1"""), "4")
        self.assertEqual([(m["codigo"], m["nombre"]) for m in self.request(COMPRAS, 200, MODALIDADES)], [
            ("CD", "Contratación Directa"),
            ("CM", "Compra Menor"),
            ("CP", "Comparación de Precios"),
            ("EX", "Procesos por Excepción"),
            ("LPI", "Licitación Pública Internacional"),
            ("LPN", "Licitación Pública Nacional"),
            ("SO", "Sorteo de Obras"),
        ])
        self.assertEqual(self.recibo(data), result)
        self.assertEqual(self.proceso(result), result)
        free = next(row for row in self.lineas() if row["elegible"])
        for code in ("DEMO-A", "SOLO-B"):
            self.assertEqual(self.iniciar(compra(free, code), 422)["code"], "MODALIDAD_NO_VIGENTE")
        created = self.iniciar(compra(free, "CM"))
        self.assertEqual(self.proceso(created)["modalidad"], "CM")
        self.assertEqual(self.iniciar(compra(free, "CP"), 409)["code"], "PROCESO_ACTIVO")

    def validar_acceso(self, db, line):
        data = compra(line)
        for actor in (A, ADMIN, OTRO, DIRECTOR, PRESUPUESTO):
            self.request(actor, 403, MODALIDADES)
            self.request(actor, 403, LINEAS)
            self.iniciar(data, 403, actor)
        self.assertEqual(self.lineas(B), [])
        self.iniciar(data, 404, B)
        self.iniciar(data | {"grupoId": line["grupoId"] + 1000}, 404)
        for patch in ({"tenantId": 202}, {"sujeto": "otro"}, {"expedienteId": 1}, {"estado": "cancelado"}):
            self.iniciar(data | patch, 400)
        for field, value in (("grupoId", 0), ("versionId", 0), ("revisionEsperada", 0),
                             ("referenciaOperacion", "00000000-0000-0000-0000-000000000000")):
            self.assertIn(field, self.iniciar(data | {field: value}, 422)["errors"])
        self.assertEqual(self.iniciar(data | {"revisionEsperada": 2}, 409)["code"], "REVISION_OBSOLETA")
        for table in ("proceso_compra", "expediente", "origen_compra", "modalidad_compra"):
            self.assertEqual(db.sql(f"""SELECT has_table_privilege('pacc_app','pacc.{table}',
                'INSERT,UPDATE,DELETE,TRUNCATE')"""), "f")

    def validar_modalidades(self, db, line):
        db.sql("""INSERT INTO pacc.modalidad_compra(tenant_id,codigo,nombre,desde,hasta) VALUES
            (101,'VENCIDA','Vencida','2000-01-01','2001-01-01'),
            (101,'FUTURA','Futura','2999-01-01',NULL),
            (202,'SOLO-B','Solo B','2000-01-01',NULL)""")
        choices = self.request(COMPRAS, 200, MODALIDADES)
        self.assertCountEqual([row["codigo"] for row in choices], ["DEMO-A", "DEMO-B"])
        for row in choices:
            self.assertTrue(row["nombre"] and row["desde"] and "hasta" in row)
        self.assertIn("SOLO-B", [row["codigo"] for row in self.request(B, 200, MODALIDADES)])
        for code in ("VENCIDA", "FUTURA", "SOLO-B", "AUSENTE", "DEMO-A ", "X" * 41):
            self.assertEqual(self.iniciar(compra(line, code), 422)["code"], "MODALIDAD_NO_VIGENTE")

    def validar_revocacion(self, db, line):
        # Ambas solicitudes pasan el control HTTP antes de que se retire el permiso de escritura.
        revoke = CONTEXT + f"""
            SELECT pacc.asignar_permisos(101,usuario_id,'admin-a',revision,'compras',ARRAY['compras.consultar'])
            FROM pacc.usuario WHERE tenant_id=101 AND usuario_id={self.users[SEGUNDO]};"""
        data = compra(line)
        replies = self.solapar(db, data, compra(line), SEGUNDO, revoke)
        self.assertEqual([status for status, _ in replies], [403, 403])
        self.iniciar(data, 403, SEGUNDO)
        self.assertEqual(self.oficina(self.lineas(SEGUNDO)), line)
        self.perfil(SEGUNDO, "compras")

    def fallo(self, db, data, table, check, expected):
        db.sql(f"ALTER TABLE pacc.{table} ADD CONSTRAINT fallo CHECK ({check}) NOT VALID")
        try:
            self.assertEqual(self.iniciar(data, 503)["code"], expected)
        finally:
            db.sql(f"ALTER TABLE pacc.{table} DROP CONSTRAINT fallo")
        self.recibo(data, 404)
        self.assertTrue(self.oficina(self.lineas())["elegible"])
        self.contar(db, 0, 0)

    def contar(self, db, count, origins):
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.proceso_compra;
            SELECT count(*) FROM pacc.expediente;
            SELECT count(*) FROM pacc.origen_compra;
            SELECT count(*) FROM pacc.evento_auditoria WHERE accion='IniciarCompra'"""),
            f"{count}\n{count}\n{origins}\n{count}")

    def verificar_resultado(self, line, data, result):
        self.assertGreater(result["procesoId"], 0)
        self.assertGreater(result["expedienteId"], 0)
        self.assertTrue(result["creado"])
        self.assertEqual(result["numero"], f"PC-{result['procesoId']}")
        for key in ("anio", "ejercicioId", "periodoId", "versionId", "grupoId", "moneda", "importe"):
            self.assertEqual(result[key], line[key])
        self.assertEqual((result["estado"], result["revision"]), ("iniciado", 1))
        self.assertEqual((result["modalidad"], result["referenciaOperacion"]),
                         (data["modalidad"], data["referenciaOperacion"]))

    def verificar_recibo(self, data, result, first):
        self.assertEqual(self.proceso(result), result)
        self.assertEqual(self.proceso(result, actor=SEGUNDO), result)
        self.assertEqual(self.recibo(data), result)
        self.recibo(data, 404, SEGUNDO)
        self.proceso(result, 404, B)
        self.recibo(data, 404, B)
        self.proceso(result, 403, A)
        self.assertEqual(self.iniciar(data, 409, SEGUNDO)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.iniciar(data | {"modalidad": "DEMO-B"}, 409)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.iniciar(compra(first), 409)["code"], "PROCESO_ACTIVO")

    @staticmethod
    def vinculo(db, result):
        return db.sql(f"""SELECT p.version_id,p.grupo_id,p.revision_publicada,e.expediente_id,
                o.requerimiento_id,o.linea_id,o.trimestre
            FROM pacc.proceso_compra p JOIN pacc.expediente e USING (tenant_id,proceso_id)
            JOIN pacc.origen_compra o USING (tenant_id,proceso_id,version_id,grupo_id,trimestre)
            JOIN pacc.origen_plan g USING (tenant_id,version_id,grupo_id,requerimiento_id,linea_id,trimestre)
            WHERE p.tenant_id=101 AND p.proceso_id={result["procesoId"]} AND p.version_id={result["versionId"]}
                AND p.grupo_id={result["grupoId"]} AND p.revision_publicada=3
                AND e.expediente_id={result["expedienteId"]} ORDER BY o.requerimiento_id,o.linea_id""")

    def entre_versiones(self, db, first, published, data, result, original):
        # Un nuevo origen se fusiona con el grupo de 7.51. Dos de los tres orígenes ya están activos.
        self.aprobar_presupuesto(self.aprobar_area(11, PAPER))
        before = balances(db)
        newer = self.consolidar(self.nueva())["version"]
        v1, v2 = first["versionId"], newer["versionId"]
        self.assertEqual(self.publicada(), published)
        candidate = self.oficina(newer["grupos"]) | {"versionId": v2, "revisionPublicada": 3}
        changed = compra(candidate) | {"referenciaOperacion": data["referenciaOperacion"]}
        self.assertEqual(self.iniciar(changed, 409)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.iniciar(compra(candidate), 409)["code"], "VERSION_NO_VIGENTE")
        self.publicar_version(v2)
        merged = self.oficina(self.lineas())
        self.assertEqual((merged["versionId"], merged["origenes"], merged["importe"]), (v2, 3, "12.52"))
        self.assertEqual((merged["elegible"], merged["bloqueo"]), (False, "PROCESO_ACTIVO"))
        self.assertEqual(self.iniciar(compra(merged), 409)["code"], "PROCESO_ACTIVO")
        self.assertEqual(self.iniciar(compra(first), 409)["code"], "VERSION_NO_VIGENTE")

        # ESC-032. Recuperar y volver a publicar no cancela el proceso ni libera sus orígenes.
        restore = operation({"versionActualId": v2, "revisionEsperada": 3, "revisionPeriodo": 1,
                             "motivo": "Volver al primer corte publicado"})
        restored = self.request(ADMIN, 200, self.versions + f"/{v1}/recuperar", "POST", restore)
        v3 = restored["versionId"]
        self.publicar_version(v3)
        rows = self.lineas()
        historical = self.oficina(rows)
        self.assertEqual((historical["versionId"], historical["importe"], historical["origenes"]), (v3, "7.51", 2))
        self.assertEqual((historical["elegible"], historical["bloqueo"]), (False, "PROCESO_ACTIVO"))
        self.assertEqual(self.iniciar(compra(historical), 409)["code"], "PROCESO_ACTIVO")
        self.assertEqual(self.iniciar(data), result)
        self.assertEqual(self.proceso(result), result)
        self.assertEqual(self.recibo(data), result)
        self.assertEqual(self.vinculo(db, result), original)
        self.contar(db, 2, 3)
        independent = self.oficina(rows, departamento=12)
        self.assertTrue(independent["elegible"])
        other = compra(independent, "DEMO-B")
        self.verificar_resultado(independent, other, self.iniciar(other))
        self.contar(db, 3, 4)
        self.assertEqual(balances(db), before)

    def auditoria(self, db):
        self.perfil(PRESUPUESTO, "auditor")
        grants = self.request(PRESUPUESTO, 200, AUDIT + "?accion=PERMISOS_ASIGNADOS&limite=100")["eventos"]
        [grant] = [e for e in grants if e["entidad"] == "permisos" and e["clave"] == str(self.users[COMPRAS])]
        self.assertEqual(grant["posterior"]["valores"]["rol"], "compras")
        events = self.request(PRESUPUESTO, 200, AUDIT + "?accion=IniciarCompra")["eventos"]
        self.assertEqual(len(events), 3)
        self.assertCountEqual([e["posterior"]["valores"]["monto"] for e in events], ["7.51", "15.02", "5.01"])
        for event in events:
            self.assertTrue(event["correlacion"])
            self.assertEqual(event["posterior"]["valores"]["estado"], "iniciado")
            self.assertEqual((event["actor"], event["entidad"], event["revision"]),
                             (self.subjects[COMPRAS], "proceso_compra", 1))
        self.assertEqual(db.sql("""SET pacc.tenant_id='202';
            SELECT count(*) FROM pacc.proceso_compra;
            SELECT count(*) FROM pacc.origen_compra;
            SELECT count(*) FROM pacc.expediente""", "pacc_app"), "0\n0\n0")


if __name__ == "__main__":
    unittest.main(verbosity=2)

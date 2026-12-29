"""BE-05-01. ESC-026 a ESC-028 con PostgreSQL, Keycloak y la API real."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import time
import unittest

from escenario_aprobacion import A, ADMIN, B, DIRECTOR, OTRO, PRESUPUESTO
from escenario_consolidacion import EscenarioConsolidacion
from test_cabeceras import OPTIONS, ROUTE, operation
from test_envio import CONTEXT, balances
from test_lineas import ITEM, ITEMS, PAPER


class Consolidacion(EscenarioConsolidacion):
    def test_corte(self):
        self.ejecutar("027_consolidacion", self.check_flow, ("030_publicacion",))

    def check_flow(self, db):
        data = self.nueva(motivo="📦" * 501)
        preview = self.lotes + "/elegibilidad"
        self.assertEqual(self.request(ADMIN, 200, preview)["requerimientos"], [])
        for account in (A, B, DIRECTOR, PRESUPUESTO):
            self.request(account, 403, preview)
            self.request(account, 403, self.lotes, "POST", data)
        self.request(ADMIN, 400, self.lotes, "POST", data | {"tenantId": 101})
        self.consolidar(data | {"referenciaOperacion": "00000000-0000-0000-0000-000000000000"}, 422)
        for invalid in ("📦" * 1001, "Corte\0inválido"):
            self.assertIn("motivo", self.consolidar(data | {"motivo": invalid}, 422)["errors"])
        [other] = self.request(B, 200, OPTIONS)["periodos"]
        foreign = f"/api/v1/periodos/{other['periodoId']}"
        self.request(ADMIN, 404, foreign + "/consolidaciones/elegibilidad")
        self.request(ADMIN, 404, foreign + "/consolidaciones", "POST", data | {"ejercicioId": other["ejercicioId"]})
        self.consolidar(data | {"ejercicioId": other["ejercicioId"]}, 404)
        self.consultar(data, 404)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.consolidacion"), "0")
        self.fallo(self.nueva(2), 409, "REVISION_OBSOLETA")
        self.fallo(self.nueva(), 409, "SIN_APORTES_ELEGIBLES")

        first, second = self.aprobar_dos()
        late = self.aprobar_area(11, PAPER)
        draft = self.request(A, 201, ROUTE, "POST", operation(self.draft))["requerimientoId"]
        snapshot = self.request(ADMIN, 200, preview)
        names = {11: "D1 - Departamento A1", 12: "D2 - Departamento A2"}
        for entry in snapshot["requerimientos"]:
            self.assertEqual(entry["departamento"], names[entry["departamentoId"]])
        self.assertEqual((snapshot["revisionPeriodo"], snapshot["estadoPeriodo"], snapshot["moneda"]),
                         (1, "abierto", "DOP"))
        self.assertEqual({r["requerimientoId"]: (r["revision"], r["elegible"], r["montoAnual"])
                          for r in snapshot["requerimientos"]},
                         {first: (5, True, "30.03"), second: (5, True, "20.03"),
                          late: (4, False, None), draft: (1, False, None)})
        before = balances(db)
        # Simular que se recibe dos veces una contribución. Solo se altera la fuente del ensayo desechable.
        db.sql(f"""ALTER VIEW pacc.entradas_consolidacion RENAME TO entradas_originales;
            CREATE TABLE pacc.repeticion AS SELECT * FROM pacc.entradas_originales
              WHERE requerimiento_id='{first}' AND trimestre=2;
            CREATE VIEW pacc.entradas_consolidacion WITH (security_invoker=true) AS
              SELECT * FROM pacc.entradas_originales UNION ALL SELECT * FROM pacc.repeticion;
            UPDATE pacc.repeticion SET importe=0.01;""")
        self.fallo(self.nueva(), 409, "ORIGEN_CONTRADICTORIO")
        db.sql("UPDATE pacc.repeticion SET importe=15.02,revision=4")
        self.fallo(self.nueva(), 409, "ORIGEN_CONTRADICTORIO")
        db.sql("UPDATE pacc.repeticion SET revision=5")

        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (accion<>'Consolidar') NOT VALID")
        self.fallo(data, 503, "AUDITORIA_NO_DISPONIBLE")
        self.assertEqual(self.consolidar(data | {"motivo": "Otro"}, 409)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(db.sql("""SELECT (SELECT count(*) FROM pacc.version_plan),
            (SELECT count(*) FROM pacc.grupo_plan),(SELECT count(*) FROM pacc.origen_plan)"""), "0|0|0")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")
        self.assertEqual(balances(db), before)
        self.interrumpir(db)
        result = self.solapar(db, data, late)
        self.assertEqual(result["estado"], "consolidado")
        self.assertEqual(self.consultar(data), result)
        self.assertEqual(self.consolidar(data), result)
        plan = result["version"]
        self.assertEqual((plan["criterios"], plan["moneda"], plan["total"]), ("DEC-09/v1", "DOP", "50.06"))
        self.assertEqual({(e["requerimiento"], e["estado"], e["revision"], e["lineas"])
                          for e in plan["exclusiones"]}, {(late, "aprobado_area", 4, 1), (draft, "borrador", 1, 0)})
        for excluded in plan["exclusiones"]:
            self.assertEqual((excluded["departamentoId"], excluded["departamento"]), (11, names[11]))
            self.assertNotIn("montoAnual", excluded)
        [duplicate] = plan["duplicados"]
        self.assertEqual((duplicate["requerimientoId"], duplicate["revision"], duplicate["trimestre"],
                          duplicate["repeticiones"]), (first, 5, 2, 1))
        self.conciliar(plan, {first, second}, 8)
        for group in plan["grupos"]:
            self.assertEqual(group["departamento"], names[group["departamentoId"]])
            self.assertEqual(group["nombreUnspsc"], "Papel")
            self.assertEqual(group["nombreUnidad"], {"RES": "Resma", "UND": "Unidad"}[group["codigoUnidad"]])
            self.assertEqual(group["nombreAuxiliar"], {"211101": "Útiles", "211102": "Otros"}[group["codigoAuxiliar"]])
            for source in group["origenes"]:
                items = {"PAPEL": ITEM["nombre"], "OTRO-UND": "Papel por unidad", "OTRO-AUX": "Papel auxiliar"}
                self.assertEqual(source["nombreInsumo"], items[source["codigoInsumo"]])
                for key in ("fuente", "proyecto"):
                    self.assertEqual(source[key] is not None, source[key + "Id"] is not None)
                    if source[key]:
                        self.assertIn(" - ", source[key])
        groups = {(g["departamentoId"], g["rubro"], g["trimestre"], g["codigoUnidad"], g["codigoAuxiliar"]):
                  (g["importe"], len(g["origenes"])) for g in plan["grupos"]}
        self.assertEqual(groups, {
            (11, "Oficina", 1, "RES", "211101"): ("7.51", 2),
            (11, "Oficina", 2, "RES", "211101"): ("15.02", 1),
            (11, "Oficina", 1, "UND", "211101"): ("2.50", 1),
            (11, "Oficina", 1, "RES", "211102"): ("2.50", 1),
            (11, "Taller", 1, "RES", "211101"): ("2.50", 1),
            (12, "Oficina", 1, "RES", "211101"): ("5.01", 1),
            (12, "Oficina", 2, "RES", "211101"): ("15.02", 1)})
        self.assertEqual(self.consolidar(data | {"revisionEsperada": 2}, 409)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.consolidar(data | {"motivo": "Otro"}, 409)["code"], "CONFLICTO_IDEMPOTENCIA")
        url = self.versions + "/" + str(plan["versionId"])
        # La fecha y la última revisión del artículo no sustituyen el nombre de la revisión de origen.
        self.request(ADMIN, 200, ITEMS + "/PAPEL", "PUT",
                     operation(ITEM, revisionEsperada=1, nombre="Otra resma", vigenteDesde="2099-01-01"))
        self.assertEqual(self.request(ADMIN, 200, url), plan)
        self.request(ADMIN, 404, foreign + "/versiones/" + str(plan["versionId"]))
        self.request(ADMIN, 404, foreign + "/consolidaciones/" + data["referenciaOperacion"])
        self.request(B, 403, url)
        db.sql("""SET pacc.tenant_id='202'; SET pacc.ip='127.0.0.1'; SET pacc.correlacion='prueba-202';
            SELECT pacc.asignar_permisos(202,usuario_id,'ensayo-202',revision,'auditor',ARRAY['planes.consultar'])
            FROM pacc.usuario WHERE tenant_id=202 AND cuenta='planificador-b'""")
        self.assertIn("planes.consultar", self.request(B, 200, "/api/v1/sesion")["permisos"])
        self.request(B, 404, url)
        self.perfil(OTRO, "autoridad")
        self.assertEqual(self.request(OTRO, 200, url), plan)
        self.request(OTRO, 403, self.lotes, "POST", self.nueva())
        self.request(OTRO, 403, self.lotes + "/" + data["referenciaOperacion"])
        self.perfil(OTRO, "planificador")
        self.request(OTRO, 403, url)
        self.assertEqual(db.sql("""SET pacc.tenant_id='202'; SELECT (SELECT count(*) FROM pacc.version_plan),
            (SELECT count(*) FROM pacc.consolidacion),(SELECT count(*) FROM pacc.procedencia_plan)""", "pacc_app"),
            "0|0|0")
        db.sql("TRUNCATE pacc.repeticion")
        after = balances(db)
        another = self.nueva(motivo="  " + "📦" * 1000 + "  ")
        with ThreadPoolExecutor(2) as pool:
            newer, repeated = pool.map(self.consolidar, [another, another])
        self.assertEqual(newer, repeated)
        recent = newer["version"]
        self.assertNotEqual(recent["versionId"], plan["versionId"])
        self.assertLess(plan["corte"], recent["corte"])
        self.assertEqual(recent["total"], "70.09")
        self.assertEqual(recent["duplicados"], [])
        self.conciliar(recent, {first, second, late}, 10)
        self.assertEqual(self.request(ADMIN, 200, url), plan)
        self.assertEqual(self.consolidar(data), result)
        self.assertEqual(db.sql("""SELECT string_agg(length(motivo)::text,',' ORDER BY version_id)
            FROM pacc.version_plan WHERE tenant_id=101"""), "501,1000")
        self.assertEqual(db.sql("""SELECT (SELECT count(*) FROM pacc.version_plan),
            (SELECT count(*) FROM pacc.grupo_plan),(SELECT count(*) FROM pacc.origen_plan),
            (SELECT count(*) FROM pacc.evento_auditoria a JOIN pacc.version_plan v
             ON a.tenant_id=v.tenant_id AND a.clave=v.version_id::text AND a.sujeto=v.sujeto
             WHERE a.entidad='version_plan' AND a.accion='Consolidar' AND a.revision=1
             AND a.posterior->>'motivo'=v.motivo
             AND a.posterior->>'referenciaOperacion'=v.operacion::text
             AND (a.posterior->>'total')::numeric=v.total)"""), "2|14|18|2")
        self.assertEqual(balances(db), after)
        self.request(ADMIN, 200, self.periodo + "/estado", "PUT", {"accion": "suspender", "motivo": "Revisión institucional", "revisionEsperada": 1})
        self.fallo(self.nueva(2), 409, "PERIODO_NO_DISPONIBLE")
        self.fallo(self.nueva(1), 409, "REVISION_OBSOLETA")
        self.assertEqual(self.consolidar(data), result)
        # El último día ya pasó. La consulta y la consolidación siguen disponibles.
        db.sql(f"""UPDATE pacc.periodo SET estado='abierto',revision=3,desde='2000-01-01',hasta='2000-12-31'
                   WHERE tenant_id=101 AND periodo_id={self.draft['periodoId']}""")
        self.assertEqual(self.request(ADMIN, 200, preview)["estadoPeriodo"], "cerrado")
        closed = self.consolidar(self.nueva(3))["version"]
        self.assertEqual((closed["total"], closed["grupos"]), (recent["total"], recent["grupos"]))

    def fallo(self, data, status, code):
        self.assertEqual(self.consolidar(data, status)["code"], code)
        result = self.consultar(data)
        self.assertEqual((result["estado"], result["codigoError"], result["version"]), ("fallido", code, None))

    def conciliar(self, plan, expected, size):
        self.assertEqual(sum(Decimal(g["importe"]) for g in plan["grupos"]), Decimal(plan["total"]))
        origins = set()
        for g in plan["grupos"]:
            self.assertEqual((g["moneda"], g["codigoUnspsc"]), ("DOP", "14111507"))
            self.assertEqual(sum(Decimal(o["importe"]) for o in g["origenes"]), Decimal(g["importe"]))
            for o in g["origenes"]:
                self.assertEqual((o["revision"], o["trimestre"]), (5, g["trimestre"]))
                self.assertEqual((o["proyectoId"], o["fuenteId"]),
                                 (self.draft["proyectoId"], self.draft["fuenteId"]))
                key = o["requerimientoId"], o["lineaId"], o["trimestre"]
                self.assertNotIn(key, origins)
                origins.add(key)
        self.assertEqual(len(origins), size)
        self.assertEqual({r for r, _, _ in origins}, expected)

    def interrumpir(self, db):
        # Desconexión antes del commit, simulada con ROLLBACK entre la función de negocio y el commit.
        actor = self.request(ADMIN, 200, "/api/v1/sesion")["sujeto"]
        data = self.nueva()
        op = data["referenciaOperacion"]
        db.sql(CONTEXT + f"""
            SELECT pacc.iniciar_consolidacion(101,'{actor}',{data["ejercicioId"]},{self.draft["periodoId"]},
                1,'{op}',NULL);
            BEGIN;
            SELECT pacc.consolidar(101,'{actor}','{op}');
            DO $$ BEGIN
                IF (SELECT count(*) FROM pacc.version_plan)<>1 THEN RAISE EXCEPTION 'Falta el corte'; END IF;
            END $$;
            ROLLBACK;""", "pacc_app")
        pending = self.consultar(data)
        self.assertEqual((pending["estado"], pending["version"]), ("sin_confirmar", None))
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.version_plan"), "0")

    def solapar(self, db, data, late):
        # Bloquear el alta de la versión hasta que la tercera aprobación espere a la misma fila de periodo.
        db.sql("""CREATE FUNCTION pacc.pausar_corte() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                PERFORM pg_advisory_xact_lock(2705,1);
                RETURN NEW;
            END $$;
            CREATE TRIGGER pausa BEFORE INSERT ON pacc.version_plan FOR EACH ROW EXECUTE FUNCTION pacc.pausar_corte();""")
        barrier = """BEGIN;
            SELECT pg_advisory_xact_lock(2705,1);
            DO $$
            DECLARE hasta timestamptz := clock_timestamp()+interval '8 seconds';
            BEGIN
                LOOP
                    PERFORM pg_stat_clear_snapshot();
                    EXIT WHEN EXISTS (
                        SELECT FROM pg_stat_activity a JOIN pg_stat_activity c ON c.pid=ANY(pg_blocking_pids(a.pid))
                        WHERE a.usename='pacc_app' AND a.query LIKE '%pacc.aprobar_presupuesto%'
                          AND c.usename='pacc_app' AND c.query LIKE '%pacc.consolidar(%'
                          AND c.wait_event_type='Lock');
                    IF clock_timestamp()>hasta THEN RAISE EXCEPTION 'Faltó el solapamiento'; END IF;
                    PERFORM pg_sleep(0.02);
                END LOOP;
            END $$;
            COMMIT;"""
        with ThreadPoolExecutor(3) as pool:
            lock = pool.submit(db.sql, barrier, "postgres")
            deadline = time.monotonic() + 6

            def esperar(granted):
                while db.sql(f"""SELECT EXISTS (SELECT FROM pg_locks WHERE locktype='advisory'
                        AND classid=2705 AND objid=1 AND granted={granted})""") != "t":
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.03)

            esperar(True)
            result = pool.submit(self.consolidar, data)
            esperar(False)
            self.assertEqual(self.consultar(data)["estado"], "en_proceso")
            self.assertEqual(db.sql("SELECT count(*) FROM pacc.version_plan"), "0")
            last = pool.submit(self.aprobar_presupuesto, late)
            lock.result()
            self.assertEqual(last.result()["estado"], "aprobado_presupuesto")
            return result.result()


if __name__ == "__main__":
    unittest.main(verbosity=2)

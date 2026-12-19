"""BE-05-03 · ESC-029. Historial, composición, recuperación y referencias inmutables."""
from concurrent.futures import ThreadPoolExecutor
import json
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request

from escenario_aprobacion import A, ADMIN, B, OTRO
from escenario_consolidacion import EscenarioConsolidacion
from test_cabeceras import operation
from test_envio import CONTEXT, balances
from test_oidc import dev

PERIODS = "/api/v1/planes/periodos"


class Versiones(EscenarioConsolidacion):
    def test_versiones(self):
        self.ejecutar("029_recuperacion", self.check_flow)

    def check_flow(self, db):
        self.assertEqual(self.request(ADMIN, 200, PERIODS), [])
        self.assertEqual(self.history()["versiones"], [])
        self.request(A, 403, PERIODS)
        self.request(A, 403, self.versions)
        failed = self.nueva()
        self.consolidar(failed, 409)
        self.aprobar_dos()
        self.historico(db, self.draft["periodoId"], "HIST", 1)
        before = balances(db)
        # Duplicado técnico registrado por 027. La recuperación conserva la incidencia histórica.
        db.sql("""ALTER VIEW pacc.entradas_consolidacion RENAME TO original;
            CREATE VIEW pacc.entradas_consolidacion WITH (security_invoker=true) AS
                SELECT * FROM pacc.original UNION ALL
                SELECT * FROM pacc.original WHERE requerimiento_id='HIST' AND rubro='A-Cantidad';""")
        first = self.consolidar(self.nueva())["version"]
        v1 = first["versionId"]
        self.assertEqual((first["total"], len(first["duplicados"])), ("69.06", 1))
        [period] = self.request(ADMIN, 200, PERIODS)
        self.assertEqual((period["periodoId"], period["ejercicioId"], period["moneda"]),
                         (self.draft["periodoId"], self.draft["ejercicioId"], "DOP"))
        [entry] = self.history()["versiones"]
        self.assertEqual((entry["versionId"], entry["estado"], entry["revision"],
                          entry["actual"], entry["publicadaVigente"]), (v1, "consolidado", 1, True, False))
        self.publicar_ensayo(db, v1)
        [published] = self.history()["versiones"]
        self.assertEqual((published["estado"], published["revision"], published["publicadaVigente"]),
                         ("publicado", 3, True))
        links = self.links(db)
        self.assertEqual(len(links.splitlines()), 2)
        self.historico(db, self.draft["periodoId"], "HIST", 2)
        second = self.consolidar(self.nueva())["version"]
        v2 = second["versionId"]
        self.assertEqual(second["total"], "70.06")
        [current, historical] = self.history()["versiones"]
        self.assertEqual((current["versionId"], current["actual"], current["publicadaVigente"]), (v2, True, False))
        self.assertEqual(historical, published | {"actual": False})
        self.compare(v1, v2)
        source = self.versions + f"/{v1}/recuperar"
        data = operation({"versionActualId": v2, "revisionEsperada": 1, "revisionPeriodo": 1,
                          "motivo": "  Recuperar el corte histórico  "})
        receipt = self.versions + "/recuperaciones/" + data["referenciaOperacion"]
        self.probar_ambitos(db, source, data, v1, v2)
        self.request(ADMIN, 404, receipt)
        self.request(ADMIN, 400, source, "POST", data | {"tenantId": 101})
        for reason in (None, " \t ", "📦" * 1001, "X\0Y"):
            self.assertIn("motivo", self.request(ADMIN, 422, source, "POST", data | {"motivo": reason})["errors"])
        for patch in ({"versionActualId": v1}, {"revisionEsperada": 2}, {"revisionPeriodo": 2}):
            self.assertEqual(self.request(ADMIN, 409, source, "POST", data | patch)["code"], "REVISION_OBSOLETA")
        for op in (first["referenciaOperacion"], failed["referenciaOperacion"]):
            self.assertEqual(self.request(ADMIN, 409, source, "POST", data | {"referenciaOperacion": op})["code"],
                             "CONFLICTO_IDEMPOTENCIA")
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (accion<>'Recuperar') NOT VALID")
        self.assertEqual(self.request(ADMIN, 503, source, "POST", data)["code"], "AUDITORIA_NO_DISPONIBLE")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")
        self.request(ADMIN, 404, receipt)
        self.assertEqual(self.history()["versiones"], [current, historical])
        self.assertEqual(self.links(db), links)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.recuperacion_plan"), "0")

        # Dos envíos de la misma intención. Una única candidata y un evento.
        (status, saved), (again, retry) = self.compete(db, source, data, data)
        self.assertEqual((status, again), (200, 200))
        self.assertEqual(saved, retry)
        v3 = saved["versionId"]
        self.assertGreater(v3, v2)
        self.assertEqual(saved, first | {"versionId": v3, "recuperadaDe": v1, "creada": saved["creada"],
                                         "referenciaOperacion": data["referenciaOperacion"]})
        self.assertEqual(self.request(ADMIN, 200, receipt), saved)
        self.assertEqual(self.request(ADMIN, 200, self.versions + "/" + str(v1)), first)
        self.assertEqual(self.request(ADMIN, 200, self.versions + "/" + str(v2)), second)
        same = self.request(ADMIN, 200, self.versions + f"/{v1}/comparar/{v3}")
        self.assertEqual((same["grupos"], same["origenes"], same["cambioCriterios"]), ([], [], False))
        [candidate, older, original] = self.history()["versiones"]
        self.assertEqual(older, current | {"actual": False})
        self.assertEqual(original, historical)
        self.assertEqual((candidate["versionId"], candidate["estado"], candidate["revision"],
                          candidate["publicadaVigente"], candidate["actual"]), (v3, "consolidado", 1, False, True))
        for patch in ({"motivo": "Otro"}, {"versionActualId": v3}, {"revisionEsperada": 2}, {"revisionPeriodo": 3}):
            self.assertEqual(self.request(ADMIN, 409, source, "POST", data | patch)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.request(ADMIN, 409, self.versions + f"/{v2}/recuperar", "POST", data)["code"],
                         "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(self.consolidar(self.nueva() | {"referenciaOperacion": data["referenciaOperacion"]},
                                         409)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(db.sql(f"""SELECT count(*) FROM pacc.recuperacion_plan r JOIN pacc.evento_auditoria a
            ON a.tenant_id=r.tenant_id AND a.clave=r.version_id::text
            WHERE r.version_id={v3} AND r.version_anterior={v2} AND r.revision_anterior=1
              AND a.entidad='version_plan' AND a.accion='Recuperar' AND a.sujeto='{candidate["sujeto"]}'
              AND a.revision=1 AND a.posterior->>'estado'='consolidado'
              AND a.posterior->>'motivo'='Recuperar el corte histórico' AND a.posterior->>'recuperadaDe'='{v1}'
              AND a.posterior->>'referenciaOperacion'='{data["referenciaOperacion"]}'"""), "1")
        self.assertEqual(db.sql("SET pacc.tenant_id='202'; SELECT count(*) FROM pacc.recuperacion_plan",
                                "pacc_app"), "0")
        self.assertEqual(self.links(db), links)

        # Dos UUID distintos sobre la misma versión vigente no pueden reemplazarse mutuamente.
        latest = self.versions + f"/{v3}/recuperar"
        (status, fourth), (conflict, error) = self.compete(
            db, latest, operation(data, versionActualId=v3), operation(data, versionActualId=v3))
        self.assertEqual((status, conflict, error["code"]), (200, 409, "REVISION_OBSOLETA"))
        self.assertEqual((fourth["recuperadaDe"], fourth["duplicados"]), (v3, first["duplicados"]))
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE accion='Recuperar'"), "2")
        self.request(ADMIN, 200, self.periodo + "/estado", "PUT", {"accion": "suspender", "revisionEsperada": 1})
        pending = operation(data, versionActualId=fourth["versionId"], revisionPeriodo=2)
        self.assertEqual(self.request(ADMIN, 409, source, "POST", pending)["code"], "PERIODO_NO_DISPONIBLE")
        self.assertEqual(self.request(ADMIN, 200, source, "POST", data), saved)
        self.assertEqual(self.request(ADMIN, 200, receipt), saved)
        self.assertEqual(self.links(db), links)
        self.assertEqual(balances(db), before)
        self.assertEqual(len(self.history()["versiones"]), 4)

    def history(self):
        return self.request(ADMIN, 200, self.versions)

    def compare(self, v1, v2):
        result = self.request(ADMIN, 200, self.versions + f"/{v1}/comparar/{v2}")
        self.assertEqual((result["antes"]["total"], result["despues"]["total"]), ("69.06", "70.06"))
        groups = {d["clave"]["rubro"]: (d["tipo"], d["importeAnterior"], d["importePosterior"])
                  for d in result["grupos"]}
        self.assertEqual(groups, {"A-Cantidad": ("cambio", "10.00", "10.00"),
                                  "B-Grupo": ("baja", "3.00", None), "C-Grupo": ("alta", None, "3.00"),
                                  "D-Composicion": ("cambio", "4.00", "4.00"), "E-Monto": ("cambio", "2.00", "3.00")})
        self.assertTrue(all(d["cambioProcedencia"] for d in result["grupos"]))
        changes = {int((x["antes"] or x["despues"])["lineaId"][-1]): x for x in result["origenes"]}
        self.assertEqual({k: v["tipo"] for k, v in changes.items()},
                         {1: "cambio", 2: "cambio", 3: "baja", 4: "alta", 5: "cambio"})
        self.assertEqual((changes[1]["antes"]["cantidad"], changes[1]["despues"]["cantidad"]), ("1", "2"))
        self.assertEqual((changes[1]["antes"]["revision"], changes[1]["despues"]["revision"]), (1, 2))
        self.assertTrue(changes[2]["cambioClave"])
        self.assertFalse(changes[1]["cambioClave"])

    def probar_ambitos(self, db, source, data, v1, v2):
        self.perfil(OTRO, "autoridad")
        [period] = self.request(OTRO, 200, PERIODS)
        self.assertEqual(period["periodoId"], self.draft["periodoId"])
        self.assertEqual(self.request(OTRO, 200, self.versions), self.history())
        self.request(OTRO, 200, self.versions + f"/{v1}/comparar/{v2}")
        self.request(OTRO, 403, source, "POST", data)
        self.perfil(OTRO, "planificador")
        self.request(OTRO, 403, self.versions)
        db.sql(CONTEXT.replace("'101'", "'202'") + """
            SELECT pacc.asignar_permisos(202,usuario_id,'admin-b',revision,'auditor',ARRAY['planes.consultar'])
            FROM pacc.usuario WHERE tenant_id=202 AND cuenta='planificador-b'""")
        self.assertEqual(self.request(B, 200, PERIODS), [])
        self.request(B, 404, self.versions)
        self.request(B, 404, self.versions + f"/{v1}/comparar/{v2}")
        self.request(B, 403, source, "POST", data)
        other = int(db.sql(f"""INSERT INTO pacc.periodo(tenant_id,ejercicio_id,desde,hasta,estado)
            SELECT tenant_id,ejercicio_id,desde,hasta-1,'abierto' FROM pacc.periodo
            WHERE tenant_id=101 AND periodo_id={self.draft['periodoId']} RETURNING periodo_id"""))
        self.historico(db, other, "OTRO", 1)
        foreign = f"/api/v1/periodos/{other}/consolidaciones"
        another = self.request(ADMIN, 200, foreign, "POST", self.nueva())["version"]["versionId"]
        self.request(ADMIN, 404, self.versions + f"/{v1}/comparar/{another}")
        self.request(ADMIN, 404, self.versions + f"/{another}/recuperar", "POST", data)

    def historico(self, db, period, key, rev):
        # Simular ajustes históricos ya autorizados sin habilitar cambios tras la reserva en la API.
        year = self.draft["ejercicioId"]
        header = f"""INSERT INTO pacc.requerimiento(tenant_id,ejercicio_id,requerimiento_id,periodo_id,
            departamento_id,creador) VALUES (101,{year},'{key}',{period},11,'histórico');""" if rev == 1 else ""
        db.sql(f"""BEGIN;
            {header}
            INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,
                numero_lineas,estado,sujeto) VALUES (101,{year},'{key}',{rev},4,'aprobado_presupuesto','histórico');
            INSERT INTO pacc.linea_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,linea_id,
                codigo_insumo,revision_insumo,rubro,precio_unitario,cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4)
            SELECT 101,{year},'{key}',{rev},('00000000-0000-4000-8000-00000000000'||n)::uuid,
                'PAPEL',1,rubro,precio,cantidad,0,0,0 FROM (VALUES
                (1,'A-Cantidad',{10 // rev},{rev}),(2,'{"B" if rev == 1 else "C"}-Grupo',3,1),
                ({rev + 2},'D-Composicion',4,1),(5,'E-Monto',{1 + rev},1)) d(n,rubro,precio,cantidad);
            COMMIT;""")

    def publicar_ensayo(self, db, version):
        # FK de publicación vigente y expediente de compra de ensayo, previos a BE-05-04 y BE-06-02.
        db.sql(f"""CREATE TABLE pacc.publicacion_ensayo (
                tenant_id bigint, version_id bigint, PRIMARY KEY(tenant_id,version_id),
                FOREIGN KEY (tenant_id,version_id) REFERENCES pacc.version_plan);
            CREATE TABLE pacc.expediente_ensayo (
                tenant_id bigint,version_id bigint,grupo_id bigint,proceso text,expediente text,
                FOREIGN KEY (tenant_id,version_id,grupo_id) REFERENCES pacc.grupo_plan,
                FOREIGN KEY (tenant_id,version_id) REFERENCES pacc.publicacion_ensayo);
            INSERT INTO pacc.publicacion_ensayo VALUES (101,{version});
            INSERT INTO pacc.expediente_ensayo SELECT tenant_id,version_id,grupo_id,'P1','E1'
            FROM pacc.grupo_plan WHERE tenant_id=101 AND version_id={version} AND departamento_id=11
                AND rubro='Oficina' AND codigo_unidad='RES' AND codigo_auxiliar='211101' AND trimestre=1;
            ALTER TABLE pacc.publicacion_ensayo ENABLE ROW LEVEL SECURITY;
            CREATE POLICY ambito ON pacc.publicacion_ensayo FOR SELECT TO pacc_app
                USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
            GRANT SELECT ON pacc.publicacion_ensayo TO pacc_app;
            CREATE OR REPLACE VIEW pacc.estado_version WITH (security_invoker=true) AS
                SELECT tenant_id,ejercicio_id,periodo_id,version_id,
                    CASE WHEN s.version_id IS NULL THEN 'consolidado' ELSE 'publicado' END AS estado,
                    CASE WHEN s.version_id IS NULL THEN 1 ELSE 3 END::bigint AS revision,
                    s.version_id IS NOT NULL AS publicada_vigente
                FROM pacc.version_plan v LEFT JOIN pacc.publicacion_ensayo s USING (tenant_id,version_id);""")

    @staticmethod
    def links(db):
        return db.sql("""SELECT s.version_id,c.proceso,c.expediente,c.grupo_id,o.requerimiento_id,o.linea_id,
            o.revision,o.trimestre,o.importe FROM pacc.publicacion_ensayo s
            JOIN pacc.expediente_ensayo c USING (tenant_id,version_id)
            JOIN pacc.origen_plan o USING (tenant_id,version_id,grupo_id) ORDER BY o.linea_id""")

    def compete(self, db, path, first, second):
        barrier = f"""BEGIN;
            SELECT FROM pacc.periodo WHERE tenant_id=101 AND periodo_id={self.draft["periodoId"]} FOR UPDATE;
            SELECT pg_advisory_xact_lock(2905,3);
            DO $$
            DECLARE hasta timestamptz := clock_timestamp()+interval '7 seconds';
            BEGIN
                LOOP
                    PERFORM pg_stat_clear_snapshot();
                    EXIT WHEN (SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()
                        AND usename='pacc_app' AND wait_event_type='Lock'
                        AND query LIKE '%pacc.recuperar_plan(%')=2;
                    IF clock_timestamp()>hasta THEN RAISE EXCEPTION 'Faltó el solapamiento'; END IF;
                    PERFORM pg_sleep(0.02);
                END LOOP;
            END $$;
            COMMIT;"""

        def post(data):
            req = Request(self.base + path, method="POST", headers={
                "Authorization": "Bearer " + self.tokens[ADMIN], "Content-Type": "application/json"
            }, data=json.dumps(data).encode())
            try:
                response = dev.HTTP.open(req, timeout=12)
            except HTTPError as error:
                response = error
            with response:
                return response.status, json.load(response)

        with ThreadPoolExecutor(3) as pool:
            lock = pool.submit(db.sql, barrier, "postgres")
            deadline = time.monotonic() + 5
            while db.sql("""SELECT EXISTS (SELECT FROM pg_locks WHERE locktype='advisory'
                    AND classid=2905 AND objid=3 AND granted)""") != "t":
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.03)
            results = sorted(pool.map(post, [first, second]), key=lambda item: item[0])
            lock.result()
            return results


if __name__ == "__main__":
    unittest.main(verbosity=2)

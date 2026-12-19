"""Flujo interno de aprobación y publicación sobre un corte sintético con dos departamentos."""
from concurrent.futures import ThreadPoolExecutor
import json
import time
from urllib.error import HTTPError
from urllib.request import Request

from escenario_aprobacion import ADMIN, OTRO
from escenario_consolidacion import EscenarioConsolidacion
from test_cabeceras import operation
from test_oidc import dev


def aprobar(motivo=None):
    return operation({"accion": "AprobarVersion", "revisionEsperada": 1, "motivo": motivo})


def publicar(motivo=None):
    return operation({"accion": "Publicar", "revisionEsperada": 2, "motivo": motivo})


class EscenarioPublicacion(EscenarioConsolidacion):
    def acciones(self, version):
        return f"{self.versions}/{version}/acciones"

    def publicada(self, status=200, actor=ADMIN):
        return self.request(actor, status, self.versions + "/publicada")

    def decidir(self, version, data, status=200, actor=OTRO):
        return self.request(actor, status, self.acciones(version), "POST", data)

    def publicar_version(self, version):
        self.decidir(version, aprobar())
        result = self.decidir(version, publicar())
        current = self.publicada()
        self.assertEqual((current["versionId"], current["revision"], current["referenciaOperacion"]),
                         (version, 3, result["referenciaOperacion"]))
        return current

    def publicar_dos(self):
        self.aprobar_dos()
        version = self.consolidar(self.nueva())["version"]
        self.perfil(OTRO, "autoridad")
        return version, self.publicar_version(version["versionId"])

    @staticmethod
    def vincular_compra(db, version):
        # Un expediente sintético conserva las claves de la publicación y su grupo original.
        db.sql(f"""CREATE TABLE pacc.expediente_ensayo (
                tenant_id bigint,version_id bigint,grupo_id bigint,proceso text,expediente text,
                revision bigint NOT NULL CHECK (revision=3),
                FOREIGN KEY (tenant_id,version_id,grupo_id) REFERENCES pacc.grupo_plan,
                FOREIGN KEY (tenant_id,version_id,revision) REFERENCES pacc.decision_plan);
            INSERT INTO pacc.expediente_ensayo SELECT tenant_id,version_id,grupo_id,'P1','E1',3
            FROM pacc.grupo_plan WHERE tenant_id=101 AND version_id={version} AND departamento_id=11
                AND rubro='Oficina' AND codigo_unidad='RES' AND codigo_auxiliar='211101' AND trimestre=1;""")

    @staticmethod
    def links(db):
        return db.sql("""SELECT c.version_id,c.proceso,c.expediente,c.grupo_id,o.requerimiento_id,o.linea_id,
            o.revision,o.trimestre,o.importe FROM pacc.expediente_ensayo c
            JOIN pacc.origen_plan o USING (tenant_id,version_id,grupo_id) ORDER BY o.linea_id""")

    def compete(self, db, path, first, second, actor=ADMIN, before_release=""):
        function = 'recuperar_plan' if actor == ADMIN else 'decidir_plan'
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
                        AND query LIKE '%pacc.{function}(%')=2;
                    IF clock_timestamp()>hasta THEN RAISE EXCEPTION 'Faltó el solapamiento'; END IF;
                    PERFORM pg_sleep(0.02);
                END LOOP;
            END $$;
            {before_release}
            COMMIT;"""

        def post(data):
            req = Request(self.base + path, method="POST", headers={
                "Authorization": "Bearer " + self.tokens[actor], "Content-Type": "application/json"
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

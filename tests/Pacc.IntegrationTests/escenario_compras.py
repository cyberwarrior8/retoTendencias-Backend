"""BE-06-02. Compradores institucionales y publicaciones de ensayo sobre dos departamentos."""
from concurrent.futures import ThreadPoolExecutor
import json
import time
from urllib.error import HTTPError
from urllib.request import Request
from uuid import uuid4

from escenario_aprobacion import B
from escenario_publicacion import EscenarioPublicacion
from test_cabeceras import operation
from test_envio import CONTEXT
from test_oidc import dev

COMPRAS = "compras-a"
SEGUNDO = "segundo-compras-a"
MODALIDADES = "/api/v1/compras/modalidades"
LINEAS = "/api/v1/compras/lineas"
PROCESOS = "/api/v1/compras/procesos"
OPERACIONES = "/api/v1/compras/operaciones"


def compra(linea, modalidad="DEMO-A", **patch):
    return operation({"versionId": linea["versionId"], "grupoId": linea["grupoId"],
                      "revisionEsperada": linea["revisionPublicada"], "modalidad": modalidad}, **patch)


class EscenarioCompras(EscenarioPublicacion):
    accounts = EscenarioPublicacion.accounts | {COMPRAS: COMPRAS, SEGUNDO: SEGUNDO}

    def configure(self, realm, passwords):
        super().configure(realm, passwords)
        realm["accessTokenLifespan"] = 420
        for name in (COMPRAS, SEGUNDO):
            subject = str(uuid4())
            self.subjects[name] = subject
            realm["users"].append({
                "id": subject, "username": name, "enabled": True, "emailVerified": True,
                "firstName": "Compras", "lastName": "Demo", "email": name + "@example.invalid",
                "credentials": [{"type": "password", "temporary": False, "value": passwords[name]}],
            })

    def prepare(self, db, issuer):
        super().prepare(db, issuer)
        self.assertTrue({"compras.consultar", "compras.iniciar"}.issubset(self.grants["compras"]))
        for name in (COMPRAS, SEGUNDO):
            uid = db.sql(CONTEXT + f"""
                INSERT INTO pacc.usuario(tenant_id,nombre,correo,departamento_id,emisor,cuenta,
                    sujeto,estado,resultado,actor)
                VALUES (101,'Z {name}','{name}@example.invalid',11,'{issuer}','{name}',
                    '{self.subjects[name]}','activo','ALTA_DEMO','demo') RETURNING usuario_id""")
            self.users[name] = int(uid)
            self.perfil(name, "compras")
        db.sql(CONTEXT.replace("'101'", "'202'") + """
            SELECT pacc.asignar_permisos(202,usuario_id,'admin-b',revision,'compras',
                ARRAY['compras.consultar','compras.iniciar'])
            FROM pacc.usuario WHERE tenant_id=202 AND cuenta='planificador-b'""")
        for actor in (COMPRAS, SEGUNDO, B):
            session = self.request(actor, 200, "/api/v1/sesion")
            self.assertEqual((session["rol"], session["departamentoId"]), ("compras", None))
            self.assertEqual(session["tenantId"], 202 if actor == B else 101)

    def lineas(self, actor=COMPRAS):
        return self.request(actor, 200, LINEAS)

    def iniciar(self, data, status=200, actor=COMPRAS):
        return self.request(actor, status, PROCESOS, "POST", data)

    def recibo(self, data, status=200, actor=COMPRAS):
        return self.request(actor, status, OPERACIONES + "/" + data["referenciaOperacion"])

    def proceso(self, result, status=200, actor=COMPRAS):
        return self.request(actor, status, PROCESOS + "/" + str(result["procesoId"]))

    @staticmethod
    def oficina(rows, departamento=11, trimestre=1):
        [line] = [r for r in rows if (r["departamentoId"], r["trimestre"], r["rubro"],
                                      r["codigoUnidad"], r["codigoAuxiliar"]) ==
                                     (departamento, trimestre, "Oficina", "RES", "211101")]
        return line

    def solapar(self, db, first, second, actor=COMPRAS, antes_de_liberar="", *, solicitud_de=None, ejecucion_de=None):
        # El primer POST espera por la fila. El segundo puede esperar por la referencia o por la misma fila.
        if ejecucion_de is not None:
            row = f"solicitud_compra WHERE tenant_id=101 AND solicitud_id={ejecucion_de}"
            path, function = f"/api/v1/compras/solicitudes/{ejecucion_de}/ejecucion", "documentar_ejecucion"
        elif solicitud_de is None:
            row = f"periodo WHERE tenant_id=101 AND periodo_id={self.draft['periodoId']}"
            path, function = PROCESOS, "iniciar_compra"
        else:
            row = f"proceso_compra WHERE tenant_id=101 AND proceso_id={solicitud_de}"
            path, function = f"{PROCESOS}/{solicitud_de}/solicitud", "generar_solicitud"
        barrier = f"""BEGIN;
            SELECT FROM pacc.{row} FOR UPDATE;
            SELECT pg_advisory_xact_lock(3106,2);
            DO $$
            DECLARE hasta timestamptz := clock_timestamp()+interval '7 seconds';
            BEGIN
                LOOP
                    PERFORM pg_stat_clear_snapshot();
                    EXIT WHEN (SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()
                        AND usename='pacc_app' AND wait_event_type='Lock'
                        AND query LIKE '%pacc.{function}(%')=2;
                    IF clock_timestamp()>hasta THEN RAISE EXCEPTION 'Faltó el solapamiento de las compras'; END IF;
                    PERFORM pg_sleep(0.02);
                END LOOP;
            END $$;
            {antes_de_liberar}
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
                    AND classid=3106 AND objid=2 AND granted)""") != "t":
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.03)
            results = sorted(pool.map(post, [first, second]), key=lambda item: item[0])
            lock.result()
            return results

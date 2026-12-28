"""INT-02-01 · ESC-040. Contrato local y cortes sintéticos. Sin transporte a terceros."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import json
import os
import time
import unittest
from urllib.request import Request
from uuid import uuid4

from escenario_aprobacion import A, ADMIN, B, DIRECTOR, OTRO, PRESUPUESTO
from escenario_publicacion import EscenarioPublicacion, aprobar
from test_cabeceras import operation
from test_envio import CONTEXT, balances
from test_lineas import PAPER
from test_oidc import ROOT, dev

FORMAT = "PACC-DGCP-ENSAYO-V1"
SAMPLES = ROOT / "tests/Fixtures/dgcp"


def intent(**patch):
    return operation({"revisionEsperada": 3, "formato": FORMAT}, **patch)


def without_code(document):
    invalid = deepcopy(document)
    del invalid["origenes"][0]["codigoInsumo"]
    return invalid


def check_totals(case, document):
    rows = document["origenes"]
    case.assertEqual((len(rows), len({r["grupoId"] for r in rows})), (8, 7))
    case.assertEqual({r["departamentoId"] for r in rows}, {"11", "12"})
    case.assertEqual(len({(r["requerimientoId"], r["lineaId"], r["trimestre"]) for r in rows}), 8)
    for row in rows:
        amount = Decimal(row["cantidad"]) * Decimal(row["precioUnitario"])
        case.assertEqual(str(amount.quantize(Decimal("0.01"), ROUND_HALF_UP)), row["importe"])
    case.assertEqual(str(sum(Decimal(r["importe"]) for r in rows)), document["cabecera"]["total"])
    case.assertEqual(document["cabecera"]["total"], "50.06")


class Dgcp(EscenarioPublicacion):
    accounts = EscenarioPublicacion.accounts | {"plataforma": "PLATFORM"}

    def test_muestras(self):
        def read(name):
            return json.loads((SAMPLES / name).read_text(encoding="utf8"))
        valid = read("valido.json")
        check_totals(self, valid)
        self.assertEqual(valid["cabecera"]["formato"], FORMAT)
        self.assertEqual(read("sin-codigo.json"), without_code(valid))
        self.assertEqual(read("validacion.json"), {
            "valido.json": {"valido": True, "error": None},
            "sin-codigo.json": {"valido": False, "error": {
                "codigo": "CAMPO_REQUERIDO", "campo": "origenes[0].codigoInsumo"}}})

    def test_dgcp(self):
        self.ejecutar("032_dgcp", self.check_flow)

    def check_flow(self, db):
        first, original = self.publicar_dos()
        v1 = first["versionId"]
        path = self.versions + f"/{v1}/dgcp"
        data = intent()
        receipt = path + "/" + data["referenciaOperacion"]
        for actor in (A, B, DIRECTOR, PRESUPUESTO, OTRO, "plataforma"):
            self.request(actor, 403, path, "POST", data)
            self.request(actor, 403, path + "/validar", "POST", {})
        self.request(ADMIN, 404, self.versions + "/999999/dgcp", "POST", data)
        self.request(ADMIN, 400, path, "POST", data | {"tenantId": 202})
        for bad in (intent(formato=" "), intent(revisionEsperada=2), data | {"referenciaOperacion": "00000000-0000-0000-0000-000000000000"}):
            self.request(ADMIN, 422, path, "POST", bad)

        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (accion<>'GenerarDgcp') NOT VALID")
        self.assertEqual(self.request(ADMIN, 503, path, "POST", data)["code"], "AUDITORIA_NO_DISPONIBLE")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")
        self.request(ADMIN, 404, receipt)
        self.assertEqual(self.publicada(), original)

        with ThreadPoolExecutor(2) as pool:
            ok, again = pool.map(lambda cmd: self.request(ADMIN, 200, path, "POST", cmd), [data, data])
        self.assertEqual(ok, again)
        self.assertEqual(self.request(ADMIN, 200, receipt), ok)
        self.assertEqual((ok["estado"], ok["canal"], ok["formato"], ok["filas"], ok["error"]),
                         ("preparado", "simulador_local", FORMAT, 8, None))
        self.assertEqual((ok["referenciaPublicacion"], ok["publicado"], ok["revisionPublicacion"]),
                         (original["referenciaOperacion"], original["instante"], 3))
        for key in ("tenantId", "ejercicioId", "periodoId", "versionId", "corte", "total", "moneda"):
            self.assertEqual(ok[key], original[key])
        self.assertEqual(self.request(ADMIN, 409, path, "POST", data | {"formato": "V0"})["code"],
                         "CONFLICTO_IDEMPOTENCIA")
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.generacion_dgcp;"
                                "SELECT count(*) FROM pacc.evento_auditoria WHERE accion='GenerarDgcp'"), "1\n1")
        self.assertEqual(db.sql("SET pacc.tenant_id='202'; SELECT count(*) FROM pacc.generacion_dgcp", "pacc_app"), "0")
        for actor in (B, OTRO, "plataforma"):
            self.request(actor, 403, receipt)
            self.request(actor, 403, receipt + "/archivo")
        self.assertEqual(db.sql("""SELECT has_table_privilege('pacc_app','pacc.generacion_dgcp',
            'INSERT,UPDATE,DELETE,TRUNCATE')"""), "f")
        raw = self.download(receipt)
        sample = json.loads(raw)
        self.check_mapping(path, sample, first, original)
        self.check_invalid_generation(db, path)
        self.assertEqual(self.publicada(), original)
        self.assertEqual(self.request(ADMIN, 200, self.versions + f"/{v1}"), first)
        renewed = self.request(ADMIN, 200, path, "POST", intent())
        self.assertEqual(self.download(path + "/" + renewed["referenciaOperacion"]), raw)

        self.aprobar_presupuesto(self.aprobar_area(11, PAPER))
        before = balances(db)
        second = self.consolidar(self.nueva())["version"]
        v2 = second["versionId"]
        next_path = self.versions + f"/{v2}/dgcp"
        self.assertEqual(self.request(ADMIN, 409, next_path, "POST", intent())["code"], "VERSION_NO_PUBLICADA")
        self.decidir(v2, aprobar())
        self.request(ADMIN, 409, next_path, "POST", intent())
        self.request(ADMIN, 409, next_path + "/validar", "POST", sample)
        self.publish_during_generation(db, path, v2)
        self.assertEqual(self.publicada()["versionId"], v2)
        self.assertEqual(self.request(ADMIN, 409, path, "POST", intent())["code"], "PUBLICACION_NO_VIGENTE")
        self.assertEqual(self.request(ADMIN, 409, next_path, "POST", data)["code"], "CONFLICTO_IDEMPOTENCIA")
        self.request(ADMIN, 404, next_path + "/" + data["referenciaOperacion"])
        self.assertEqual(self.request(ADMIN, 200, path, "POST", data), ok)
        self.assertEqual(self.download(receipt), raw)
        self.assertTrue(self.request(ADMIN, 200, path + "/validar", "POST", sample)["valido"])
        self.assertFalse(self.request(ADMIN, 200, next_path + "/validar", "POST", sample)["valido"])
        self.assertEqual(self.request(ADMIN, 200, next_path, "POST", intent())["total"], "70.09")
        self.assertEqual(balances(db), before)
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.generacion_dgcp;
            SELECT count(*) FROM pacc.evento_auditoria e JOIN pacc.generacion_dgcp g
                ON g.referencia::text=e.clave AND g.tenant_id=e.tenant_id AND e.sujeto=g.sujeto
            WHERE e.accion='GenerarDgcp' AND e.entidad='generacion_dgcp'
                AND e.posterior->>'versionId'=g.version_id::text AND e.posterior->>'estado'=g.estado
                AND NOT e.posterior ? 'archivo'"""), "5\n5")

    def download(self, receipt):
        req = Request(self.base + receipt + "/archivo", headers={"Authorization": "Bearer " + self.tokens[ADMIN]})
        with dev.HTTP.open(req, timeout=10) as response:
            self.assertEqual(response.headers.get_content_type(), "application/json")
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertIn("attachment", response.headers["Content-Disposition"])
            return response.read()

    def check_mapping(self, path, document, plan, original):
        header = document["cabecera"]
        check_totals(self, document)
        sample = document if os.getenv("PACC_ACTUALIZAR_MUESTRA") == "1" else json.loads(
            (SAMPLES / "valido.json").read_text(encoding="utf8"))
        self.assertEqual(set(sample["cabecera"]), set(header))
        for row in document["origenes"]:
            self.assertEqual(set(row), set(sample["origenes"][0]))
        self.assertEqual((header["formato"], header["simulacion"], header["anio"]), (FORMAT, True, self.draft["anio"]))
        self.assertEqual((header["referenciaPublicacion"], header["revisionPublicacion"]),
                         (original["referenciaOperacion"], 3))
        for key in ("tenantId", "ejercicioId", "periodoId", "versionId", "criterios", "moneda", "total"):
            self.assertEqual(header[key], str(plan[key]))
        for key, moment in (("corte", original["corte"]), ("publicado", original["instante"])):
            self.assertEqual(datetime.fromisoformat(header[key].replace("Z", "+00:00")), datetime.fromisoformat(moment))
        rows = []
        for group in plan["grupos"]:
            fields = {k: group[k] for k in ("grupoId", "departamentoId", "rubro", "codigoUnspsc",
                                            "codigoAuxiliar", "codigoUnidad")}
            for origin in group["origenes"]:
                # La plantilla conserva las claves de origen, sin etiquetas del directorio.
                row = fields | {k: origin[k] for k in (
                    "requerimientoId", "revision", "lineaId", "codigoInsumo", "revisionInsumo",
                    "proyectoId", "fuenteId", "trimestre", "cantidad", "precioUnitario", "importe")}
                for key in ("grupoId", "departamentoId", "revision", "revisionInsumo", "proyectoId", "fuenteId"):
                    if row[key] is not None:
                        row[key] = str(row[key])
                rows.append(row)
        self.assertEqual(document["origenes"], rows)

        def validate(data):
            return self.request(ADMIN, 200, path + "/validar", "POST", data)
        invalid = without_code(document)
        results = {"valido.json": validate(document), "sin-codigo.json": validate(invalid)}
        self.assertEqual(results["valido.json"], {"valido": True, "error": None})
        self.assertEqual(results["sin-codigo.json"], {"valido": False, "error": {
            "codigo": "CAMPO_REQUERIDO", "campo": "origenes[0].codigoInsumo"}})
        if os.getenv("PACC_ACTUALIZAR_MUESTRA") == "1":
            SAMPLES.mkdir(exist_ok=True)
            for name, obj in (("valido.json", document), ("sin-codigo.json", invalid), ("validacion.json", results)):
                (SAMPLES / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        for field, value, error in (("formato", "V0", "FORMATO_INCOMPATIBLE"), ("versionId", 1, "TIPO_INVALIDO"),
                                    ("total", "50.05", "DATO_DISCREPANTE"), ("libre", 1, "COLUMNAS_INVALIDAS")):
            self.assertEqual(validate(document | {"cabecera": header | {field: value}})["error"]["codigo"], error)
        self.assertEqual(validate(document | {"origenes": rows[:-1]})["error"]["codigo"], "FILAS_INVALIDAS")
        for field, value in (("importe", "0.01"), ("cantidad", 1), ("lineaId", str(uuid4())), ("revision", "3")):
            changed = document | {"origenes": [rows[0] | {field: value}, *rows[1:]]}
            self.assertEqual(validate(changed)["error"]["campo"], "origenes[0]." + field)

    def check_invalid_generation(self, db, path):
        def refused(cmd, code, column):
            self.assertEqual(self.request(ADMIN, 422, path, "POST", cmd)["code"], code)
            url = path + "/" + cmd["referenciaOperacion"]
            result = self.request(ADMIN, 200, url)
            self.assertEqual((result["estado"], result["filas"], result["error"]),
                             ("rechazado", 0, {"codigo": code, "campo": column}))
            self.assertEqual(self.request(ADMIN, 409, url + "/archivo")["code"], "ARCHIVO_NO_DISPONIBLE")
            return result

        refused(intent(formato="PACC-DGCP-ENSAYO-V0"), "FORMATO_INCOMPATIBLE", "cabecera.formato")
        data = intent()
        # Inyectar una discrepancia solo en la lectura del adaptador en esta base de prueba.
        db.sql("""ALTER VIEW pacc.procedencia_plan RENAME TO procedencia_real;
            CREATE VIEW pacc.procedencia_plan WITH (security_invoker=true) AS
                SELECT tenant_id,ejercicio_id,version_id,grupo_id,requerimiento_id,linea_id,revision,''::text AS codigo_insumo,
                    revision_insumo,proyecto_id,fuente_id,cantidad,precio_unitario,importe FROM pacc.procedencia_real;
            GRANT SELECT ON pacc.procedencia_plan TO pacc_app""")
        try:
            old = refused(data, "CAMPO_REQUERIDO", "origenes[0].codigoInsumo")
        finally:
            db.sql("DROP VIEW pacc.procedencia_plan; ALTER VIEW pacc.procedencia_real RENAME TO procedencia_plan")
        self.assertEqual(old, refused(data, "CAMPO_REQUERIDO", "origenes[0].codigoInsumo"))

    def publish_during_generation(self, db, path, version):
        # La publicación espera que la generación de la versión anterior intente tomar el periodo.
        period = self.draft["periodoId"]
        barrier = CONTEXT + f"""BEGIN;
            SELECT pacc.decidir_plan(101,'{self.subjects[OTRO]}',{period},{version},'Publicar',2,'{uuid4()}',NULL,true);
            SELECT pg_advisory_xact_lock(3201,1);
            DO $$
            DECLARE until_time timestamptz := clock_timestamp()+interval '7 seconds';
            BEGIN
                LOOP
                    PERFORM pg_stat_clear_snapshot();
                    EXIT WHEN EXISTS (SELECT FROM pg_stat_activity WHERE datname=current_database()
                        AND usename='pacc_app' AND pg_backend_pid()=ANY(pg_blocking_pids(pid))
                        AND query LIKE '%pacc.guardar_dgcp(%');
                    IF clock_timestamp()>until_time THEN RAISE EXCEPTION 'Faltó el solapamiento'; END IF;
                    PERFORM pg_sleep(0.02);
                END LOOP;
            END $$;
            COMMIT;"""
        with ThreadPoolExecutor(1) as pool:
            lock = pool.submit(db.sql, barrier, "postgres")
            deadline = time.monotonic() + 5
            while db.sql("""SELECT EXISTS (SELECT FROM pg_locks WHERE locktype='advisory'
                    AND classid=3201 AND objid=1 AND granted)""") != "t":
                if lock.done():
                    lock.result()
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.03)
            stale = intent()
            failure = self.request(ADMIN, 409, path, "POST", stale)
            lock.result()
            self.assertEqual(failure["code"], "PUBLICACION_NO_VIGENTE")
            self.request(ADMIN, 404, path + "/" + stale["referenciaOperacion"])


if __name__ == "__main__":
    unittest.main()

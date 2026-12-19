"""DB-03-04. Ámbito, configuración y saldos reales en dos instituciones sintéticas."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import unittest

from local_db import database
from test_oidc import ROOT, SESSION, dev, keycloak, server, sign_in, sync_playwright
import test_usuarios

BASE = "/api/v1/presupuesto"
FISCAL = BASE + "/1001"
CATALOGO = FISCAL + "/clasificadores"
TECHO = FISCAL + "/techos"
SALDO = FISCAL + "/disponibilidad?departamentoId="


class Presupuesto(unittest.TestCase):
    request = test_usuarios.Usuarios.request

    def test_presupuesto(self):
        passwords = {key: secrets.token_hex(24) for key in ("USER_A", "USER_B", "ADMIN_A", "PLATFORM")}
        with tempfile.TemporaryDirectory(dir=dev.LOCAL) as tmp, database() as db:
            migrations = ROOT / "src/Pacc.Infrastructure/Persistence/Migrations"
            down = (migrations / "016_presupuesto.down.sql").read_text(encoding="utf8")
            up = (migrations / "016_presupuesto.sql").read_text(encoding="utf8")
            db.sql(f"BEGIN;\n{down}\n{up}\nCOMMIT;")
            db.sql((ROOT / "tests/Fixtures/clasificadores.sql").read_text(encoding="utf8"))
            if db.sql("SELECT to_regclass('pacc.revision_requerimiento') IS NOT NULL") == "t":
                db.sql((ROOT / "tests/Fixtures/reservas_requerimientos.sql").read_text(encoding="utf8"))
            folder = Path(tmp)
            with keycloak(folder, passwords, lambda realm: realm.update(accessTokenLifespan=180)) as issuer, \
                    sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=os.environ.get("PACC_BROWSER") or None)
                directory = json.loads((ROOT / "tests/Fixtures/membresias.json").read_text(encoding="utf8"))
                directory["emisor"] = issuer
                grants = folder / "membresias.json"
                grants.write_text(json.dumps(directory))
                config = {"Oidc__Issuer": issuer, "Oidc__Audience": "pacc-api", "Oidc__ClientId": "pacc-spa",
                          "ConnectionStrings__Pacc": db.connection_string, "Oidc__MembershipsPath": str(grants),
                          "Oidc__UsersSecret": "", "NO_PROXY": "localhost,127.0.0.1"}
                with server("Development", config) as self.base:
                    accounts = [("admin", "admin-a", "ADMIN_A"), ("a", "planificador-a", "USER_A"),
                                ("b", "planificador-b", "USER_B"), ("platform", "plataforma", "PLATFORM")]
                    self.tokens = {alias: sign_in(browser, issuer, login, passwords[key])["access_token"]
                                   for alias, login, key in accounts}
                    browser.close()
                    self.check_flow(db)
            with self.assertRaises(subprocess.CalledProcessError):
                db.sql(f"BEGIN;\n{down}\nCOMMIT;")

    def check_flow(self, db):
        self.request(BASE, 403, user="platform")
        self.assertEqual([d["departamentoId"] for d in self.request(BASE, user="a")["departamentos"]], [11])
        self.assertEqual([d["departamentoId"] for d in self.request(BASE, user="b")["departamentos"]], [22])
        self.assertEqual([(e["ejercicioId"], e["vigente"]) for e in self.request(BASE)["ejercicios"]],
                         [(1002, False), (1001, True)])
        self.request(SALDO + "12", 404, user="a")
        self.request(SALDO + "22", 422)
        self.request(TECHO, 404, user="b")
        self.request(BASE + "/2001/techos", 404)
        other = self.request(BASE + "/2001/clasificadores", user="b")
        ref_b = other["clasificaciones"][0]
        self.assertEqual(self.request(BASE + "/2001/techos", user="b"), [])
        catalog = self.request(CATALOGO, user="a")
        self.assertEqual(len(catalog["clasificadores"]), 8)
        self.assertNotIn("EXCLUSIVO-B", [a["codigo"] for a in catalog["auxiliares"]])
        ids = {c["tipo"]: c["id"] for c in catalog["clasificadores"]}
        project, source = ids["proyecto"], ids["fuente"]
        data = {"codigo": "PR-02", "nombre": "Nuevo proyecto"}
        self.request(CATALOGO + "/proyecto", 403, data, "POST", "a")
        self.request(CATALOGO + "/proyecto/" + str(project), 409, data, "PUT")
        self.request(CATALOGO + "/proyecto/" + str(ref_b["proyectoId"]), 404, data, "PUT")
        for kind in ["programa", "subprograma", "actividad"]:
            info = {"codigo": "A.001", "nombre": "Nueva actividad"}
            if kind != "programa":
                info["padreId"] = parent
            parent = self.request(CATALOGO + "/" + kind, 201, info, "POST")["id"]
        self.request(CATALOGO + "/actividad", 422, data, "POST")
        self.request(CATALOGO + "/actividad", 422, data | {"padreId": 9999}, "POST")
        created = self.request(CATALOGO + "/proyecto", 201, data, "POST")
        old = CATALOGO + "/proyecto/" + str(created["id"])
        self.request(old, 409, data | {"codigo": "PR-01"}, "PUT")
        self.assertIn(created, self.request(CATALOGO)["clasificadores"])
        edited = self.request(old, 200, data | {"nombre": "Proyecto corregido"}, "PUT")
        self.assertNotEqual(created["id"], edited["id"])
        self.request(old, 409, data, "PUT")
        combo = FISCAL + "/clasificaciones"
        details = dict(catalog["clasificaciones"][0])
        details.pop("clasificacionId")
        self.request(combo, 422, details | {"codigoAuxiliar": "EXCLUSIVO-B"}, "POST")
        self.request(combo, 422, details | {"proyectoId": ref_b["proyectoId"]}, "POST")
        self.request(combo, 422, details | {"proyectoId": created["id"]}, "POST")
        new = self.request(combo, 201, details | {"proyectoId": None}, "POST")
        route = combo + "/" + str(new["clasificacionId"])
        self.request(route, 409, details, "PUT")
        changed = self.request(route, 200, details | {"actividadId": parent}, "PUT")
        self.assertIn(changed, self.request(CATALOGO)["clasificaciones"])
        self.request(route, 409, details, "PUT")

        inst = {"moneda": "DOP", "nivel": "INSTITUCIONAL", "monto": "9999999999999999.99"}
        self.request(TECHO, 403, inst, "POST", "a")
        self.request(TECHO, 403, inst, "POST", "platform")
        [user] = self.request()
        target = test_usuarios.USERS + "/" + str(user["id"]) + "/permisos"
        budget = self.request(target, 200, {"rol": "presupuesto", "revisionEsperada": user["revision"],
                                           "permisos": ["techos.consultar", "techos.administrar"]}, "PUT")
        self.assertIsNone(self.request(SESSION, user="a")["departamentoId"])
        self.assertEqual(len(self.request(BASE, user="a")["departamentos"]), 2)
        self.request(BASE + "/2001/techos", 404, inst, "POST", "a")
        for amount in ["1", "-0.01", "0.001", "1.5", "10000000000000000.00", "1e2", "1.00\n"]:
            self.request(TECHO, 422, inst | {"monto": amount}, "POST", "a")
        for fields in [{"monto": 4.5}, {"tenantId": 202}, {"reservado": "0.00"}, {"sujeto": "X"}]:
            self.request(TECHO, 400, inst | fields, "POST", "a")
        self.request(TECHO, 422, inst | {"moneda": "USD"}, "POST", "a")
        self.request(TECHO, 422, inst | {"departamentoId": 11}, "POST", "a")
        dept = inst | {"nivel": "DEPARTAMENTAL", "departamentoId": 11, "monto": "100.00"}
        proj = inst | {"nivel": "PROYECTO", "proyectoId": project, "monto": "60.00"}
        self.request(TECHO, 422, dept | {"departamentoId": 22}, "POST", "a")
        other_year = self.request(BASE + "/1002/clasificadores")["clasificaciones"][0]["proyectoId"]
        for invalid in [ref_b["proyectoId"], other_year, created["id"]]:
            self.request(TECHO, 422, proj | {"proyectoId": invalid}, "POST", "a")
            self.request(SALDO + "11&proyectoId=" + str(invalid), 422, user="a")
        self.request(TECHO, 422, proj | {"fuenteId": ref_b["fuenteId"]}, "POST", "a")
        self.assertEqual(self.request(TECHO), [])
        self.assertEqual(self.request(TECHO, 201, inst, "POST", "a")["monto"], inst["monto"])
        self.request(TECHO, 409, inst, "POST", "a")
        absent = self.request(SALDO + "11", user="a")[1]
        self.assertEqual((absent["condicion"], absent["monto"], absent["disponible"], absent["techoId"]),
                         ("TECHO_NO_CONFIGURADO", None, None, None))
        self.request(TECHO, 201, dept | {"departamentoId": 12, "monto": "0.00"}, "POST", "a")
        zero = self.request(SALDO + "12", user="a")[1]
        self.assertEqual((zero["condicion"], zero["monto"], zero["disponible"]), ("CERO", "0.00", "0.00"))
        saved = self.request(TECHO, 201, dept, "POST", "a")
        self.request(TECHO, 201, proj, "POST", "a")
        scope = SALDO + "11&proyectoId=" + str(project)
        specific = scope + "&fuenteId=" + str(source)
        missing = self.request(specific, user="a")
        self.assertEqual([(n["fuenteId"], n["condicion"]) for n in missing[2:]],
                         [(None, "DISPONIBLE"), (source, "TECHO_NO_CONFIGURADO")])
        self.request(TECHO, 201, proj | {"fuenteId": source}, "POST", "a")
        isolated = self.request(TECHO, 201, proj | {"proyectoId": edited["id"]}, "POST", "a")
        self.assertEqual(self.request(CATALOGO + "/proyecto/" + str(edited["id"]), 409, data,
                                     "PUT", "a")["code"], "CLASIFICADOR_EN_USO")
        self.assertEqual(self.request(SALDO + "11&proyectoId=" + str(edited["id"]))[-1], isolated)

        # El propietario prepara el saldo reservado. Desde 025 la aplicación pasa por AprobarPresupuesto.
        db.sql(f"""BEGIN;
            SET LOCAL pacc.tenant_id='101';
            SELECT pacc.reservar_presupuesto(101,1001,'DOP',11,{project},NULL,'REQ-1',1,60.00,'op1','presupuesto-a');
            COMMIT;""")
        levels = self.request(specific, user="a")
        self.assertEqual([(n["moneda"], n["disponible"], n["condicion"]) for n in levels],
                         [("DOP", "9999999999999939.99", "DISPONIBLE"), ("DOP", "40.00", "DISPONIBLE"),
                          ("DOP", "0.00", "AGOTADO"), ("DOP", "60.00", "DISPONIBLE")])
        path = TECHO + "/" + str(saved["techoId"])
        change = {"revisionEsperada": saved["revision"], "monto": "75.00", "moneda": "DOP"}
        self.request(path, 422, change | {"moneda": "USD"}, "PUT", "a")
        self.assertEqual(self.request(path, 409, change | {"monto": "59.99"}, "PUT", "a")["code"], "MONTO_RESERVADO")
        updated = self.request(path, 200, change, "PUT", "a")
        self.assertEqual((updated["revision"], updated["disponible"]), (2, "15.00"))
        self.request(path, 409, change, "PUT", "a")
        self.request(BASE + "/1002/techos/" + str(saved["techoId"]), 404, change, "PUT", "a")
        db.sql("ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT fallo CHECK (entidad<>'techo') NOT VALID")
        self.assertEqual(self.request(path, 503, change | {"revisionEsperada": 2}, "PUT", "a")["code"],
                         "AUDITORIA_NO_DISPONIBLE")
        db.sql("ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT fallo")
        self.assertEqual(self.request(scope)[1], updated)
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.evento_auditoria
                             WHERE entidad='techo' AND tenant_id=101 AND ip IS NOT NULL AND correlacion<>''"""), "7")
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.evento_auditoria
                             WHERE entidad='proyecto' AND tenant_id=101 AND accion='cierre'
                             AND (anterior->>'activo')::boolean AND NOT (posterior->>'activo')::boolean"""), "1")
        self.assertEqual(db.sql("""SELECT anterior->>'monto',posterior->>'monto' FROM pacc.evento_auditoria
                             WHERE entidad='techo' AND revision=2"""), "100.00|75.00")
        self.request(target, 200, {"rol": "planificador", "revisionEsperada": budget["revision"],
                                  "permisos": ["techos.consultar"]}, "PUT")
        visible = self.request(TECHO, user="a")
        self.assertEqual(len(visible), 5)
        self.assertNotIn(12, [n["departamentoId"] for n in visible])
        self.request(SALDO + "12", 404, user="a")
        self.request(path, 403, change | {"revisionEsperada": 2, "monto": "80.00"}, "PUT", "a")
        self.assertEqual(self.request(scope)[1], updated)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria "
                                "WHERE entidad='techo' AND tenant_id=101"), "7")
        self.assertEqual(self.request(BASE + "/2001/techos", user="b"), [])
        self.assertEqual(self.request(BASE + "/2001/clasificadores", user="b"), other)


if __name__ == "__main__":
    unittest.main()

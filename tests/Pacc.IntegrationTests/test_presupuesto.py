"""DB-03-04. Ámbito, configuración y saldos reales en dos instituciones sintéticas."""
from concurrent.futures import ThreadPoolExecutor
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
        self.assertEqual(db.sql("""SELECT nombre,activo FROM pacc.proyecto
            WHERE tenant_id=101 AND ejercicio_id=1001 AND codigo='PR-02' ORDER BY proyecto_id"""),
            "Nuevo proyecto|f\nProyecto corregido|t")
        combo = FISCAL + "/clasificaciones"
        details = dict(catalog["clasificaciones"][0])
        details.pop("clasificacionId")
        self.request(combo, 422, details | {"codigoAuxiliar": "EXCLUSIVO-B"}, "POST")
        self.request(combo, 422, details | {"proyectoId": ref_b["proyectoId"]}, "POST")
        self.request(combo, 422, details | {"proyectoId": created["id"]}, "POST")
        # Un código igual en 2027 o en otra institución no autoriza combinar sus identificadores.
        other_year_catalog = self.request(BASE + "/1002/clasificadores")
        other_year = other_year_catalog["clasificaciones"][0]["proyectoId"]
        before = self.request(CATALOGO)
        self.request(combo, 422, details | {"proyectoId": other_year}, "POST")
        for foreign in (other, other_year_catalog):
            wrong_parent = next(c["id"] for c in foreign["clasificadores"] if c["tipo"] == "subprograma")
            self.request(CATALOGO + "/actividad", 422, data | {"padreId": wrong_parent}, "POST")
        self.assertEqual(self.request(CATALOGO), before)
        self.assertEqual(self.request(BASE + "/1002/clasificadores"), other_year_catalog)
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
        share = proj | {"nivel": "PARTICIPACION", "departamentoId": 11}
        self.request(TECHO, 409, share | {"monto": "60.01"}, "POST", "a")
        self.request(TECHO, 201, share, "POST", "a")
        self.request(TECHO, 409, proj | {"fuenteId": source, "monto": "60.01"}, "POST", "a")
        scope = SALDO + "11&proyectoId=" + str(project)
        specific = scope + "&fuenteId=" + str(source)
        missing = self.request(specific, user="a")
        self.assertEqual([(n["fuenteId"], n["condicion"]) for n in missing[2:]],
                         [(None, "DISPONIBLE"), (None, "DISPONIBLE"), (source, "TECHO_NO_CONFIGURADO")])
        self.request(TECHO, 201, proj | {"fuenteId": source}, "POST", "a")
        isolated = self.request(TECHO, 201, proj | {"proyectoId": edited["id"]}, "POST", "a")
        self.assertEqual(self.request(CATALOGO + "/proyecto/" + str(edited["id"]), 409, data,
                                     "PUT", "a")["code"], "CLASIFICADOR_EN_USO")
        self.assertEqual(self.request(SALDO + "11&proyectoId=" + str(edited["id"]))[2], isolated)

        # El propietario prepara el saldo reservado. Desde 025 la aplicación pasa por AprobarPresupuesto.
        db.sql(f"""BEGIN;
            SET LOCAL pacc.tenant_id='101';
            SELECT pacc.reservar_presupuesto(101,1001,'DOP',11,{project},NULL,'REQ-1',1,60.00,'op1','presupuesto-a');
            COMMIT;""")
        levels = self.request(specific, user="a")
        self.assertEqual([(n["moneda"], n["disponible"], n["condicion"]) for n in levels],
                         [("DOP", "9999999999999939.99", "DISPONIBLE"), ("DOP", "40.00", "DISPONIBLE"),
                          ("DOP", "0.00", "AGOTADO"), ("DOP", "0.00", "AGOTADO"), ("DOP", "60.00", "DISPONIBLE")])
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
                             WHERE entidad='techo' AND tenant_id=101 AND ip IS NOT NULL AND correlacion<>''"""), "8")
        self.assertEqual(db.sql("""SELECT count(*) FROM pacc.evento_auditoria
                             WHERE entidad='proyecto' AND tenant_id=101 AND accion='cierre'
                             AND (anterior->>'activo')::boolean AND NOT (posterior->>'activo')::boolean"""), "1")
        self.assertEqual(db.sql("""SELECT anterior->>'monto',posterior->>'monto' FROM pacc.evento_auditoria
                             WHERE entidad='techo' AND revision=2"""), "100.00|75.00")
        self.request(target, 200, {"rol": "planificador", "revisionEsperada": budget["revision"],
                                  "permisos": ["techos.consultar"]}, "PUT")
        visible = self.request(TECHO, user="a")
        self.assertEqual(len(visible), 5)
        self.assertNotIn(edited["id"], [n["proyectoId"] for n in visible])
        self.assertNotIn(12, [n["departamentoId"] for n in visible])
        self.request(SALDO + "12", 404, user="a")
        self.request(path, 403, change | {"revisionEsperada": 2, "monto": "80.00"}, "PUT", "a")
        self.assertEqual(self.request(scope)[1], updated)
        self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria "
                                "WHERE entidad='techo' AND tenant_id=101"), "8")
        self.assertEqual(self.request(BASE + "/2001/techos", user="b"), [])
        self.assertEqual(self.request(BASE + "/2001/clasificadores", user="b"), other)


class Reparto(unittest.TestCase):
    def test_saldos_anteriores_y_jerarquia_incompleta(self):
        ddl = ROOT / "src/Pacc.Infrastructure/Persistence/Migrations"
        with database() as db:
            def apply(suffix):
                script = (ddl / f"045_reparto{suffix}.sql").read_text(encoding="utf8")
                db.sql("BEGIN;\n" + script + "\nCOMMIT;")
            apply(".down")
            for fixture in ("clasificadores", "reservas_requerimientos"):
                db.sql((ROOT / f"tests/Fixtures/{fixture}.sql").read_text(encoding="utf8"))
            ctx = """SET pacc.tenant_id='101'; SET pacc.sujeto='presupuesto';
                     SET pacc.correlacion='anterior'; SET pacc.ip='127.0.0.1';"""
            create = """INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,departamento_id,
                proyecto_id,fuente_id,monto,sujeto) VALUES"""
            for tenant, year, dept, cap in [(101, 1001, 11, 100), (202, 2001, 22, 40)]:
                scope = f"WHERE tenant_id={tenant} AND ejercicio_id={year}"
                p = db.sql("SELECT proyecto_id FROM pacc.proyecto " + scope)
                f = db.sql("SELECT fuente_id FROM pacc.fuente " + scope)
                db.sql(ctx.replace("101", str(tenant)) + create + f"""
                    ({tenant},{year},'DOP','INSTITUCIONAL',NULL,NULL,NULL,200,'presupuesto'),
                    ({tenant},{year},'DOP','DEPARTAMENTAL',{dept},NULL,NULL,90,'presupuesto'),
                    ({tenant},{year},'DOP','PROYECTO',NULL,{p},{f},60,'presupuesto');
                    SELECT pacc.reservar_presupuesto({tenant},{year},'DOP',{dept},{p},{f},
                        'REQ-1',1,60,'previa','presupuesto');""" + create + f"""
                    ({tenant},{year},'DOP','PROYECTO',NULL,{p},NULL,{cap},'presupuesto');""")
            project = db.sql("SELECT proyecto_id FROM pacc.proyecto WHERE tenant_id=101 AND ejercicio_id=1001")
            source = db.sql("INSERT INTO pacc.fuente(tenant_id,ejercicio_id,codigo,nombre) "
                            "VALUES (101,1001,'F-2','Segunda') RETURNING fuente_id")
            db.sql(ctx + create + f"""
                (101,1001,'DOP','PROYECTO',NULL,{project},{source},60,'presupuesto'),
                (101,1002,'DOP','DEPARTAMENTAL',11,NULL,NULL,150,'presupuesto');""")
            apply("")
            general = " WHERE nivel='PROYECTO' AND fuente_id IS NULL"
            self.assertEqual(db.sql("SELECT reservado,disponible FROM pacc.techo" + general +
                                    " ORDER BY tenant_id"), "60.00|40.00\n40.00|0.00")
            self.assertEqual(db.sql(ctx + "SELECT sum(total) FROM pacc.reservas_sin_participacion", "pacc_app"), "60.00")
            db.sql(ctx + """DO $$ BEGIN
                UPDATE pacc.techo SET monto=100,revision=revision+1 WHERE ejercicio_id=1001 AND nivel='INSTITUCIONAL';
                RAISE EXCEPTION 'No se tuvo en cuenta la suma de fuentes';
            EXCEPTION WHEN SQLSTATE 'PB003' THEN NULL; END $$;
            UPDATE pacc.techo SET monto=100,revision=revision+1 WHERE ejercicio_id=1002;
            """ + create + """ (101,1002,'DOP','INSTITUCIONAL',NULL,NULL,NULL,100,'presupuesto');""", "pacc_app")
            db.sql(ctx + create + f""" (101,1001,'DOP','DEPARTAMENTAL',12,NULL,NULL,100,'presupuesto');
                DO $$ BEGIN """ + create + f"""
                (101,1001,'DOP','PARTICIPACION',12,{project},NULL,100,'presupuesto');
                RAISE EXCEPTION 'Se reasignó una reserva anterior';
                EXCEPTION WHEN SQLSTATE 'PB003' THEN NULL; END $$;""", "pacc_app")
            db.sql(ctx.replace("101", "202") + "UPDATE pacc.techo SET monto=75,revision=revision+1" +
                   general, "pacc_app")
            self.assertEqual(db.sql("SELECT reservado,disponible FROM pacc.techo" + general +
                                    " AND tenant_id=202"), "60.00|15.00")

    def test_regularizar_sin_duplicar_reservas(self):
        migrations = ROOT / "src/Pacc.Infrastructure/Persistence/Migrations"
        with database() as db:
            def apply(suffix):
                script = (migrations / f"045_reparto{suffix}.sql").read_text(encoding="utf8")
                db.sql("BEGIN;\n" + script + "\nCOMMIT;")
            apply(".down")
            for fixture in ("clasificadores", "reservas_requerimientos"):
                db.sql((ROOT / f"tests/Fixtures/{fixture}.sql").read_text(encoding="utf8"))
            ctx = """SET pacc.tenant_id='101'; SET pacc.sujeto='presupuesto';
                     SET pacc.correlacion='anterior'; SET pacc.ip='127.0.0.1';"""
            project = db.sql("SELECT proyecto_id FROM pacc.proyecto WHERE tenant_id=101 AND ejercicio_id=1001")
            source = db.sql("SELECT fuente_id FROM pacc.fuente WHERE tenant_id=101 AND ejercicio_id=1001")
            create = """INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,departamento_id,
                proyecto_id,fuente_id,monto,sujeto) VALUES"""
            db.sql(ctx + create + f"""
                (101,1001,'DOP','INSTITUCIONAL',NULL,NULL,NULL,100,'presupuesto'),
                (101,1001,'DOP','DEPARTAMENTAL',11,NULL,NULL,10,'presupuesto'),
                (101,1001,'DOP','PROYECTO',NULL,{project},{source},500,'presupuesto');""", "pacc_app")
            db.sql(ctx + f"""SELECT pacc.reservar_presupuesto(101,1001,'DOP',11,{project},{source},
                    'REQ-1',1,5,'previa','presupuesto');""")
            history = """SELECT * FROM pacc.movimiento_presupuestario ORDER BY techo_id;
                         SELECT * FROM pacc.operacion_presupuestaria;
                         SELECT * FROM pacc.revision_techo WHERE revision=1 AND techo_id<=3 ORDER BY techo_id;"""
            original = db.sql(history)
            apply("")
            self.assertEqual(db.sql(history), original)
            db.sql(ctx + "UPDATE pacc.techo SET monto=10,revision=revision+1 WHERE fuente_id IS NOT NULL;" +
                   create + f"""(101,1001,'DOP','PROYECTO',NULL,{project},NULL,10,'presupuesto'),
                            (101,1001,'DOP','PARTICIPACION',11,{project},NULL,10,'presupuesto');""", "pacc_app")
            self.assertEqual(db.sql(history), original)
            self.assertEqual(db.sql("SELECT count(*) FROM pacc.techo WHERE reservado=5"), "5")
            self.assertEqual(db.sql("SELECT count(*) FROM pacc.operacion_presupuestaria"), "1")
            self.assertEqual(db.sql("SELECT count(*) FROM pacc.movimiento_presupuestario"), "3")
            self.assertEqual(db.sql("SELECT count(*) FROM pacc.evento_auditoria WHERE entidad='techo'"), "6")

    def test_anual_y_proyecto_compartido(self):
        with database() as db:
            for fixture in ("clasificadores", "reservas_requerimientos"):
                db.sql((ROOT / f"tests/Fixtures/{fixture}.sql").read_text(encoding="utf8"))
            ctx = """SET pacc.tenant_id='101'; SET pacc.sujeto='presupuesto';
                     SET pacc.correlacion='reparto'; SET pacc.ip='127.0.0.1';"""
            db.sql(ctx + """INSERT INTO pacc.organizacion(tenant_id,nodo_id,tipo,codigo,nombre,padre_id)
                VALUES(101,17,'departamento','D3','Finanzas',10);
                INSERT INTO pacc.proyecto(tenant_id,ejercicio_id,codigo,nombre)
                VALUES (101,1001,'PR-02','Segundo')""")
            project, other = db.sql("SELECT proyecto_id FROM pacc.proyecto WHERE tenant_id=101 "
                                    "AND ejercicio_id=1001 ORDER BY codigo").splitlines()
            source = db.sql("SELECT fuente_id FROM pacc.fuente WHERE tenant_id=101 AND ejercicio_id=1001")

            def cap(level, amount, dept="NULL", proj="NULL", fund="NULL"):
                return f"""INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,departamento_id,
                    proyecto_id,fuente_id,monto,sujeto) VALUES
                    (101,1001,'DOP','{level}',{dept},{proj},{fund},{amount},'presupuesto');"""

            def denied(query, state="PB003", detail=None):
                match = f"IF position('{detail}' in SQLERRM)=0 THEN RAISE; END IF;" if detail else "NULL;"
                db.sql(ctx + f"""DO $$ BEGIN {query}
                        RAISE EXCEPTION 'El reparto debía rechazarse';
                    EXCEPTION WHEN SQLSTATE '{state}' THEN {match} END $$;""")

            denied(cap("DEPARTAMENTAL", 1, 11))
            db.sql(ctx + cap("INSTITUCIONAL", 1000000) + cap("DEPARTAMENTAL", 700000, 11))
            denied(cap("DEPARTAMENTAL", "300000.01", 12), detail="300000.00")
            denied(cap("DEPARTAMENTAL", 600000, 12), detail="300000.00")

            def assign(dept):
                return db.sql(ctx + f"""BEGIN;
                    DO $$ BEGIN {cap("DEPARTAMENTAL", 200000, dept)}
                        PERFORM pg_sleep(0.25);
                    EXCEPTION WHEN SQLSTATE 'PB003' THEN NULL; END $$;
                    COMMIT;""", "pacc_app")

            with ThreadPoolExecutor(2) as pool:
                list(pool.map(assign, (12, 17)))
            self.assertEqual(db.sql("SELECT sum(monto) FROM pacc.techo WHERE nivel='DEPARTAMENTAL'"), "900000.00")
            missing = int(db.sql("SELECT CASE WHEN min(departamento_id)=12 THEN 17 ELSE 12 END "
                                 "FROM pacc.techo WHERE departamento_id<>11"))
            db.sql(ctx + cap("DEPARTAMENTAL", 100000, missing))
            db.sql(ctx + """UPDATE pacc.techo SET monto=CASE departamento_id WHEN 11 THEN 400000
                WHEN 12 THEN 350000 ELSE 250000 END,revision=revision+1 WHERE nivel='DEPARTAMENTAL';""")
            denied(cap("PROYECTO", "1000000.01", proj=project))
            denied(cap("PROYECTO", 5000000, proj=project, fund=source))
            db.sql(ctx + cap("PROYECTO", 350000, proj=project) + cap("PROYECTO", 350000, proj=other)
                   + cap("PARTICIPACION", 200000, 11, project) + cap("PARTICIPACION", 100000, 12, project))
            denied(cap("PARTICIPACION", 60000, 17, project))
            denied(cap("PARTICIPACION", 210000, 11, other))
            denied(cap("PROYECTO", 5000000, proj=project, fund=source))
            db.sql(ctx + cap("PARTICIPACION", 50000, 17, project)
                   + cap("PROYECTO", 350000, proj=project, fund=source))
            for condition, amount in [("nivel='INSTITUCIONAL'", "999999.99"),
                                      ("nivel='DEPARTAMENTAL' AND departamento_id=11", 199999),
                                      (f"nivel='PROYECTO' AND proyecto_id={project} AND fuente_id IS NULL", 349999)]:
                denied(f"UPDATE pacc.techo SET monto={amount},revision=revision+1 WHERE {condition};")

            def reserve(number, amount):
                return f"""pacc.reservar_presupuesto(101,1001,'DOP',11,{project},{source},
                    'REQ-{number}',1,{amount},'op-{number}','presupuesto')"""

            for _ in range(2):
                db.sql(ctx + "SELECT " + reserve(1, 120000))
            self.assertEqual(db.sql("SELECT count(*),sum(monto) FROM pacc.operacion_presupuestaria"), "1|120000.00")
            self.assertEqual(db.sql(ctx + f"""SELECT string_agg(disponible::text,',' ORDER BY ordinality)
                FROM pacc.techos_aplicables(101,1001,'DOP',11,{project},{source}) WITH ORDINALITY"""),
                "880000.00,280000.00,230000.00,80000.00,230000.00")
            denied("PERFORM " + reserve(2, 90000) + ";", "P9001")
            denied("UPDATE pacc.techo SET monto=0,revision=revision+1 WHERE nivel='PARTICIPACION' "
                   "AND departamento_id=11;", "23514")
            self.assertEqual(db.sql("SELECT count(*) FROM pacc.movimiento_presupuestario"), "5")


if __name__ == "__main__":
    unittest.main()

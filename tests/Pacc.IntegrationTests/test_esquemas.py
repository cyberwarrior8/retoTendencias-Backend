"""DB-01-03. Particiones, permisos y recuperación en PostgreSQL de ensayo."""
from concurrent.futures import ThreadPoolExecutor
import unittest

from local_db import ROOT, database, migrate


def snapshot(db):
    # Todas las filas, incluidas revisiones, adjuntos, clasificaciones y tipos generados.
    return db.sql(r"""
        SELECT format('SELECT %L, coalesce(jsonb_agg(to_jsonb(r) ORDER BY to_jsonb(r)),''[]''::jsonb)
                       FROM pacc.%I r;', c.relname, c.relname)
        FROM pg_class c
        WHERE c.relnamespace='pacc'::regnamespace AND c.relkind IN ('p','r')
          AND c.relname <> 'directorio_identidad'
        ORDER BY c.relname
        \gexec
        SELECT format('SELECT %L, last_value, is_called FROM pacc.%I;',relname,relname)
        FROM pg_class WHERE relnamespace='pacc'::regnamespace AND relkind='S' ORDER BY relname
        \gexec
    """)


def institution(code):
    return f"""
        BEGIN;
        SET LOCAL pacc.ip = '127.0.0.1';
        SET LOCAL pacc.correlacion = 'ensayo';
        SET LOCAL pacc.tenant_id = '0';
        SELECT pacc.gestionar_institucion('alta',NULL,'plataforma',NULL,
              '{{"codigo":"{code}","nombre":"Demo {code}","dominio":"{code.lower()}.example.invalid",
                "anio":2026,"moneda":"DOP","parametros":{{}}}}'::jsonb,NULL);
        COMMIT;
    """


class Esquemas(unittest.TestCase):
    def test_tablas_y_permisos(self):
        with database() as db:
            self.assertEqual(db.sql("""
                SELECT n.nspname, count(*),bool_and(c.relrowsecurity AND c.relispartition)
                FROM pg_class c JOIN pg_namespace n ON c.relnamespace=n.oid
                WHERE n.nspname LIKE 'institucion_%' AND c.relkind='r'
                GROUP BY n.nspname ORDER BY 1"""),
                "institucion_101|55|t\ninstitucion_202|55|t\ninstitucion_303|55|t")
            self.assertEqual(db.sql("""
                SELECT tableoid::regclass,count(*) FROM pacc.organizacion GROUP BY 1 ORDER BY 2
            """), "institucion_202.organizacion|3\ninstitucion_101.organizacion|6")
            checks = (ROOT / "tests/Pacc.IntegrationTests/db_01_03_esquemas.sql").read_text(encoding="utf8")
            reader = (ROOT / "infra/lectura_institucional.sql").read_text(encoding="utf8")
            db.sql(checks.replace(r"\ir ../../infra/lectura_institucional.sql", reader), "postgres")
            self.assertEqual(db.sql("""
                BEGIN;
                SELECT count(*) FROM pacc.organizacion;
                SELECT pacc.fijar_contexto(101);
                SELECT DISTINCT tenant_id FROM pacc.organizacion;
                DO $$
                BEGIN
                    BEGIN
                        PERFORM * FROM institucion_202.organizacion;
                        RAISE EXCEPTION 'Lectura directa desde la cuenta de servicio';
                    EXCEPTION WHEN insufficient_privilege THEN NULL;
                    END;
                    BEGIN
                        PERFORM pacc.crear_espacio(202,true);
                        RAISE EXCEPTION 'Alta desde la cuenta de servicio';
                    EXCEPTION WHEN insufficient_privilege THEN NULL;
                    END;
                    BEGIN
                        UPDATE pacc.organizacion SET activa=false WHERE tenant_id=202;
                        IF FOUND THEN RAISE EXCEPTION 'Escritura cruzada'; END IF;
                    EXCEPTION WHEN insufficient_privilege THEN NULL;
                    END;
                END $$;
                ROLLBACK;
                SELECT count(*) FROM pacc.organizacion;
            """, "pacc_app").split(), ["0", "101", "0"])

    def test_reversion_con_datos_y_lectores(self):
        with database() as db:
            db.sql("BEGIN;\n" + (migrate.MIGRATIONS / "046_primer_administrador.down.sql").read_text(encoding="utf8") + "\nCOMMIT;")
            tenant = db.sql(institution("NUEVA"), "pacc_app")
            for kind in ("institucional", "auditoria"):
                script = (ROOT / f"infra/lectura_{kind}.sql").read_text(encoding="utf8")
                db.sql("BEGIN;\n\\set tenant 101\n" + script + "\nCOMMIT;", "postgres")
            before = snapshot(db)
            for suffix, kind in [(".down", "r"), ("", "p")]:
                ddl = (migrate.MIGRATIONS / f"040_esquemas{suffix}.sql").read_text(encoding="utf8")
                db.sql("BEGIN;\n" + ddl + "\nCOMMIT;")
                self.assertEqual(db.sql("SELECT relkind FROM pg_class WHERE oid='pacc.usuario'::regclass"), kind)
                self.assertEqual(snapshot(db), before)
                self.assertEqual(db.sql("SET ROLE pacc_lector_101; SELECT count(*) FROM institucion_101.organizacion",
                                        "postgres"), "6")
                self.assertEqual(db.sql("SET ROLE pacc_auditor_101; SELECT DISTINCT tenant_id FROM auditoria_101.eventos",
                                        "postgres"), "101")
            self.assertEqual(db.sql(f"SELECT tenant_id FROM institucion_{tenant}.evento_auditoria"), tenant)
            self.assertEqual(db.sql("SELECT count(*) FROM pacc.directorio_identidad"), "2")

    def test_alta_atomica_y_concurrente(self):
        with database() as db:
            # Un error posterior al DDL revierte incluso el esquema y la partición de auditoría.
            db.sql("""
                BEGIN;
                ALTER TABLE pacc.evento_auditoria ADD CONSTRAINT sin_alta CHECK (accion <> 'alta') NOT VALID;
                DO $$
                BEGIN
                    BEGIN
                        PERFORM set_config('pacc.tenant_id','0',true);
                        PERFORM set_config('pacc.ip','127.0.0.1',true);
                        PERFORM set_config('pacc.correlacion','ensayo',true);
                        PERFORM pacc.gestionar_institucion('alta',NULL,'plataforma',NULL,
                            '{"codigo":"F","dominio":"fallida.example.invalid","nombre":"Fallida",
                              "anio":2026,"moneda":"DOP","parametros":{}}'::jsonb,NULL);
                        RAISE EXCEPTION 'Alta sin auditoría';
                    EXCEPTION WHEN SQLSTATE 'PA501' THEN NULL;
                    END;
                END $$;
                ALTER TABLE pacc.evento_auditoria DROP CONSTRAINT sin_alta;
                COMMIT;
            """)
            self.assertEqual(db.sql("""SELECT count(*) FROM pacc.institucion WHERE codigo='F';
                SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'institucion_%'"""), "0\n3")
            with ThreadPoolExecutor(max_workers=2) as pool:
                ids = list(pool.map(lambda code: db.sql(institution(code), "pacc_app"), ["D", "E"]))
            self.assertNotEqual(*ids)
            for tenant in ids:
                self.assertEqual(db.sql(f"""
                    SELECT tenant_id FROM institucion_{tenant}.configuracion;
                    SELECT count(*) FROM institucion_{tenant}.evento_auditoria WHERE accion='alta';
                """), f"{tenant}\n1")

    def test_reversion_con_once_instituciones(self):
        # Antes se agotaban los bloqueos al reunir las 594 particiones en una transacción.
        with database() as db:
            db.sql("BEGIN;\n" + (migrate.MIGRATIONS / "046_primer_administrador.down.sql").read_text(encoding="utf8") + "\nCOMMIT;")
            def migrate_schema(suffix):
                ddl = (migrate.MIGRATIONS / f"040_esquemas{suffix}.sql").read_text(encoding="utf8")
                db.sql("BEGIN;\n" + ddl + "\nCOMMIT;")

            migrate_schema(".down")
            for i in range(7):
                db.sql(institution(f"T{i}"), "pacc_app")
            migrate_schema("")
            db.sql(institution("T50"), "pacc_app")
            self.assertEqual(db.sql("SELECT count(*) FROM pg_inherits WHERE inhparent='pacc.organizacion'::regclass"),
                             "11")
            before = snapshot(db)
            migrate_schema(".down")
            self.assertEqual(snapshot(db), before)
            self.assertEqual(db.sql("SELECT count(*) FROM pacc.institucion"), "11")

    def test_unicidad_global(self):
        with database() as db:
            db.sql("""
                BEGIN;
                SET LOCAL pacc.tenant_id = '0';
                SET LOCAL pacc.ip = '127.0.0.1';
                SET LOCAL pacc.correlacion = 'ensayo';
                DO $$
                DECLARE
                    u pacc.usuario;
                BEGIN
                    SELECT * INTO STRICT u FROM pacc.usuario WHERE tenant_id=101;
                    BEGIN
                        INSERT INTO pacc.usuario (tenant_id,nombre,correo,departamento_id,emisor,sujeto,estado,resultado,actor)
                        VALUES (202,'Otro','otro@example.invalid',22,u.emisor,u.sujeto,'activo','ALTA','demo');
                        RAISE EXCEPTION 'Una identidad pertenece a dos instituciones';
                    EXCEPTION WHEN unique_violation THEN NULL;
                    END;
                    IF pacc.institucion_usuario(u.emisor,u.sujeto) IS DISTINCT FROM 101 THEN
                        RAISE EXCEPTION 'Se perdió el vínculo inicial';
                    END IF;
                END $$;
                ROLLBACK;
            """)


if __name__ == "__main__":
    unittest.main()

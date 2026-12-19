-- Ejecutar como DBA en la base de ensayo después de cargar aislamiento.sql.
\set ON_ERROR_STOP on
BEGIN;
\set tenant 101
\ir ../../infra/lectura_institucional.sql
RESET ROLE;
\set tenant 202
\ir ../../infra/lectura_institucional.sql
RESET ROLE;
SET LOCAL ROLE pacc_lector_101;
SET LOCAL pacc.tenant_id = '202';
DO $$
BEGIN
    IF (SELECT count(*) FROM institucion_101.organizacion) <> 6 OR
       EXISTS (SELECT FROM institucion_101.organizacion WHERE tenant_id <> 101) THEN
        RAISE EXCEPTION 'Ámbito incorrecto';
    END IF;
    BEGIN
        PERFORM * FROM institucion_202.organizacion;
        RAISE EXCEPTION 'Acceso a B';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        PERFORM * FROM pacc.institucion;
        RAISE EXCEPTION 'Acceso a tabla base';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        UPDATE institucion_101.organizacion SET activa = false;
        RAISE EXCEPTION 'Escritura desde rol lector';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
END $$;
SET LOCAL ROLE pacc_lector_202;
DO $$
BEGIN
    IF (SELECT count(*) FROM institucion_202.organizacion) <> 3 OR
       has_schema_privilege('institucion_101', 'USAGE') THEN
        RAISE EXCEPTION 'Acceso incorrecto desde B';
    END IF;
END $$;
RESET ROLE;
UPDATE pacc.institucion SET activa = false WHERE tenant_id = 101;
SET LOCAL ROLE pacc_lector_101;
DO $$
BEGIN
    IF EXISTS (SELECT FROM institucion_101.ejercicio) THEN
        RAISE EXCEPTION 'Acceso tras inactivación';
    END IF;
END $$;
ROLLBACK;

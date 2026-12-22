-- DB-01-03. Ejecutar una vez como DBA con psql -1 -v tenant=101.
\set ON_ERROR_STOP on
SET LOCAL search_path = pg_catalog;
SELECT set_config('pacc.alta_lectura', :'tenant'::bigint::text, true);
DO $$
DECLARE
    id bigint := current_setting('pacc.alta_lectura')::bigint;
BEGIN
    IF NOT EXISTS (SELECT FROM pacc.institucion WHERE tenant_id = id AND activa) THEN
        RAISE EXCEPTION 'Institución no disponible';
    END IF;
    EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOBYPASSRLS', 'pacc_lector_' || id);
END $$;

SET LOCAL ROLE pacc_migration;
DO $$
DECLARE
    id bigint := current_setting('pacc.alta_lectura')::bigint;
    espacio text := 'institucion_' || id;
    lector text := 'pacc_lector_' || id;
    tabla text;
BEGIN
    -- Desde 040 el alta de la institución crea las particiones y sus políticas.
    IF to_regprocedure('pacc.crear_espacio(bigint,boolean)') IS NOT NULL THEN
        EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I', espacio, lector);
        FOREACH tabla IN ARRAY ARRAY['institucion','ejercicio','configuracion','organizacion'] LOOP
            EXECUTE format('GRANT SELECT ON %I.%I TO %I', espacio, tabla, lector);
        END LOOP;
        RETURN;
    END IF;
    EXECUTE format('CREATE SCHEMA %I', espacio);
    FOREACH tabla IN ARRAY ARRAY['institucion','ejercicio','configuracion','organizacion'] LOOP
        EXECUTE format(
            'CREATE VIEW %I.%I WITH (security_barrier = true) AS
               SELECT t.* FROM pacc.%I t
               WHERE t.tenant_id = %L AND EXISTS
                   (SELECT FROM pacc.institucion i WHERE i.tenant_id = %L AND i.activa)',
            espacio, tabla, tabla, id, id);
    END LOOP;
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I', espacio, lector);
    EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO %I', espacio, lector);
END $$;

-- SEC-01-03. Ejecutar como DBA con psql -X -1 -v tenant=101.
\set ON_ERROR_STOP on
SET LOCAL search_path = pg_catalog;
SELECT set_config('pacc.alta_auditor', :'tenant'::bigint::text, true);
DO $$
DECLARE
    id bigint := current_setting('pacc.alta_auditor')::bigint;
BEGIN
    IF NOT EXISTS (SELECT FROM pacc.institucion WHERE tenant_id=id AND activa) THEN
        RAISE EXCEPTION 'Institución no disponible';
    END IF;
    EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOBYPASSRLS', 'pacc_auditor_' || id);
END $$;
SET LOCAL ROLE pacc_migration;
DO $$
DECLARE
    id bigint := current_setting('pacc.alta_auditor')::bigint;
    espacio text := 'auditoria_' || id;
    lector text := 'pacc_auditor_' || id;
BEGIN
    EXECUTE format('CREATE SCHEMA %I', espacio);
    EXECUTE format(
        'CREATE VIEW %I.eventos WITH (security_barrier=true) AS
            SELECT evento_id, tenant_id, sujeto, instante, ip, correlacion, accion,
                   entidad, clave, revision, anterior, posterior FROM pacc.evento_auditoria
            WHERE tenant_id=%L AND EXISTS (SELECT FROM pacc.institucion WHERE tenant_id=%L AND activa)',
        espacio, id, id);
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO %I', espacio, lector);
    EXECUTE format('GRANT SELECT ON %I.eventos TO %I', espacio, lector);
END $$;

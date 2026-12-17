-- DB-01-03. El propietario pacc_migration no se usa para servir solicitudes.
DO $$
BEGIN
    IF current_user <> 'pacc_migration' OR
       EXISTS (SELECT FROM pg_roles WHERE rolname = 'pacc_app' AND (rolsuper OR rolbypassrls))
       OR pg_has_role('pacc_app', 'pacc_migration', 'MEMBER') THEN
        RAISE EXCEPTION 'Revise la separación de los roles de migración y aplicación';
    END IF;
END $$;

ALTER TABLE pacc.institucion ENABLE ROW LEVEL SECURITY;
ALTER TABLE pacc.ejercicio ENABLE ROW LEVEL SECURITY;
ALTER TABLE pacc.configuracion ENABLE ROW LEVEL SECURITY;
ALTER TABLE pacc.organizacion ENABLE ROW LEVEL SECURITY;

CREATE POLICY ambito ON pacc.institucion FOR SELECT TO pacc_app
    USING (activa AND tenant_id::text = current_setting('pacc.tenant_id', true));

-- La consulta de institución también pasa por su política. Sin contexto no hay filas.
CREATE POLICY ambito ON pacc.ejercicio FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
CREATE POLICY ambito ON pacc.configuracion TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion))
    WITH CHECK (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
CREATE POLICY ambito ON pacc.organizacion TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion))
    WITH CHECK (tenant_id IN (SELECT tenant_id FROM pacc.institucion));

-- Llamar con el identificador ya autorizado por el servidor, dentro de BEGIN.
CREATE FUNCTION pacc.fijar_contexto(autorizado bigint) RETURNS void
LANGUAGE plpgsql SECURITY INVOKER AS $$
BEGIN
    IF current_user <> 'pacc_app' OR autorizado IS NULL OR autorizado <= 0 OR
       nullif(current_setting('pacc.tenant_id', true), '') IS NOT NULL THEN
        RAISE EXCEPTION 'Contexto no disponible' USING ERRCODE = '42501';
    END IF;
    PERFORM set_config('pacc.tenant_id', autorizado::text, true);
    IF NOT EXISTS (SELECT FROM pacc.institucion WHERE tenant_id = autorizado) THEN
        RAISE EXCEPTION 'Contexto no disponible' USING ERRCODE = '42501';
    END IF;
END $$;

REVOKE EXECUTE ON FUNCTION pacc.fijar_contexto(bigint) FROM PUBLIC;
GRANT USAGE ON SCHEMA pacc TO pacc_app;
GRANT EXECUTE ON FUNCTION pacc.fijar_contexto(bigint) TO pacc_app;
GRANT SELECT ON pacc.institucion, pacc.ejercicio, pacc.configuracion, pacc.organizacion,
    pacc.contexto TO pacc_app;
GRANT INSERT (tenant_id, revision, ejercicio_id, parametros, logo_ref), UPDATE (vigente)
    ON pacc.configuracion TO pacc_app;
GRANT INSERT (tenant_id, tipo, codigo, nombre, padre_id), UPDATE (activa)
    ON pacc.organizacion TO pacc_app;

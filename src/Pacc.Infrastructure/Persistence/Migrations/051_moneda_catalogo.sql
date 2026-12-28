-- DEC-04. El precio de catálogo pertenece a la institución y no tiene tipo de cambio.
-- Serializar la activación con las altas e importaciones antes de tomar bloqueos de filas.
ALTER FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea)
    RENAME TO gestionar_institucion_040;
REVOKE EXECUTE ON FUNCTION pacc.gestionar_institucion_040(text,bigint,text,bigint,jsonb,bytea) FROM pacc_app;

CREATE FUNCTION pacc.gestionar_institucion(
    accion text, objetivo bigint, sujeto text, esperada bigint, datos jsonb, logo bytea
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    guardada bigint;
BEGIN
    IF accion = 'edicion' AND objetivo IS NOT NULL THEN
        PERFORM pg_advisory_xact_lock(hashtextextended('catalogo:' || objetivo::text, 0));
    END IF;

    -- La operación original comprueba el ámbito, la revisión y la moneda de un ejercicio existente.
    guardada := pacc.gestionar_institucion_040(accion, objetivo, sujeto, esperada, datos, logo);
    IF accion = 'edicion' AND EXISTS (
        SELECT 1 FROM pacc.configuracion anterior
        JOIN pacc.configuracion actual USING (tenant_id)
        WHERE anterior.tenant_id = guardada AND anterior.revision = esperada AND actual.vigente
          AND anterior.moneda_ejercicio <> actual.moneda_ejercicio
    ) AND EXISTS (SELECT 1 FROM pacc.insumo WHERE tenant_id = guardada) THEN
        -- Incluye versiones históricas y referencias inactivas. Se revierte también la auditoría.
        RAISE EXCEPTION 'Moneda incompatible con los precios del catálogo' USING ERRCODE = 'PI005';
    END IF;
    RETURN guardada;
END $$;
REVOKE ALL ON FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea) TO pacc_app;

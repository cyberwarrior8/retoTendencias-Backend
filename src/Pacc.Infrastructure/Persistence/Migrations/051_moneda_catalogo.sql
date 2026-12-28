-- DEC-04. El precio de catálogo pertenece a la institución y no tiene tipo de cambio.
-- Serializar la activación con las altas e importaciones antes de tomar bloqueos de filas.
CREATE FUNCTION pacc.ejercicios_institucion(objetivo bigint) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT jsonb_agg(jsonb_build_object('ejercicioId',e.ejercicio_id,'anio',e.anio,'moneda',e.moneda) ORDER BY e.anio DESC)
    FROM pacc.ejercicio e JOIN pacc.institucion i USING (tenant_id)
    WHERE e.tenant_id=objetivo AND (current_setting('pacc.tenant_id',true)='0'
        OR i.activa AND e.tenant_id::text=current_setting('pacc.tenant_id',true))
$$;
REVOKE ALL ON FUNCTION pacc.ejercicios_institucion(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.ejercicios_institucion(bigint) TO pacc_app;

ALTER FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea)
    RENAME TO gestionar_institucion_040;
REVOKE EXECUTE ON FUNCTION pacc.gestionar_institucion_040(text,bigint,text,bigint,jsonb,bytea) FROM pacc_app;

CREATE FUNCTION pacc.gestionar_institucion(
    accion text, objetivo bigint, sujeto text, esperada bigint, datos jsonb, logo bytea
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    guardada bigint;
    original text;
    habilitada boolean;
    revision_vigente bigint;
BEGIN
    IF accion IN ('alta','edicion') AND (datos->>'moneda' NOT IN ('DOP','USD')
        OR accion='alta' AND datos->>'moneda' IS NULL) THEN
        RAISE EXCEPTION 'Moneda no admitida' USING ERRCODE='PI006';
    END IF;
    IF accion = 'edicion' AND objetivo IS NOT NULL THEN
        PERFORM pg_advisory_xact_lock(hashtextextended('catalogo:' || objetivo::text, 0));
        IF datos->'moneda'='null'::jsonb THEN
            IF coalesce(current_setting('pacc.tenant_id',true),'') NOT IN ('0',objetivo::text) THEN
                RAISE insufficient_privilege;
            END IF;
            SELECT i.activa,c.revision,e.moneda INTO habilitada,revision_vigente,original
            FROM pacc.institucion i JOIN pacc.configuracion c USING (tenant_id)
            LEFT JOIN pacc.ejercicio e ON e.tenant_id=i.tenant_id AND e.anio=(datos->>'anio')::smallint
            WHERE i.tenant_id=objetivo AND c.vigente FOR UPDATE OF i,c;
            IF NOT FOUND THEN RAISE no_data_found; END IF;
            IF NOT habilitada THEN RAISE insufficient_privilege; END IF;
            IF revision_vigente IS DISTINCT FROM esperada THEN
                RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PI001';
            END IF;
            IF original IS NULL THEN
                RAISE EXCEPTION 'El ejercicio nuevo requiere moneda' USING ERRCODE='PI006';
            END IF;
            datos := jsonb_set(datos,'{moneda}',to_jsonb(original));
        END IF;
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

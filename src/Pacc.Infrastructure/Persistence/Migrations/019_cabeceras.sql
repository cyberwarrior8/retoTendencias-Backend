-- BE-03-01. Las revisiones y sus líneas permanecen inmutables. La referencia recupera
-- la revisión confirmada por el mismo sujeto aunque ya se haya guardado otra posterior.
CREATE TABLE pacc.operacion_cabecera (
    tenant_id bigint NOT NULL,
    sujeto text NOT NULL CHECK (btrim(sujeto)<>''),
    referencia uuid NOT NULL,
    solicitud jsonb NOT NULL,
    ejercicio_id bigint NOT NULL,
    requerimiento_id text NOT NULL,
    revision bigint NOT NULL,
    PRIMARY KEY (tenant_id,sujeto,referencia),
    FOREIGN KEY (tenant_id,ejercicio_id,requerimiento_id,revision) REFERENCES pacc.revision_requerimiento
);
ALTER TABLE pacc.operacion_cabecera ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.operacion_cabecera FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.operacion_cabecera TO pacc_app;

-- Solo identificadores, estado y conteos. Las futuras columnas de texto libre quedan excluidas.
CREATE FUNCTION pacc.campos_cabecera(v pacc.revision_requerimiento) RETURNS jsonb
LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
    SELECT jsonb_build_object('revision',v.revision,'estado',v.estado,'numeroLineas',v.numero_lineas,
        'proyectoId',v.proyecto_id,'fuenteId',v.fuente_id,'areaId',v.area_id,'responsableId',v.responsable_id)
$$;
REVOKE ALL ON FUNCTION pacc.campos_cabecera(pacc.revision_requerimiento) FROM PUBLIC;

CREATE FUNCTION pacc.guardar_cabecera(
    institucion bigint, operador text, departamento bigint, objetivo text, esperada bigint, operacion uuid,
    ejercicio bigint, anio_fiscal integer, periodo bigint, proyecto bigint, fuente bigint, area bigint, responsable bigint
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    intento jsonb;
    previa pacc.operacion_cabecera;
    cabecera pacc.requerimiento;
    anterior pacc.revision_requerimiento;
    guardada pacc.revision_requerimiento;
    contexto jsonb;
BEGIN
    IF institucion IS NULL OR departamento IS NULL OR
       current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    intento := jsonb_build_array(departamento,objetivo,esperada,ejercicio,anio_fiscal,periodo,proyecto,fuente,area,responsable);
    PERFORM pg_advisory_xact_lock(hashtextextended('cabecera:'||institucion::text||':'||operacion::text,0));
    SELECT * INTO previa FROM pacc.operacion_cabecera
    WHERE tenant_id=institucion AND sujeto=operador AND referencia=operacion;
    IF FOUND THEN
        IF previa.solicitud IS DISTINCT FROM intento THEN
            RAISE EXCEPTION 'Otra operación confirmada' USING ERRCODE='PH001';
        END IF;
        RETURN;
    END IF;

    IF objetivo IS NOT NULL THEN
        SELECT * INTO cabecera FROM pacc.requerimiento
        WHERE tenant_id=institucion AND requerimiento_id=objetivo AND departamento_id=departamento FOR UPDATE;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        IF (cabecera.ejercicio_id,cabecera.periodo_id) IS DISTINCT FROM (ejercicio,periodo) THEN
            RAISE EXCEPTION 'Vínculo fiscal fijo' USING ERRCODE='PH002', COLUMN='periodoId';
        END IF;
        SELECT * INTO STRICT anterior FROM pacc.revision_requerimiento
        WHERE tenant_id=institucion AND ejercicio_id=ejercicio AND requerimiento_id=objetivo
        ORDER BY revision DESC LIMIT 1;
        IF anterior.revision IS DISTINCT FROM esperada THEN
            RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PH003';
        END IF;
        IF anterior.estado<>'borrador' THEN
            RAISE EXCEPTION 'No es borrador' USING ERRCODE='PH004';
        END IF;
    ELSIF esperada IS NOT NULL THEN
        RAISE EXCEPTION 'Alta con revisión' USING ERRCODE='PH002', COLUMN='revisionEsperada';
    END IF;

    -- Los bloqueos permanecen hasta confirmar tanto la revisión como su auditoría.
    PERFORM pacc.exigir_periodo_abierto(institucion,ejercicio,periodo);
    PERFORM FROM pacc.ejercicio e WHERE tenant_id=institucion AND ejercicio_id=ejercicio AND anio=anio_fiscal FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Año incompatible' USING ERRCODE='PH002', COLUMN='anio'; END IF;
    PERFORM FROM pacc.organizacion WHERE tenant_id=institucion AND nodo_id=departamento
        AND tipo='departamento' AND activa FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Departamento no disponible' USING ERRCODE='PH002', COLUMN='departamentoId'; END IF;
    IF proyecto IS NOT NULL THEN
        PERFORM FROM pacc.proyecto p WHERE tenant_id=institucion AND ejercicio_id=ejercicio
            AND proyecto_id=proyecto AND activo FOR SHARE;
        IF NOT FOUND THEN RAISE EXCEPTION 'Proyecto no disponible' USING ERRCODE='PH002', COLUMN='proyectoId'; END IF;
    END IF;
    IF fuente IS NOT NULL THEN
        PERFORM FROM pacc.fuente f WHERE tenant_id=institucion AND ejercicio_id=ejercicio
            AND fuente_id=fuente AND activo FOR SHARE;
        IF NOT FOUND THEN RAISE EXCEPTION 'Fuente no disponible' USING ERRCODE='PH002', COLUMN='fuenteId'; END IF;
    END IF;
    IF area IS NOT NULL THEN
        PERFORM FROM pacc.organizacion a JOIN pacc.organizacion u ON (u.tenant_id,u.nodo_id)=(a.tenant_id,a.padre_id)
        WHERE a.tenant_id=institucion AND a.tipo='area' AND a.nodo_id=area AND a.activa
            AND u.activa AND u.padre_id=departamento FOR SHARE OF u,a;
        IF NOT FOUND THEN RAISE EXCEPTION 'Área no disponible' USING ERRCODE='PH002', COLUMN='areaId'; END IF;
    END IF;
    IF responsable IS NOT NULL THEN
        PERFORM FROM pacc.usuario WHERE tenant_id=institucion AND usuario_id=responsable
            AND departamento_id=departamento AND estado='activo' AND pendiente IS NULL FOR SHARE;
        IF NOT FOUND THEN RAISE EXCEPTION 'Responsable no disponible' USING ERRCODE='PH002', COLUMN='responsableId'; END IF;
    END IF;

    IF objetivo IS NULL THEN
        INSERT INTO pacc.requerimiento(tenant_id,ejercicio_id,periodo_id,departamento_id,creador)
        VALUES (institucion,ejercicio,periodo,departamento,operador) RETURNING * INTO cabecera;
    END IF;
    INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,numero_lineas,
        proyecto_id,fuente_id,area_id,responsable_id,sujeto)
    VALUES (institucion,ejercicio,cabecera.requerimiento_id,coalesce(anterior.revision,0)+1,
        coalesce(anterior.numero_lineas,0),proyecto,fuente,area,responsable,operador)
    RETURNING * INTO guardada;
    IF anterior.numero_lineas>0 THEN
        -- Conservar claves y datos de entrada, incluidos rubro y la versión histórica del catálogo.
        -- PostgreSQL vuelve a calcular los importes generados con la misma precisión de 017.
        INSERT INTO pacc.linea_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,linea_id,
            codigo_insumo,revision_insumo,descripcion_tecnica,precio_unitario,cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4,rubro)
        SELECT tenant_id,ejercicio_id,requerimiento_id,guardada.revision,linea_id,
            codigo_insumo,revision_insumo,descripcion_tecnica,precio_unitario,cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4,rubro
        FROM pacc.linea_requerimiento
        WHERE tenant_id=institucion AND ejercicio_id=ejercicio AND requerimiento_id=objetivo AND revision=anterior.revision;
    END IF;
    INSERT INTO pacc.operacion_cabecera VALUES
        (institucion,operador,operacion,intento,ejercicio,cabecera.requerimiento_id,guardada.revision);
    contexto := jsonb_build_object('departamentoId',departamento,'periodoId',periodo,'ejercicioId',ejercicio);
    PERFORM pacc.auditar(institucion,operador,CASE WHEN objetivo IS NULL THEN 'crear' ELSE 'editar' END,
        'requerimiento',cabecera.requerimiento_id,guardada.revision,
        CASE WHEN objetivo IS NOT NULL THEN contexto || pacc.campos_cabecera(anterior) END,
        contexto || pacc.campos_cabecera(guardada));
END $$;
REVOKE ALL ON FUNCTION pacc.guardar_cabecera(bigint,text,bigint,text,bigint,uuid,bigint,integer,bigint,bigint,bigint,bigint,bigint)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.guardar_cabecera(bigint,text,bigint,text,bigint,uuid,bigint,integer,bigint,bigint,bigint,bigint,bigint)
    TO pacc_app;

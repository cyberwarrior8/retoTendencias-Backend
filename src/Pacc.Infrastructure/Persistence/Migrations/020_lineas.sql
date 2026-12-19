-- BE-03-02. La confirmación conserva el orden de entrada y la revisión de cada reemplazo.
CREATE TABLE pacc.operacion_lineas (
    tenant_id bigint NOT NULL,
    sujeto text NOT NULL CHECK (btrim(sujeto)<>''),
    referencia uuid NOT NULL,
    ejercicio_id bigint NOT NULL,
    requerimiento_id text NOT NULL,
    revision bigint NOT NULL,
    huella text NOT NULL,
    orden uuid[] NOT NULL,
    PRIMARY KEY (tenant_id,sujeto,referencia),
    UNIQUE (tenant_id,requerimiento_id,revision),
    FOREIGN KEY (tenant_id,ejercicio_id,requerimiento_id,revision) REFERENCES pacc.revision_requerimiento
);
ALTER TABLE pacc.operacion_lineas ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.operacion_lineas FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.operacion_lineas TO pacc_app;

-- Una referencia que era válida al capturar la cabecera puede cambiar entre revisiones.
-- Mantener las mismas condiciones que 019 y los bloqueos hasta confirmar la nueva revisión.
CREATE FUNCTION pacc.validar_referencias_captura(institucion bigint, ejercicio bigint, departamento bigint,
    proyecto bigint, fuente bigint, area bigint, responsable bigint)
RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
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
END $$;
REVOKE ALL ON FUNCTION pacc.validar_referencias_captura(bigint,bigint,bigint,bigint,bigint,bigint,bigint) FROM PUBLIC;

CREATE FUNCTION pacc.guardar_lineas(institucion bigint, operador text, departamento bigint,
    objetivo text, esperada bigint, operacion uuid, firma text, entrada jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    cabecera pacc.requerimiento;
    previa pacc.operacion_lineas;
    anterior pacc.revision_requerimiento;
    guardada pacc.revision_requerimiento;
    hoy date;
    fallo record;
    claves uuid[];
    total_previo numeric;
    total numeric;
BEGIN
    IF institucion IS NULL OR departamento IS NULL OR
       current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('lineas:'||institucion::text||':'||operacion::text,0));
    SELECT * INTO cabecera FROM pacc.requerimiento
    WHERE tenant_id=institucion AND departamento_id=departamento AND requerimiento_id=objetivo FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    SELECT * INTO previa FROM pacc.operacion_lineas
    WHERE tenant_id=institucion AND sujeto=operador AND referencia=operacion;
    IF FOUND THEN
        IF (previa.requerimiento_id,previa.revision-1,previa.huella) IS DISTINCT FROM (objetivo,esperada,firma) THEN
            RAISE EXCEPTION 'Otra operación confirmada' USING ERRCODE='PH001';
        END IF;
        RETURN;
    END IF;
    SELECT * INTO STRICT anterior FROM pacc.revision_requerimiento
    WHERE tenant_id=institucion AND ejercicio_id=cabecera.ejercicio_id AND requerimiento_id=objetivo
    ORDER BY revision DESC LIMIT 1;
    IF anterior.revision IS DISTINCT FROM esperada THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PH003';
    END IF;
    IF anterior.estado<>'borrador' THEN
        RAISE EXCEPTION 'No es borrador' USING ERRCODE='PH004';
    END IF;
    -- La importación y la edición de catálogo toman esta misma clave en modo exclusivo.
    PERFORM pg_advisory_xact_lock_shared(hashtextextended('catalogo:'||institucion::text,0));
    PERFORM pacc.exigir_periodo_abierto(institucion,cabecera.ejercicio_id,cabecera.periodo_id);
    PERFORM pacc.validar_referencias_captura(institucion,cabecera.ejercicio_id,departamento,
        anterior.proyecto_id,anterior.fuente_id,anterior.area_id,anterior.responsable_id);

    -- Mismo corte que catalogo_en. Dentro del definidor limitar la búsqueda desde el inicio
    -- a los códigos solicitados de esta institución y retener los tres maestros activos.
    hoy := (clock_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date;
    WITH solicitadas AS (
        SELECT * FROM jsonb_to_recordset(entrada) AS x(posicion integer,linea_id uuid,codigo_insumo text,
            revision_insumo bigint,codigo_unspsc text,codigo_auxiliar text,codigo_unidad text)
    ), vigentes AS (
        SELECT i.codigo_insumo,i.revision,i.codigo_unspsc,i.codigo_auxiliar,i.codigo_unidad
        FROM (SELECT DISTINCT codigo_insumo FROM solicitadas) c
        CROSS JOIN LATERAL (
            SELECT * FROM pacc.insumo s
            WHERE s.tenant_id=institucion AND s.codigo_insumo=c.codigo_insumo AND s.vigente_desde<=hoy
            ORDER BY s.vigente_desde DESC,s.revision DESC LIMIT 1
        ) i
        JOIN pacc.unspsc u USING (tenant_id,codigo_unspsc)
        JOIN pacc.auxiliares_presupuestarios a USING (tenant_id,codigo_auxiliar)
        JOIN pacc.unidades_medida m USING (tenant_id,codigo_unidad)
        WHERE i.estado='ACTIVO' AND u.activo AND a.activo AND m.activo
        FOR SHARE OF u,a,m
    ), comprobacion AS (
        SELECT x.posicion,
            CASE WHEN x.linea_id IS NOT NULL AND l.linea_id IS NULL THEN 'lineaId'
                 WHEN i.revision IS NULL THEN 'codigoInsumo'
                 WHEN i.revision IS DISTINCT FROM x.revision_insumo THEN 'revisionInsumo'
                 WHEN x.codigo_unspsc IS NOT NULL AND x.codigo_unspsc<>i.codigo_unspsc THEN 'codigoUnspsc'
                 WHEN x.codigo_auxiliar IS NOT NULL AND x.codigo_auxiliar<>i.codigo_auxiliar THEN 'codigoAuxiliar'
                 WHEN x.codigo_unidad IS NOT NULL AND x.codigo_unidad<>i.codigo_unidad THEN 'codigoUnidad'
            END AS campo
        FROM solicitadas x
        LEFT JOIN pacc.linea_requerimiento l ON l.tenant_id=institucion AND l.ejercicio_id=cabecera.ejercicio_id
            AND l.requerimiento_id=objetivo AND l.revision=esperada AND l.linea_id=x.linea_id
        LEFT JOIN vigentes i ON i.codigo_insumo=x.codigo_insumo
    )
    SELECT * INTO fallo FROM comprobacion WHERE campo IS NOT NULL ORDER BY posicion LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'Línea no disponible'
            USING ERRCODE=CASE fallo.campo WHEN 'lineaId' THEN 'PL001' WHEN 'codigoInsumo' THEN 'PL002'
                WHEN 'revisionInsumo' THEN 'PL003' ELSE 'PL004' END,
            COLUMN=format('lineas[%s].%s',fallo.posicion,fallo.campo);
    END IF;

    SELECT coalesce(array_agg(coalesce(linea_id,gen_random_uuid()) ORDER BY posicion),'{}')
    INTO claves FROM jsonb_to_recordset(entrada) AS x(posicion integer,linea_id uuid);
    SELECT coalesce(sum(importe_anual),0) INTO total_previo FROM pacc.linea_requerimiento
    WHERE tenant_id=institucion AND ejercicio_id=cabecera.ejercicio_id AND requerimiento_id=objetivo AND revision=esperada;
    INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,numero_lineas,
        proyecto_id,fuente_id,area_id,responsable_id,sujeto)
    VALUES (institucion,cabecera.ejercicio_id,objetivo,esperada+1,cardinality(claves),
        anterior.proyecto_id,anterior.fuente_id,anterior.area_id,anterior.responsable_id,operador)
    RETURNING * INTO guardada;

    -- Los tres derivados se leen por la clave histórica y los importes los genera 017.
    WITH nuevas AS (
        INSERT INTO pacc.linea_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,linea_id,
            codigo_insumo,revision_insumo,rubro,descripcion_tecnica,precio_unitario,cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4)
        SELECT institucion,cabecera.ejercicio_id,objetivo,guardada.revision,claves[x.posicion+1],
            x.codigo_insumo,x.revision_insumo,x.rubro,x.descripcion_tecnica,x.precio_unitario,
            x.cantidad_t1,x.cantidad_t2,x.cantidad_t3,x.cantidad_t4
        FROM jsonb_to_recordset(entrada) AS x(posicion integer,codigo_insumo text,revision_insumo bigint,
            rubro text,descripcion_tecnica text,precio_unitario numeric,cantidad_t1 numeric,cantidad_t2 numeric,
            cantidad_t3 numeric,cantidad_t4 numeric)
        RETURNING importe_anual
    )
    SELECT coalesce(sum(importe_anual),0) INTO total FROM nuevas;
    IF total IS DISTINCT FROM (SELECT coalesce(sum(importe_anual),0)
        FROM jsonb_to_recordset(entrada) AS x(importe_anual numeric)) THEN
        RAISE EXCEPTION 'Los cálculos no concilian' USING ERRCODE='22003';
    END IF;
    INSERT INTO pacc.operacion_lineas VALUES
        (institucion,operador,operacion,cabecera.ejercicio_id,objetivo,guardada.revision,firma,claves);
    PERFORM pacc.auditar(institucion,operador,'guardar_lineas','requerimiento',objetivo,guardada.revision,
        pacc.campos_cabecera(anterior) || jsonb_build_object('montoAnual',total_previo,'departamentoId',departamento),
        pacc.campos_cabecera(guardada) || jsonb_build_object('montoAnual',total,'departamentoId',departamento));
END $$;
REVOKE ALL ON FUNCTION pacc.guardar_lineas(bigint,text,bigint,text,bigint,uuid,text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.guardar_lineas(bigint,text,bigint,text,bigint,uuid,text,jsonb) TO pacc_app;

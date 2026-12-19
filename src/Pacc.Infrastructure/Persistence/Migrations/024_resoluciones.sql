-- BE-04-02. Conservar el estado al editar una observación. La respuesta explícita
-- y el reenvío son acciones separadas. Se guardan los cuerpos originales sin
-- permisos de ejecución para poder deshacer el despliegue sin reescribir 019 y 020.
ALTER FUNCTION pacc.guardar_cabecera(bigint,text,bigint,text,bigint,uuid,bigint,integer,bigint,bigint,bigint,bigint,bigint) RENAME TO guardar_cabecera_019;
REVOKE ALL ON FUNCTION pacc.guardar_cabecera_019(bigint,text,bigint,text,bigint,uuid,bigint,integer,bigint,bigint,bigint,bigint,bigint) FROM pacc_app;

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
        IF anterior.estado IN ('observado','corregido') THEN
            PERFORM pacc.exigir_sujeto_unico(institucion,operador);
        END IF;
        IF anterior.estado NOT IN ('borrador','observado','corregido') THEN
            RAISE EXCEPTION 'No admite ediciones' USING ERRCODE='PH004';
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
    INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,estado,numero_lineas,
        proyecto_id,fuente_id,area_id,responsable_id,sujeto)
    VALUES (institucion,ejercicio,cabecera.requerimiento_id,coalesce(anterior.revision,0)+1,
        CASE WHEN anterior.estado='corregido' THEN 'observado' ELSE coalesce(anterior.estado,'borrador') END,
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

ALTER FUNCTION pacc.guardar_lineas(bigint,text,bigint,text,bigint,uuid,text,jsonb) RENAME TO guardar_lineas_020;
REVOKE ALL ON FUNCTION pacc.guardar_lineas_020(bigint,text,bigint,text,bigint,uuid,text,jsonb) FROM pacc_app;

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
    IF anterior.estado IN ('observado','corregido') THEN
        PERFORM pacc.exigir_sujeto_unico(institucion,operador);
    END IF;
    IF anterior.estado NOT IN ('borrador','observado','corregido') THEN
        RAISE EXCEPTION 'No admite ediciones' USING ERRCODE='PH004';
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
    INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,estado,numero_lineas,
        proyecto_id,fuente_id,area_id,responsable_id,sujeto)
    VALUES (institucion,cabecera.ejercicio_id,objetivo,esperada+1,
        CASE WHEN anterior.estado='corregido' THEN 'observado' ELSE anterior.estado END,cardinality(claves),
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

CREATE FUNCTION pacc.resolver_revision(institucion bigint,operador text,departamento bigint,objetivo text,
    esperada bigint,operacion uuid,comentario text,actuar text,perfil text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    r pacc.requerimiento;
    v pacc.revision_requerimiento;
    observada pacc.revision_requerimiento;
    previa pacc.transicion_requerimiento;
    total numeric;
    destino text;
    permiso text;
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text
        OR perfil IS NULL OR actuar IS NULL OR perfil NOT IN ('director','presupuesto','planificador')
        OR actuar NOT IN ('Observar','Rechazar','Corregir')
        OR (perfil='planificador')<>(actuar='Corregir')
        OR (perfil='presupuesto')<>(departamento IS NULL) THEN
        RAISE insufficient_privilege;
    END IF;
    permiso := CASE actuar WHEN 'Corregir' THEN 'requerimientos.editar'
        WHEN 'Observar' THEN 'aprobaciones.observar' ELSE 'aprobaciones.rechazar' END;
    PERFORM pg_advisory_xact_lock(hashtextextended('transicion:'||institucion::text||':'||operacion::text,0));
    SELECT * INTO r FROM pacc.requerimiento
    WHERE tenant_id=institucion AND (departamento IS NULL OR departamento_id=departamento)
        AND requerimiento_id=objetivo FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    SELECT * INTO STRICT v FROM pacc.revision_requerimiento
    WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id AND requerimiento_id=objetivo
    ORDER BY revision DESC LIMIT 1;

    PERFORM pacc.exigir_sujeto_unico(institucion,operador);
    PERFORM FROM pacc.usuario u
        WHERE u.tenant_id=institucion AND u.sujeto=operador AND u.rol=perfil
          AND u.estado='activo' AND u.pendiente IS NULL AND (departamento IS NULL OR u.departamento_id=departamento)
          AND permiso=ANY(u.permisos) AND 'requerimientos.consultar'=ANY(u.permisos)
          AND (perfil='planificador' OR 'aprobaciones.consultar'=ANY(u.permisos)) FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    IF perfil='director' THEN
        PERFORM pacc.exigir_director_area(institucion,departamento,v.area_id,operador);
    END IF;
    SELECT * INTO previa FROM pacc.transicion_requerimiento
    WHERE tenant_id=institucion AND sujeto=operador AND referencia=operacion;
    IF FOUND THEN
        IF (previa.requerimiento_id,previa.revision-1,previa.accion,previa.motivo)
            IS DISTINCT FROM (objetivo,esperada,actuar,comentario) THEN
            RAISE EXCEPTION 'La operación ya existe' USING ERRCODE='PH001';
        END IF;
        RETURN;
    END IF;
    IF v.revision IS DISTINCT FROM esperada THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PH003';
    END IF;
    IF v.estado<>(CASE perfil WHEN 'director' THEN 'en_revision'
        WHEN 'presupuesto' THEN 'aprobado_area' ELSE 'observado' END) THEN
        RAISE EXCEPTION 'Transición no disponible' USING ERRCODE='PT001';
    END IF;
    PERFORM pacc.exigir_periodo_abierto(institucion,r.ejercicio_id,r.periodo_id);
    -- En particular, no cerrar ni devolver expedientes con una reserva histórica
    -- sin resolver. Solo una decisión institucional puede habilitar su liberación.
    IF EXISTS (SELECT FROM pacc.operacion_presupuestaria o WHERE o.tenant_id=institucion
        AND o.ejercicio_id=r.ejercicio_id AND o.requerimiento_id=objetivo) THEN
        RAISE EXCEPTION 'Reserva pendiente de conciliación' USING ERRCODE='PT006';
    END IF;
    -- La revisión histórica puede referirse a un usuario trasladado desde el envío.
    IF v.responsable_id IS NOT NULL THEN
        PERFORM FROM pacc.usuario u WHERE u.tenant_id=institucion AND u.usuario_id=v.responsable_id
            AND u.departamento_id=r.departamento_id FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Responsable trasladado' USING ERRCODE='PH002',COLUMN='responsableId';
        END IF;
    END IF;
    IF actuar='Corregir' THEN
        SELECT h.* INTO observada FROM pacc.transicion_requerimiento t
        JOIN pacc.revision_requerimiento h USING (tenant_id,ejercicio_id,requerimiento_id,revision)
        WHERE t.tenant_id=institucion AND t.ejercicio_id=r.ejercicio_id AND t.requerimiento_id=objetivo
            AND t.accion='Observar' AND h.estado='observado' ORDER BY t.revision DESC LIMIT 1;
        IF NOT FOUND THEN RAISE EXCEPTION 'Observación ausente' USING ERRCODE='PT001'; END IF;
        -- Comparar datos, no UUID de líneas, posiciones ni número de guardados.
        -- Igual cardinalidad y diferencia multiconjunto vacía implican el mismo detalle.
        IF nullif(btrim(comentario),'') IS NULL AND
            (v.proyecto_id,v.fuente_id,v.area_id,v.responsable_id,v.numero_lineas) IS NOT DISTINCT FROM
            (observada.proyecto_id,observada.fuente_id,observada.area_id,observada.responsable_id,observada.numero_lineas)
            AND NOT EXISTS (
                SELECT codigo_insumo,revision_insumo,rubro,descripcion_tecnica,precio_unitario,
                    cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4 FROM pacc.linea_requerimiento
                WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id AND requerimiento_id=objetivo
                    AND revision=v.revision
                EXCEPT ALL
                SELECT codigo_insumo,revision_insumo,rubro,descripcion_tecnica,precio_unitario,
                    cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4 FROM pacc.linea_requerimiento
                WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id AND requerimiento_id=objetivo
                    AND revision=observada.revision
            ) THEN
            RAISE EXCEPTION 'Explique la respuesta' USING ERRCODE='PT005';
        END IF;
        destino := 'corregido';
    ELSE
        IF nullif(btrim(comentario),'') IS NULL THEN
            RAISE EXCEPTION 'Escriba el motivo' USING ERRCODE='PT005';
        END IF;
        destino := CASE actuar WHEN 'Observar' THEN 'observado' ELSE 'rechazado' END;
    END IF;
    SELECT coalesce(sum(importe_anual),0) INTO total FROM pacc.linea_requerimiento
    WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id AND requerimiento_id=objetivo AND revision=esperada;
    PERFORM pacc.exigir_periodo_abierto(institucion,r.ejercicio_id,r.periodo_id);
    PERFORM pacc.registrar_transicion(r,v,operador,operacion,actuar,destino,comentario,total);
END $$;
REVOKE ALL ON FUNCTION pacc.resolver_revision(bigint,text,bigint,text,bigint,uuid,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.resolver_revision(bigint,text,bigint,text,bigint,uuid,text,text,text) TO pacc_app;

-- Aplicar el ámbito al estado actual antes de mostrar la cronología o las líneas.
CREATE FUNCTION pacc.puede_consultar_revision(institucion bigint,departamento bigint,area bigint,objetivo text,perfil text,operador text)
RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    SELECT pacc.sujeto_unico(institucion,operador) AND CASE perfil
        WHEN 'planificador' THEN true
        WHEN 'director' THEN pacc.dirige_area(institucion,departamento,area,operador)
        WHEN 'presupuesto' THEN EXISTS (
            SELECT FROM pacc.transicion_requerimiento t WHERE t.tenant_id=institucion
              AND t.requerimiento_id=objetivo AND t.accion='AprobarArea')
        ELSE false END
$$;
REVOKE ALL ON FUNCTION pacc.puede_consultar_revision(bigint,bigint,bigint,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.puede_consultar_revision(bigint,bigint,bigint,text,text,text) TO pacc_app;

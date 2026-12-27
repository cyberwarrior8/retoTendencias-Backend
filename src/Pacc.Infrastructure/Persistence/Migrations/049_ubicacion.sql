-- PACC 07. Mantener el motivo de hasta 1 000 caracteres separado de su ubicación.
-- Las observaciones anteriores conservan el texto original sin inventar una ubicación.
ALTER TABLE pacc.transicion_requerimiento ADD COLUMN ubicacion text
    CHECK (ubicacion IS NULL OR (accion='Observar' AND length(ubicacion) BETWEEN 1 AND 80));

DROP FUNCTION pacc.resolver_revision(bigint,text,bigint,text,bigint,uuid,text,text,text);
DROP FUNCTION pacc.registrar_transicion(pacc.requerimiento,pacc.revision_requerimiento,text,uuid,text,text,text,numeric);

CREATE OR REPLACE FUNCTION pacc.registrar_transicion(r pacc.requerimiento,v pacc.revision_requerimiento,
    operador text,operacion uuid,actuar text,destino text,comentario text,total numeric,ubicacion text DEFAULT NULL)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    nueva pacc.revision_requerimiento;
    contexto jsonb;
BEGIN
    INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,estado,numero_lineas,
        proyecto_id,fuente_id,area_id,responsable_id,sujeto)
    VALUES (r.tenant_id,r.ejercicio_id,r.requerimiento_id,v.revision+1,destino,v.numero_lineas,
        v.proyecto_id,v.fuente_id,v.area_id,v.responsable_id,operador)
    RETURNING * INTO nueva;
    INSERT INTO pacc.linea_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,linea_id,
        codigo_insumo,revision_insumo,rubro,descripcion_tecnica,precio_unitario,cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4)
    SELECT tenant_id,ejercicio_id,requerimiento_id,nueva.revision,linea_id,
        codigo_insumo,revision_insumo,rubro,descripcion_tecnica,precio_unitario,cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4
    FROM pacc.linea_requerimiento WHERE tenant_id=r.tenant_id AND ejercicio_id=r.ejercicio_id
        AND requerimiento_id=r.requerimiento_id AND revision=v.revision;
    INSERT INTO pacc.transicion_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,
        sujeto,referencia,accion,motivo,monto,ubicacion)
    VALUES (r.tenant_id,r.ejercicio_id,r.requerimiento_id,nueva.revision,operador,operacion,actuar,comentario,total,ubicacion);
    contexto := jsonb_build_object('periodoId',r.periodo_id,'departamentoId',r.departamento_id,'montoAnual',total);
    PERFORM pacc.auditar(r.tenant_id,operador,actuar,'requerimiento',r.requerimiento_id,nueva.revision,
        contexto || pacc.campos_cabecera(v),contexto || pacc.campos_cabecera(nueva));
END $$;

REVOKE ALL ON FUNCTION pacc.registrar_transicion(pacc.requerimiento,pacc.revision_requerimiento,text,uuid,text,text,text,numeric,text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION pacc.resolver_revision(institucion bigint,operador text,departamento bigint,objetivo text,
    esperada bigint,operacion uuid,comentario text,actuar text,perfil text,
    seccion text,linea integer,trimestre integer)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    r pacc.requerimiento;
    v pacc.revision_requerimiento;
    observada pacc.revision_requerimiento;
    previa pacc.transicion_requerimiento;
    total numeric;
    destino text;
    permiso text;
    lugar text;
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
    IF actuar='Observar' THEN
        IF comentario IS NULL OR comentario !~ '[^[:space:]]' OR length(comentario)>1000 THEN
            RAISE EXCEPTION 'Explique la corrección' USING ERRCODE='PT005';
        END IF;
        lugar := CASE
            WHEN seccion='cabecera' AND linea IS NULL AND trimestre IS NULL THEN 'Cabecera'
            WHEN seccion='linea' AND linea BETWEEN 1 AND 5000 AND trimestre IS NULL THEN 'Línea ' || linea
            WHEN seccion='cantidad' AND linea BETWEEN 1 AND 5000 AND trimestre BETWEEN 1 AND 4
                THEN 'Línea ' || linea || ', cantidad del T' || trimestre
            END;
        IF lugar IS NULL THEN
            RAISE EXCEPTION 'Indique qué debe corregirse' USING ERRCODE='PT007';
        END IF;
    ELSIF seccion IS NOT NULL OR linea IS NOT NULL OR trimestre IS NOT NULL THEN
        RAISE EXCEPTION 'La acción no admite una ubicación' USING ERRCODE='PT007';
    END IF;
    SELECT * INTO previa FROM pacc.transicion_requerimiento
    WHERE tenant_id=institucion AND sujeto=operador AND referencia=operacion;
    IF FOUND THEN
        IF (previa.requerimiento_id,previa.revision-1,previa.accion,previa.motivo,previa.ubicacion)
            IS DISTINCT FROM (objetivo,esperada,actuar,comentario,lugar) THEN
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
    IF linea IS NOT NULL AND linea>v.numero_lineas THEN
        RAISE EXCEPTION 'La línea no existe en la revisión' USING ERRCODE='PT007';
    END IF;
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
    PERFORM pacc.registrar_transicion(r,v,operador,operacion,actuar,destino,comentario,total,lugar);
END $$;

REVOKE ALL ON FUNCTION pacc.resolver_revision(bigint,text,bigint,text,bigint,uuid,text,text,text,text,integer,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.resolver_revision(bigint,text,bigint,text,bigint,uuid,text,text,text,text,integer,integer) TO pacc_app;

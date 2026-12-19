-- BE-04-04. Solo una aprobación de Presupuesto puede invocar la reserva de 009 desde la API.
REVOKE EXECUTE ON FUNCTION pacc.reservar_presupuesto(bigint,bigint,text,bigint,bigint,bigint,text,bigint,numeric,text,text)
    FROM pacc_app;

CREATE FUNCTION pacc.aprobar_presupuesto(institucion bigint,operador text,departamento bigint,objetivo text,
    esperada bigint,operacion uuid,comentario text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    r pacc.requerimiento;
    v pacc.revision_requerimiento;
    previa pacc.transicion_requerimiento;
    total numeric;
    divisa text;
    nivel text;
BEGIN
    IF institucion IS NULL OR departamento IS NOT NULL OR
        current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('transicion:'||institucion::text||':'||operacion::text,0));
    SELECT * INTO STRICT r FROM pacc.requerimiento
    WHERE tenant_id=institucion AND requerimiento_id=objetivo FOR UPDATE;
    PERFORM FROM pacc.institucion i WHERE i.tenant_id=institucion AND i.activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    PERFORM pacc.exigir_sujeto_unico(institucion,operador);
    IF NOT EXISTS (
        SELECT FROM pacc.usuario c JOIN pacc.rol_delegable p USING (rol)
        WHERE c.tenant_id=institucion AND c.sujeto=operador AND c.rol='presupuesto' AND p.ambito='institucion'
            AND c.estado='activo' AND c.pendiente IS NULL AND c.permisos <@ p.permisos
            AND c.permisos @> ARRAY['requerimientos.consultar','aprobaciones.consultar','aprobaciones.aprobar_presupuesto']
    ) THEN
        RAISE insufficient_privilege;
    END IF;

    -- El recibo autorizado sigue disponible después de cerrar el periodo o agotar el saldo.
    SELECT * INTO previa FROM pacc.transicion_requerimiento
    WHERE tenant_id=institucion AND sujeto=operador AND referencia=operacion;
    IF FOUND THEN
        IF (previa.requerimiento_id,previa.revision-1,previa.accion,previa.motivo)
            IS DISTINCT FROM (objetivo,esperada,'AprobarPresupuesto'::text,comentario) THEN
            RAISE EXCEPTION 'La operación ya existe' USING ERRCODE='PH001';
        END IF;
        RETURN;
    END IF;
    SELECT * INTO STRICT v FROM pacc.revision_requerimiento
    WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id AND requerimiento_id=objetivo
    ORDER BY revision DESC LIMIT 1;
    IF v.revision IS DISTINCT FROM esperada THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PH003';
    END IF;
    IF v.estado<>'aprobado_area' THEN
        RAISE EXCEPTION 'Transición no disponible' USING ERRCODE='PT001';
    END IF;
    SELECT sum(importe_anual) INTO total FROM pacc.linea_requerimiento
    WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id AND requerimiento_id=objetivo AND revision=v.revision;
    IF coalesce(total,0)<=0 THEN
        RAISE EXCEPTION 'Detalle incompleto' USING ERRCODE='PT003';
    END IF;
    IF NOT EXISTS (
        SELECT FROM pacc.transicion_requerimiento t JOIN pacc.revision_requerimiento h
            ON (h.tenant_id,h.ejercicio_id,h.requerimiento_id,h.revision)
                =(t.tenant_id,t.ejercicio_id,t.requerimiento_id,t.revision-1)
        WHERE t.tenant_id=institucion AND t.ejercicio_id=r.ejercicio_id AND t.requerimiento_id=objetivo
            AND t.revision=v.revision AND h.estado='en_revision' AND t.accion='AprobarArea'
            AND t.sujeto=v.sujeto AND t.monto=total
    ) THEN
        RAISE EXCEPTION 'Falta la aprobación de área' USING ERRCODE='PT001';
    END IF;
    IF EXISTS (SELECT FROM pacc.operacion_presupuestaria
               WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id AND requerimiento_id=objetivo) THEN
        RAISE EXCEPTION 'Reserva sin transición asociada' USING ERRCODE='P9004';
    END IF;
    PERFORM pacc.exigir_periodo_abierto(institucion,r.ejercicio_id,r.periodo_id);
    PERFORM pacc.validar_referencias_captura(institucion,r.ejercicio_id,r.departamento_id,
        v.proyecto_id,v.fuente_id,v.area_id,v.responsable_id);
    SELECT moneda INTO STRICT divisa FROM pacc.ejercicio
    WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id FOR SHARE;

    -- 009 adquiere directamente los bloqueos de escritura de los techos en orden estable.
    -- El movimiento refiere a la revisión de área que se sometió a Presupuesto.
    BEGIN
        PERFORM pacc.reservar_presupuesto(institucion,r.ejercicio_id,divisa,r.departamento_id,
            v.proyecto_id,v.fuente_id,objetivo,v.revision,total,operacion::text,operador);
    EXCEPTION
        WHEN SQLSTATE 'P9001' OR SQLSTATE 'P9002' THEN
            -- Npgsql oculta DETAIL. Exponer exclusivamente el nivel conocido en el campo de diagnóstico de 022.
            GET STACKED DIAGNOSTICS nivel=PG_EXCEPTION_DETAIL;
            RAISE EXCEPTION 'No se pudo reservar el importe' USING ERRCODE=SQLSTATE,
                COLUMN=CASE WHEN nivel IN ('INSTITUCIONAL','DEPARTAMENTAL','PROYECTO') THEN nivel ELSE 'aplicable' END;
        WHEN foreign_key_violation THEN
            RAISE EXCEPTION 'Ámbito no disponible' USING ERRCODE='PH002',COLUMN='ejercicioId';
    END;
    PERFORM pacc.exigir_periodo_abierto(institucion,r.ejercicio_id,r.periodo_id);
    PERFORM pacc.registrar_transicion(r,v,operador,operacion,'AprobarPresupuesto','aprobado_presupuesto',comentario,total);
END $$;

REVOKE ALL ON FUNCTION pacc.aprobar_presupuesto(bigint,text,bigint,text,bigint,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.aprobar_presupuesto(bigint,text,bigint,text,bigint,uuid,text) TO pacc_app;

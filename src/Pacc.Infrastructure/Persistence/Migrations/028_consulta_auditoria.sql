-- BE-09-05. No conceder SELECT sobre la bitácora ni devolver objetos libres.
CREATE FUNCTION pacc.campos_auditor(datos jsonb)
RETURNS jsonb LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog,pg_temp AS $$
    SELECT coalesce(jsonb_object_agg(k,v),'{}'::jsonb)
    FROM jsonb_each(datos) AS campos(k,v)
    WHERE CASE
        WHEN k IN ('revision','anio','ejercicioId','periodoId','departamentoId','proyectoId','fuenteId',
                   'areaId','numeroLineas','filas','montoAnual','monto','disponible','reservado','total')
            THEN jsonb_typeof(v) IN ('number','null')
        WHEN k IN ('activa','activo','tieneLogo') THEN jsonb_typeof(v) IN ('boolean','null')
        WHEN k='moneda' THEN v='null' OR jsonb_typeof(v)='string' AND (v #>> '{}') ~ '^[A-Z]{3}$'
        WHEN k='estado' THEN v='null' OR jsonb_typeof(v)='string' AND (v #>> '{}') IN
            ('activo','invitado','bloqueado','desactivado','ACTIVO','INACTIVO','abierto','cerrado',
             'suspendido','planificado','borrador','en_revision','observado','corregido','aprobado_area',
             'aprobado_presupuesto','rechazado','consolidado','aprobado_autoridad','publicado')
        WHEN k='rol' THEN v='null' OR jsonb_typeof(v)='string' AND (v #>> '{}') IN
            ('sin_rol','planificador','director','presupuesto','autoridad','consultor','auditor','administrador')
        ELSE false END
$$;

-- Sólo identificadores técnicos. No exponer correos ni cadenas libres heredadas.
CREATE FUNCTION pacc.identificador_auditor(valor text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog,pg_temp AS $$
    SELECT CASE WHEN valor ~ '^[a-zA-Z0-9_.:/-]{1,255}$' THEN valor ELSE '[restringido]' END
$$;

CREATE FUNCTION pacc.consultar_auditoria(institucion bigint,lector text,autor text,tipo text,
    desde timestamptz,hasta timestamptz,corte timestamptz,ultimo bigint,cantidad integer)
RETURNS TABLE(id bigint,actor text,instante timestamptz,accion text,entidad text,clave text,
    revision bigint,correlacion text,anterior jsonb,posterior jsonb,oculto_antes boolean,oculto_despues boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pacc.exigir_sujeto_unico(institucion,lector);
    PERFORM FROM pacc.usuario u JOIN pacc.institucion i USING (tenant_id)
    WHERE u.tenant_id=institucion AND i.activa AND u.sujeto=lector AND u.estado='activo' AND u.pendiente IS NULL
        AND u.rol='auditor' AND 'auditoria.consultar'=ANY(u.permisos) FOR SHARE OF u,i;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    IF cantidad IS NULL OR cantidad NOT BETWEEN 1 AND 101 OR (corte IS NULL)<>(ultimo IS NULL)
        OR desde>=hasta THEN RAISE invalid_parameter_value; END IF;
    RETURN QUERY
    SELECT e.evento_id,pacc.identificador_auditor(e.sujeto),e.instante,pacc.identificador_auditor(e.accion),
        pacc.identificador_auditor(e.entidad),pacc.identificador_auditor(e.clave),e.revision,
        pacc.identificador_auditor(e.correlacion),
        s.antes,s.despues,s.antes IS DISTINCT FROM e.anterior,s.despues IS DISTINCT FROM e.posterior
    FROM (
        SELECT a.* FROM pacc.evento_auditoria a
        WHERE a.tenant_id=institucion AND (autor IS NULL OR pacc.identificador_auditor(a.sujeto)=autor)
            AND (tipo IS NULL OR pacc.identificador_auditor(a.accion)=tipo)
            AND (desde IS NULL OR a.instante>=desde) AND (hasta IS NULL OR a.instante<hasta)
            AND (corte IS NULL OR (a.instante,a.evento_id)<(corte,ultimo))
        ORDER BY a.instante DESC,a.evento_id DESC LIMIT cantidad
    ) e
    CROSS JOIN LATERAL (
        SELECT pacc.campos_auditor(e.anterior) AS antes,pacc.campos_auditor(e.posterior) AS despues
    ) s ORDER BY e.instante DESC,e.evento_id DESC;
END $$;
REVOKE ALL ON FUNCTION pacc.campos_auditor(jsonb),pacc.identificador_auditor(text),
    pacc.consultar_auditoria(bigint,text,text,text,timestamptz,timestamptz,timestamptz,bigint,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION
    pacc.consultar_auditoria(bigint,text,text,text,timestamptz,timestamptz,timestamptz,bigint,integer) TO pacc_app;

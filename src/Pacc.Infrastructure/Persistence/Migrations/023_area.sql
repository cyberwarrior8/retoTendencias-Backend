-- BE-04-03. El responsable del organigrama puede cambiar sin cambiar el área del expediente.
-- 011 identifica una cuenta por emisor y sujeto. 022 conserva solo el sujeto del actor.
-- Un sujeto con varias cuentas de la misma institución no identifica una decisión sin ambigüedad.
CREATE INDEX usuarios_por_sujeto ON pacc.usuario(tenant_id,sujeto) WHERE sujeto IS NOT NULL;
CREATE FUNCTION pacc.sujeto_unico(institucion bigint, operador text)
RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    SELECT count(*)=1 FROM pacc.usuario c WHERE c.tenant_id=institucion AND c.sujeto=operador
$$;

-- Un alta o la vinculación de una invitación pueden incorporar otra cuenta con el mismo sujeto.
-- El bloqueo de las filas existentes por sí solo no cubre esas altas concurrentes.
CREATE FUNCTION pacc.serializar_vinculo() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF NEW.sujeto IS NOT NULL AND (TG_OP='INSERT' OR NEW.sujeto IS DISTINCT FROM OLD.sujeto) THEN
        PERFORM pg_advisory_xact_lock(hashtextextended('sujeto:'||NEW.tenant_id::text||':'||NEW.sujeto,0));
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER serializar_vinculo BEFORE INSERT OR UPDATE OF sujeto ON pacc.usuario
    FOR EACH ROW EXECUTE FUNCTION pacc.serializar_vinculo();

CREATE FUNCTION pacc.exigir_sujeto_unico(institucion bigint, operador text)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF institucion IS NULL OR operador IS NULL OR
        current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pg_advisory_xact_lock_shared(hashtextextended('sujeto:'||institucion::text||':'||operador,0));
    PERFORM FROM pacc.usuario WHERE tenant_id=institucion AND sujeto=operador FOR SHARE;
    IF NOT FOUND OR NOT pacc.sujeto_unico(institucion,operador) THEN
        RAISE insufficient_privilege;
    END IF;
END $$;

-- La bandeja y el comando consultan la misma asignación. El invocador conserva sus políticas RLS.
CREATE FUNCTION pacc.dirige_area(institucion bigint, departamento bigint, area bigint, operador text)
RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    SELECT pacc.sujeto_unico(institucion,operador) AND EXISTS (
        SELECT FROM pacc.organigrama a
        JOIN pacc.organizacion u ON (u.tenant_id,u.nodo_id)=(a.tenant_id,a.padre_id)
        JOIN pacc.organizacion d ON (d.tenant_id,d.nodo_id)=(u.tenant_id,u.padre_id)
        JOIN pacc.usuario c ON (c.tenant_id,c.usuario_id)=(a.tenant_id,a.responsable_id)
        WHERE a.tenant_id=institucion AND a.nodo_id=area AND a.tipo='area' AND a.activa
            AND u.tipo='unidad' AND u.activa AND d.tipo='departamento' AND d.activa AND d.nodo_id=departamento
            AND c.departamento_id=departamento AND c.sujeto=operador AND c.rol='director'
            AND c.estado='activo' AND c.pendiente IS NULL
            AND c.permisos @> ARRAY['requerimientos.consultar','aprobaciones.consultar']
    )
$$;

-- Solo se llama desde comandos de decisión. gestionar_nodo bloquea la institución FOR NO KEY UPDATE.
-- Leer la revisión de la asignación en otra sentencia después de esperar a cualquier reasignación.
CREATE FUNCTION pacc.exigir_director_area(institucion bigint, departamento bigint, area bigint, operador text)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.institucion i WHERE i.tenant_id=institucion AND i.activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    PERFORM pacc.exigir_sujeto_unico(institucion,operador);
    IF NOT pacc.dirige_area(institucion,departamento,area,operador) THEN
        RAISE insufficient_privilege;
    END IF;
END $$;

CREATE FUNCTION pacc.aprobar_area(institucion bigint,operador text,departamento bigint,objetivo text,
    esperada bigint,operacion uuid,comentario text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    r pacc.requerimiento;
    v pacc.revision_requerimiento;
    previa pacc.transicion_requerimiento;
    total numeric;
BEGIN
    IF institucion IS NULL OR departamento IS NULL OR
        current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('transicion:'||institucion::text||':'||operacion::text,0));
    SELECT * INTO STRICT r FROM pacc.requerimiento
    WHERE tenant_id=institucion AND departamento_id=departamento AND requerimiento_id=objetivo FOR UPDATE;
    SELECT * INTO STRICT v FROM pacc.revision_requerimiento
    WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id AND requerimiento_id=objetivo
    ORDER BY revision DESC LIMIT 1;
    PERFORM pacc.exigir_director_area(institucion,departamento,v.area_id,operador);
    IF NOT EXISTS (
        SELECT FROM pacc.usuario c JOIN pacc.organigrama a
            ON (c.tenant_id,c.usuario_id)=(a.tenant_id,a.responsable_id)
        WHERE a.tenant_id=institucion AND a.nodo_id=v.area_id AND c.sujeto=operador
            AND 'aprobaciones.aprobar_area'=ANY(c.permisos)
    ) THEN
        RAISE insufficient_privilege;
    END IF;

    SELECT * INTO previa FROM pacc.transicion_requerimiento
    WHERE tenant_id=institucion AND sujeto=operador AND referencia=operacion;
    IF FOUND THEN
        IF (previa.requerimiento_id,previa.revision-1,previa.accion,previa.motivo)
            IS DISTINCT FROM (objetivo,esperada,'AprobarArea'::text,comentario) THEN
            RAISE EXCEPTION 'La operación ya existe' USING ERRCODE='PH001';
        END IF;
        RETURN;
    END IF;
    IF v.revision IS DISTINCT FROM esperada THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PH003';
    END IF;
    IF v.estado<>'en_revision' THEN
        RAISE EXCEPTION 'Transición no disponible' USING ERRCODE='PT001';
    END IF;

    -- DEC-05, pendiente de ratificación. Detener decisiones nuevas al suspender o cerrar.
    PERFORM pacc.exigir_periodo_abierto(institucion,r.ejercicio_id,r.periodo_id);
    PERFORM pacc.validar_referencias_captura(institucion,r.ejercicio_id,departamento,
        v.proyecto_id,v.fuente_id,v.area_id,v.responsable_id);
    SELECT sum(importe_anual) INTO total FROM pacc.linea_requerimiento
    WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id AND requerimiento_id=objetivo AND revision=v.revision;
    IF coalesce(total,0)<=0 THEN
        RAISE EXCEPTION 'Detalle incompleto' USING ERRCODE='PT003';
    END IF;
    PERFORM pacc.comprobar_saldo(r,v,total);
    PERFORM pacc.exigir_periodo_abierto(institucion,r.ejercicio_id,r.periodo_id);
    PERFORM pacc.registrar_transicion(r,v,operador,operacion,'AprobarArea','aprobado_area',comentario,total);
END $$;

REVOKE ALL ON FUNCTION pacc.serializar_vinculo(), pacc.exigir_sujeto_unico(bigint,text),
    pacc.sujeto_unico(bigint,text), pacc.dirige_area(bigint,bigint,bigint,text),
    pacc.exigir_director_area(bigint,bigint,bigint,text),
    pacc.aprobar_area(bigint,text,bigint,text,bigint,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.sujeto_unico(bigint,text), pacc.dirige_area(bigint,bigint,bigint,text),
    pacc.aprobar_area(bigint,text,bigint,text,bigint,uuid,text) TO pacc_app;

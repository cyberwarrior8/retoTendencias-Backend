-- El evento y la lectura originales son inmutables. Sólo se completa el reparto de etapas abiertas.
CREATE FUNCTION pacc.permiso_decision(perfil text, permisos text[]) RETURNS boolean
LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
    SELECT EXISTS (
        SELECT FROM pacc.rol_delegable matriz
        WHERE matriz.rol=$1 AND $2 <@ matriz.permisos
          AND matriz.ambito=CASE WHEN $1='presupuesto' THEN 'institucion' ELSE 'departamento' END
    ) AND CASE perfil
        WHEN 'director' THEN 'aprobaciones.aprobar_area'=ANY(permisos)
        WHEN 'presupuesto' THEN 'aprobaciones.aprobar_presupuesto'=ANY(permisos)
        ELSE perfil='planificador' END
$$;

CREATE OR REPLACE FUNCTION pacc.publicar_aviso(institucion bigint,ejercicio bigint,objetivo text,version bigint)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    accion_evento text;
    perfil_destino text;
    solicitante text;
BEGIN
    SELECT t.accion INTO STRICT accion_evento FROM pacc.transicion_requerimiento t
    WHERE t.tenant_id=institucion AND t.ejercicio_id=ejercicio AND t.requerimiento_id=objetivo AND t.revision=version;
    perfil_destino := CASE WHEN accion_evento='EnviarRevision' THEN 'director'
        WHEN accion_evento='AprobarArea' THEN 'presupuesto'
        WHEN accion_evento IN ('Observar','Rechazar','AprobarPresupuesto') THEN 'planificador' END;
    IF perfil_destino IS NULL THEN RETURN; END IF;
    INSERT INTO pacc.evento_aviso VALUES (institucion,ejercicio,objetivo,version) ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN RETURN; END IF;
    IF perfil_destino='planificador' THEN
        SELECT t.sujeto INTO solicitante FROM pacc.transicion_requerimiento t
        WHERE t.tenant_id=institucion AND t.ejercicio_id=ejercicio AND t.requerimiento_id=objetivo
            AND t.accion='EnviarRevision' AND t.revision<version ORDER BY t.revision DESC LIMIT 1;
    END IF;
    INSERT INTO pacc.aviso(tenant_id,ejercicio_id,requerimiento_id,revision,usuario_id,perfil)
    SELECT institucion,ejercicio,objetivo,version,u.usuario_id,perfil_destino
    FROM pacc.usuario u JOIN pacc.requerimiento r ON r.tenant_id=u.tenant_id
    JOIN pacc.revision_requerimiento v ON (v.tenant_id,v.ejercicio_id,v.requerimiento_id)
                                        =(r.tenant_id,r.ejercicio_id,r.requerimiento_id)
    WHERE u.tenant_id=institucion AND u.rol=perfil_destino AND u.estado='activo' AND u.pendiente IS NULL
      AND r.ejercicio_id=ejercicio AND r.requerimiento_id=objetivo AND v.revision=version
      AND 'requerimientos.consultar'=ANY(u.permisos) AND pacc.sujeto_unico(institucion,u.sujeto)
      AND pacc.permiso_decision(u.rol,u.permisos)
      AND CASE perfil_destino
        WHEN 'planificador' THEN u.sujeto=solicitante AND u.departamento_id=r.departamento_id
        WHEN 'director' THEN pacc.dirige_area(institucion,r.departamento_id,v.area_id,u.sujeto)
        WHEN 'presupuesto' THEN 'aprobaciones.consultar'=ANY(u.permisos)
        ELSE false END;
END $$;

CREATE OR REPLACE FUNCTION pacc.aviso_vigente(a pacc.aviso)
RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    SELECT EXISTS (
        SELECT FROM pacc.usuario u JOIN pacc.requerimiento_actual r ON r.tenant_id=u.tenant_id
        WHERE u.tenant_id=a.tenant_id AND u.usuario_id=a.usuario_id AND u.rol=a.perfil
            AND u.estado='activo' AND u.pendiente IS NULL AND 'requerimientos.consultar'=ANY(u.permisos)
            AND pacc.permiso_decision(u.rol,u.permisos)
            AND (u.rol='planificador' OR 'aprobaciones.consultar'=ANY(u.permisos))
            AND (u.rol='presupuesto' OR r.departamento_id=u.departamento_id)
            AND r.ejercicio_id=a.ejercicio_id AND r.requerimiento_id=a.requerimiento_id
            AND pacc.puede_consultar_revision(u.tenant_id,r.departamento_id,r.area_id,r.requerimiento_id,u.rol,u.sujeto)
    )
$$;

-- Una fila sin usuario identifica una solicitud que necesita asignación.
CREATE FUNCTION pacc.destinos_pendientes(institucion bigint, objetivo text DEFAULT NULL)
RETURNS TABLE(ejercicio_id bigint,requerimiento_id text,revision bigint,usuario_id bigint,perfil text)
LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
    SELECT r.ejercicio_id,r.requerimiento_id,r.revision,u.usuario_id,u.rol
    FROM pacc.requerimiento_actual r
    JOIN pacc.evento_aviso e USING (tenant_id,ejercicio_id,requerimiento_id,revision)
    JOIN pacc.periodo p USING (tenant_id,ejercicio_id,periodo_id)
    LEFT JOIN pacc.usuario u ON u.tenant_id=r.tenant_id AND u.estado='activo' AND u.pendiente IS NULL
        AND u.permisos @> ARRAY['requerimientos.consultar','aprobaciones.consultar']
        AND pacc.permiso_decision(u.rol,u.permisos) AND pacc.sujeto_unico(u.tenant_id,u.sujeto)
        AND CASE r.estado
            WHEN 'en_revision' THEN u.rol='director'
                AND pacc.dirige_area(r.tenant_id,r.departamento_id,r.area_id,u.sujeto)
            WHEN 'aprobado_area' THEN u.rol='presupuesto'
            ELSE false END
    WHERE r.tenant_id=institucion AND (objetivo IS NULL OR r.requerimiento_id=objetivo)
        AND p.estado='abierto' AND pacc.en_plazo(p.desde,p.hasta,statement_timestamp())
        AND r.estado IN ('en_revision','aprobado_area')
$$;

CREATE FUNCTION pacc.reconciliar_avisos(institucion bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    candidato record;
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text
       OR NOT EXISTS (SELECT FROM pacc.institucion i WHERE i.tenant_id=institucion AND i.activa) THEN
        RAISE insufficient_privilege;
    END IF;
    -- Las decisiones bloquean la misma cabecera. El siguiente barrido recupera las que estén en uso.
    FOR candidato IN
        SELECT r.ejercicio_id,r.requerimiento_id
        FROM pacc.requerimiento r
        WHERE r.tenant_id=institucion AND (r.ejercicio_id,r.requerimiento_id) IN (
            SELECT d.ejercicio_id,d.requerimiento_id FROM pacc.destinos_pendientes(institucion) d
            LEFT JOIN pacc.aviso a ON (a.tenant_id,a.ejercicio_id,a.requerimiento_id,a.revision,a.usuario_id)
                =(institucion,d.ejercicio_id,d.requerimiento_id,d.revision,d.usuario_id)
            WHERE d.usuario_id IS NOT NULL AND (a.aviso_id IS NULL OR a.estado_correo='cancelado')
        )
        FOR SHARE OF r SKIP LOCKED
    LOOP
        INSERT INTO pacc.aviso(tenant_id,ejercicio_id,requerimiento_id,revision,usuario_id,perfil)
        SELECT institucion,d.* FROM pacc.destinos_pendientes(institucion,candidato.requerimiento_id) d
        WHERE d.ejercicio_id=candidato.ejercicio_id AND d.requerimiento_id=candidato.requerimiento_id
            AND d.usuario_id IS NOT NULL
        ON CONFLICT (tenant_id,ejercicio_id,requerimiento_id,revision,usuario_id) DO UPDATE
            SET estado_correo='pendiente',proximo=clock_timestamp()
            WHERE aviso.estado_correo='cancelado' AND aviso.intentos<3;
    END LOOP;
END $$;

CREATE FUNCTION pacc.actualizar_destinos() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF current_setting('pacc.tenant_id',true)=NEW.tenant_id::text
        AND EXISTS (SELECT FROM pacc.institucion i WHERE i.tenant_id=NEW.tenant_id AND i.activa) THEN
        PERFORM pacc.reconciliar_avisos(NEW.tenant_id);
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER avisos_responsable AFTER INSERT ON pacc.revision_organizacion
    FOR EACH ROW EXECUTE FUNCTION pacc.actualizar_destinos();
CREATE TRIGGER avisos_cuenta AFTER INSERT OR UPDATE OF estado,pendiente,rol,permisos,departamento_id,sujeto
    ON pacc.usuario FOR EACH ROW EXECUTE FUNCTION pacc.actualizar_destinos();

-- Los avisos históricos siguen en la bandeja. El correo de una tarea caducada no sale de la cola.
CREATE FUNCTION pacc.correo_vigente(a pacc.aviso) RETURNS boolean
LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
    SELECT pacc.aviso_vigente(a) AND (a.perfil='planificador' OR EXISTS (
        SELECT FROM pacc.destinos_pendientes(a.tenant_id,a.requerimiento_id) d
        WHERE (d.ejercicio_id,d.revision,d.usuario_id,d.perfil)=(a.ejercicio_id,a.revision,a.usuario_id,a.perfil)
    ))
$$;
REVOKE ALL ON FUNCTION pacc.correo_vigente(pacc.aviso) FROM PUBLIC;

CREATE OR REPLACE FUNCTION pacc.siguiente_correo(institucion bigint)
RETURNS TABLE(id bigint,numero integer,destino text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    a pacc.aviso;
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text
        OR NOT EXISTS (SELECT FROM pacc.institucion i WHERE i.tenant_id=institucion AND i.activa) THEN
        RAISE insufficient_privilege;
    END IF;
    SELECT * INTO a FROM pacc.aviso n WHERE n.tenant_id=institucion
        AND n.estado_correo IN ('pendiente','fallido','enviando') AND n.proximo<=clock_timestamp()
        ORDER BY n.proximo,n.aviso_id LIMIT 1 FOR UPDATE SKIP LOCKED;
    IF NOT FOUND THEN RETURN; END IF;
    IF a.estado_correo='enviando' THEN
        UPDATE pacc.intento_correo i SET fin=clock_timestamp(),resultado='incierto',causa='ENTREGA_INCIERTA'
        WHERE i.tenant_id=institucion AND i.aviso_id=a.aviso_id AND i.numero=a.intentos;
        UPDATE pacc.aviso n SET estado_correo='incierto' WHERE n.tenant_id=institucion AND n.aviso_id=a.aviso_id;
        RETURN;
    END IF;
    SELECT u.correo INTO destino FROM pacc.usuario u WHERE u.tenant_id=institucion
        AND u.usuario_id=a.usuario_id AND pacc.correo_vigente(a);
    IF NOT FOUND THEN
        UPDATE pacc.aviso n SET estado_correo='cancelado' WHERE n.tenant_id=institucion AND n.aviso_id=a.aviso_id;
        RETURN;
    END IF;
    id := a.aviso_id;
    numero := a.intentos+1;
    UPDATE pacc.aviso n SET estado_correo='enviando',intentos=a.intentos+1,
        proximo=clock_timestamp()+interval '1 minute' WHERE n.tenant_id=institucion AND n.aviso_id=a.aviso_id;
    INSERT INTO pacc.intento_correo(tenant_id,aviso_id,numero,resultado)
        VALUES (institucion,a.aviso_id,a.intentos+1,'enviando');
    RETURN NEXT;
END $$;

CREATE FUNCTION pacc.gestion_avisos(institucion bigint)
RETURNS TABLE(sin_asignar integer, pendientes integer, fallidos integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    PERFORM pacc.reconciliar_avisos(institucion);
    RETURN QUERY
    SELECT
        (SELECT count(*)::integer FROM pacc.destinos_pendientes(institucion) d WHERE d.usuario_id IS NULL),
        count(*) FILTER (WHERE a.estado_correo IN ('pendiente','enviando'))::integer,
        count(*) FILTER (WHERE a.estado_correo IN ('fallido','agotado','incierto'))::integer
    FROM pacc.aviso a WHERE a.tenant_id=institucion
        AND a.estado_correo NOT IN ('enviado','cancelado') AND pacc.correo_vigente(a);
END $$;

REVOKE ALL ON FUNCTION pacc.permiso_decision(text,text[]),pacc.destinos_pendientes(bigint,text),
    pacc.reconciliar_avisos(bigint),pacc.actualizar_destinos(),pacc.gestion_avisos(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.permiso_decision(text,text[]),pacc.reconciliar_avisos(bigint),
    pacc.gestion_avisos(bigint) TO pacc_app;

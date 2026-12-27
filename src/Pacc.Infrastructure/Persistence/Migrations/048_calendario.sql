-- PACC 14. La fecha fiscal determina la disponibilidad sin tareas programadas.
-- Los estados antiguos cerrado y suspendido nunca se reactivan por el reloj.
CREATE FUNCTION pacc.estado_periodo(estado text,desde date,hasta date,instante timestamptz)
RETURNS text LANGUAGE sql STABLE STRICT SET search_path=pg_catalog,pg_temp AS $$
    SELECT CASE
        WHEN estado='cerrado' OR fecha>hasta THEN 'cerrado'
        WHEN estado='suspendido' THEN 'suspendido'
        WHEN fecha<desde THEN 'programado'
        ELSE 'abierto' END
    FROM (SELECT (instante AT TIME ZONE 'America/Santo_Domingo')::date AS fecha) fiscal
$$;

DROP FUNCTION pacc.gestionar_periodo(bigint,text,text,bigint,bigint,bigint,date,date);

CREATE OR REPLACE FUNCTION pacc.acciones_periodo(estado text) RETURNS text[]
LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
    SELECT CASE estado
        WHEN 'abierto' THEN ARRAY['suspender']
        WHEN 'suspendido' THEN ARRAY['reanudar']
        ELSE ARRAY[]::text[] END
$$;

CREATE OR REPLACE FUNCTION pacc.exigir_periodo_abierto(institucion bigint, ejercicio bigint, objetivo bigint)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    actual pacc.periodo;
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.institucion i WHERE i.tenant_id=institucion AND i.activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    SELECT * INTO actual FROM pacc.periodo
        WHERE tenant_id=institucion AND ejercicio_id=ejercicio AND periodo_id=objetivo FOR SHARE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    IF pacc.estado_periodo(actual.estado,actual.desde,actual.hasta,clock_timestamp())<>'abierto' THEN
        RAISE EXCEPTION 'Periodo fuera de captura' USING ERRCODE='PP003';
    END IF;
END $$;

CREATE OR REPLACE FUNCTION pacc.gestionar_periodo(institucion bigint, sujeto text, accion text, objetivo bigint,
    esperada bigint, ejercicio bigint, inicio date, fin date, motivo text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    previa pacc.periodo;
    guardada pacc.periodo;
    fiscal smallint;
    momento timestamptz;
    vigente text;
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.institucion i WHERE i.tenant_id=institucion AND i.activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    IF accion='crear' AND objetivo IS NULL AND esperada IS NULL THEN
        SELECT e.anio INTO fiscal FROM pacc.ejercicio e
        WHERE e.tenant_id=institucion AND e.ejercicio_id=ejercicio FOR SHARE;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        IF inicio IS NULL OR fin IS NULL OR inicio>fin OR
           extract(year FROM inicio)<>fiscal OR extract(year FROM fin)<>fiscal THEN
            RAISE EXCEPTION 'Fechas fuera del ejercicio' USING ERRCODE='PP004';
        END IF;
        INSERT INTO pacc.periodo(tenant_id,ejercicio_id,desde,hasta)
            VALUES (institucion,ejercicio,inicio,fin) RETURNING * INTO guardada;
    ELSE
        SELECT * INTO previa FROM pacc.periodo WHERE tenant_id=institucion AND periodo_id=objetivo FOR UPDATE;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        IF previa.revision IS DISTINCT FROM esperada THEN
            RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PP001';
        END IF;
        momento := clock_timestamp();
        vigente := pacc.estado_periodo(previa.estado,previa.desde,previa.hasta,momento);
        IF accion IS NULL OR NOT accion=ANY(pacc.acciones_periodo(vigente))
           OR NOT pacc.en_plazo(previa.desde,previa.hasta,momento)
           OR motivo IS NULL OR motivo !~ '[^[:space:]]' OR length(motivo)>500 THEN
            RAISE EXCEPTION 'Cambio de estado no permitido' USING ERRCODE='PP002';
        END IF;
        UPDATE pacc.periodo SET revision=revision+1,
            estado=CASE accion WHEN 'suspender' THEN 'suspendido' ELSE 'abierto' END
        WHERE tenant_id=institucion AND periodo_id=objetivo RETURNING * INTO guardada;
    END IF;
    momento := coalesce(momento,clock_timestamp());
    PERFORM pacc.auditar(institucion,sujeto,accion,'periodo',guardada.periodo_id::text,guardada.revision,
        CASE WHEN previa.periodo_id IS NOT NULL THEN to_jsonb(previa) || jsonb_build_object('estado',vigente) END,
        to_jsonb(guardada) || jsonb_build_object('estado',
            pacc.estado_periodo(guardada.estado,guardada.desde,guardada.hasta,momento))
            || CASE WHEN previa.periodo_id IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('motivo',btrim(motivo)) END);
    RETURN guardada.periodo_id;
END $$;

CREATE OR REPLACE FUNCTION pacc.consolidar(t bigint,actor text,op uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    intento pacc.consolidacion;
    periodo pacc.periodo;
    plan pacc.version_plan;
    incidencias jsonb;
    fallo text;
    id bigint;
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.institucion WHERE tenant_id=t AND activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('plan:'||t::text||':'||op::text,0));
    SELECT * INTO STRICT intento FROM pacc.consolidacion
    WHERE tenant_id=t AND operacion=op AND sujeto=actor FOR UPDATE;
    IF intento.version_id IS NOT NULL THEN RETURN; END IF;

    -- La misma fila se bloquea FOR SHARE al decidir una solicitud. Una aprobación posterior espera
    -- hasta el commit y no altera la lectura de control. El ID de corte lo materializa 018.
    SELECT * INTO STRICT periodo FROM pacc.periodo
    WHERE tenant_id=t AND ejercicio_id=intento.ejercicio_id AND periodo_id=intento.periodo_id FOR UPDATE;
    IF periodo.revision<>intento.revision_periodo THEN
        fallo := 'REVISION_OBSOLETA';
    ELSIF pacc.estado_periodo(periodo.estado,periodo.desde,periodo.hasta,clock_timestamp()) NOT IN ('abierto','cerrado') THEN
        fallo := 'PERIODO_NO_DISPONIBLE';
    ELSIF EXISTS (SELECT FROM pacc.version_plan WHERE tenant_id=t AND operacion=op) THEN
        fallo := 'CONFLICTO_IDEMPOTENCIA';
    ELSE
        BEGIN
            id := pacc.crear_version(t,periodo.ejercicio_id,periodo.periodo_id,op,actor,NULL,intento.motivo);
            SET CONSTRAINTS pacc.conciliar IMMEDIATE;
            incidencias := pacc.verificar_entradas(t,periodo.ejercicio_id,periodo.periodo_id,id);
            SELECT * INTO STRICT plan FROM pacc.version_plan WHERE tenant_id=t AND version_id=id;
            PERFORM pacc.auditar(t,actor,'Consolidar','version_plan',id::text,1,NULL,
                jsonb_build_object('estado','consolidado','revision',1,'versionId',id,'ejercicioId',plan.ejercicio_id,
                    'periodoId',plan.periodo_id,'revisionPeriodo',periodo.revision,'corte',plan.corte,
                    'motivo',plan.motivo,'criterios',plan.criterios,'referenciaOperacion',op,
                    'total',plan.total,'exclusiones',jsonb_array_length(plan.exclusiones),
                    'duplicados',jsonb_array_length(incidencias)));
            UPDATE pacc.consolidacion SET version_id=id,duplicados=incidencias,error=NULL
            WHERE tenant_id=t AND operacion=op;
            RETURN;
        EXCEPTION
            WHEN no_data_found THEN fallo := 'SIN_APORTES_ELEGIBLES';
            WHEN numeric_value_out_of_range THEN fallo := 'TOTAL_FUERA_DE_RANGO';
            WHEN SQLSTATE 'PV001' OR unique_violation THEN fallo := 'ORIGEN_CONTRADICTORIO';
            WHEN not_null_violation OR check_violation THEN fallo := 'PLAN_SIN_CONCILIAR';
            WHEN SQLSTATE 'PA501' THEN fallo := 'AUDITORIA_NO_DISPONIBLE';
        END;
    END IF;
    -- El subbloque ya deshizo cabecera, grupos, orígenes y auditoría. Solo se confirma el diagnóstico.
    UPDATE pacc.consolidacion SET error=fallo WHERE tenant_id=t AND operacion=op;
END $$;

CREATE OR REPLACE FUNCTION pacc.recuperar_plan(t bigint,actor text,p bigint,origen bigint,actual bigint,esperada bigint,
    calendario bigint,op uuid,razon text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    periodo pacc.periodo;
    previa pacc.version_plan;
    destino pacc.estado_version;
    recibo pacc.recuperacion_plan;
    nueva pacc.version_plan;
    id bigint;
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.institucion WHERE tenant_id=t AND activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    IF razon IS NULL OR length(btrim(razon)) NOT BETWEEN 1 AND 1000 OR razon !~ '[^[:space:]]' THEN
        RAISE EXCEPTION 'Indique un motivo' USING ERRCODE='PV002';
    END IF;
    -- Mismo espacio de referencias que 027. Un intento interrumpido también reserva el UUID.
    PERFORM pg_advisory_xact_lock(hashtextextended('plan:'||t::text||':'||op::text,0));
    IF EXISTS (SELECT FROM pacc.consolidacion WHERE tenant_id=t AND operacion=op) THEN
        RAISE EXCEPTION 'Referencia de consolidación' USING ERRCODE='PH001';
    END IF;
    SELECT * INTO previa FROM pacc.version_plan WHERE tenant_id=t AND operacion=op;
    IF FOUND THEN
        SELECT * INTO recibo FROM pacc.recuperacion_plan WHERE tenant_id=t AND version_id=previa.version_id;
        IF NOT FOUND OR (previa.sujeto,previa.periodo_id,previa.recuperada_de,previa.motivo,
                        recibo.version_anterior,recibo.revision_anterior,recibo.revision_periodo)
            IS DISTINCT FROM (actor,p,origen,razon,actual,esperada,calendario) THEN
            RAISE EXCEPTION 'La operación ya existe' USING ERRCODE='PH001';
        END IF;
        RETURN previa.version_id;
    END IF;

    -- El periodo serializa consolidaciones, recuperaciones y las decisiones de autoridad.
    SELECT * INTO STRICT periodo FROM pacc.periodo WHERE tenant_id=t AND periodo_id=p FOR UPDATE;
    PERFORM FROM pacc.version_plan WHERE tenant_id=t AND periodo_id=p AND version_id=origen;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    SELECT * INTO STRICT destino FROM pacc.estado_version
    WHERE tenant_id=t AND periodo_id=p ORDER BY version_id DESC LIMIT 1;
    IF (destino.version_id,destino.revision,periodo.revision) IS DISTINCT FROM (actual,esperada,calendario) THEN
        RAISE EXCEPTION 'Cambió la versión o el periodo' USING ERRCODE='PH003';
    END IF;
    IF pacc.estado_periodo(periodo.estado,periodo.desde,periodo.hasta,clock_timestamp()) NOT IN ('abierto','cerrado') THEN
        RAISE EXCEPTION 'Periodo no habilitado' USING ERRCODE='PP003';
    END IF;
    IF destino.estado IS NULL OR destino.estado NOT IN ('consolidado','aprobado_autoridad','publicado') THEN
        RAISE EXCEPTION 'Estado no compatible' USING ERRCODE='PT001';
    END IF;

    id := pacc.crear_version(t,periodo.ejercicio_id,p,op,actor,origen,razon);
    -- 018 contrasta con las revisiones del corte histórico y comprueba todos los importes.
    SET CONSTRAINTS pacc.conciliar IMMEDIATE;
    SELECT * INTO STRICT nueva FROM pacc.version_plan WHERE tenant_id=t AND version_id=id;
    INSERT INTO pacc.recuperacion_plan(tenant_id,ejercicio_id,periodo_id,version_id,version_anterior,
        revision_anterior,revision_periodo)
    VALUES (t,periodo.ejercicio_id,p,id,actual,esperada,calendario);
    PERFORM pacc.auditar(t,actor,'Recuperar','version_plan',id::text,1,NULL,
        jsonb_build_object('estado','consolidado','revision',1,'versionId',id,'recuperadaDe',origen,
            'ejercicioId',periodo.ejercicio_id,'periodoId',p,'revisionPeriodo',periodo.revision,
            'versionAnterior',actual,'revisionAnterior',esperada,'estadoAnterior',destino.estado,
            'motivo',razon,'referenciaOperacion',op,'criterios',nueva.criterios,'corte',nueva.corte,'total',nueva.total));
    RETURN id;
END $$;

CREATE OR REPLACE FUNCTION pacc.decidir_plan(t bigint,actor text,p bigint,id bigint,accion_solicitada text,
    esperada bigint,op uuid,comentario text,canal_interno boolean)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    calendario pacc.periodo;
    version pacc.version_plan;
    vigente pacc.estado_version;
    previa pacc.decision_plan;
    permiso text;
    destino text;
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    CASE accion_solicitada
        WHEN 'AprobarVersion' THEN permiso := 'planes.aprobar'; destino := 'aprobado_autoridad';
        WHEN 'Publicar' THEN permiso := 'planes.publicar'; destino := 'publicado';
        ELSE RAISE EXCEPTION 'Acción no disponible' USING ERRCODE='PT001';
    END CASE;
    PERFORM FROM pacc.institucion WHERE tenant_id=t AND activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('plan:'||t::text||':'||op::text,0));

    -- El periodo serializa las decisiones con 027 y 029. Revalidar el permiso después de la espera.
    SELECT * INTO STRICT calendario FROM pacc.periodo WHERE tenant_id=t AND periodo_id=p FOR UPDATE;
    PERFORM pacc.exigir_sujeto_unico(t,actor);
    IF NOT EXISTS (
        SELECT FROM pacc.usuario u JOIN pacc.rol_delegable r USING (rol)
        WHERE u.tenant_id=t AND u.sujeto=decidir_plan.actor AND u.rol='autoridad' AND r.ambito='institucion'
            AND u.estado='activo' AND u.pendiente IS NULL AND u.permisos <@ r.permisos
            AND u.permisos @> ARRAY['planes.consultar',permiso]
    ) THEN
        RAISE insufficient_privilege;
    END IF;
    SELECT * INTO previa FROM pacc.decision_plan WHERE tenant_id=t AND operacion=op;
    IF FOUND THEN
        IF (previa.sujeto,previa.periodo_id,previa.version_id,previa.accion,previa.revision-1,previa.motivo)
            IS DISTINCT FROM (actor,p,id,accion_solicitada,esperada,comentario) THEN
            RAISE EXCEPTION 'La operación ya existe' USING ERRCODE='PH001';
        END IF;
        RETURN;
    END IF;
    IF EXISTS (SELECT FROM pacc.consolidacion WHERE tenant_id=t AND operacion=op)
       OR EXISTS (SELECT FROM pacc.version_plan WHERE tenant_id=t AND operacion=op) THEN
        RAISE EXCEPTION 'Referencia de otra operación' USING ERRCODE='PH001';
    END IF;

    SELECT * INTO STRICT version FROM pacc.version_plan WHERE tenant_id=t AND periodo_id=p AND version_id=id;
    SELECT * INTO STRICT vigente FROM pacc.estado_version
        WHERE tenant_id=t AND periodo_id=p ORDER BY version_id DESC LIMIT 1;
    IF (vigente.version_id,vigente.revision) IS DISTINCT FROM (id,esperada) THEN
        RAISE EXCEPTION 'Cambió la versión' USING ERRCODE='PH003';
    END IF;
    IF pacc.estado_periodo(calendario.estado,calendario.desde,calendario.hasta,clock_timestamp()) NOT IN ('abierto','cerrado') THEN
        RAISE EXCEPTION 'Periodo no habilitado' USING ERRCODE='PP003';
    END IF;
    IF (accion_solicitada='AprobarVersion' AND vigente.estado<>'consolidado')
       OR (accion_solicitada='Publicar' AND vigente.estado<>'aprobado_autoridad') THEN
        RAISE EXCEPTION 'Transición no disponible' USING ERRCODE='PT001';
    END IF;
    IF accion_solicitada='Publicar' AND canal_interno IS NOT TRUE THEN
        RAISE EXCEPTION 'Publicación interna deshabilitada' USING ERRCODE='PV003';
    END IF;

    -- Los ajustes y las recuperaciones conservan su corte. Se concilian los datos sellados,
    -- nunca el conjunto actual de solicitudes, que puede incluir aprobaciones posteriores.
    IF version.total<=0 OR version.total IS DISTINCT FROM (
            SELECT sum(importe) FROM pacc.grupo_plan WHERE tenant_id=t AND version_id=id)
        OR EXISTS (
            SELECT FROM pacc.grupo_plan g LEFT JOIN pacc.origen_plan o USING (tenant_id,version_id,grupo_id)
            WHERE g.tenant_id=t AND g.version_id=id GROUP BY g.tenant_id,g.version_id,g.grupo_id
            HAVING g.importe IS DISTINCT FROM sum(o.importe))
        OR EXISTS (
            SELECT FROM pacc.origen_plan o JOIN pacc.revision_requerimiento r
                USING (tenant_id,ejercicio_id,requerimiento_id,revision)
            WHERE o.tenant_id=t AND o.version_id=id AND r.estado<>'aprobado_presupuesto') THEN
        RAISE EXCEPTION 'Versión sin conciliar' USING ERRCODE='23514';
    END IF;
    INSERT INTO pacc.decision_plan(tenant_id,ejercicio_id,periodo_id,version_id,revision,accion,operacion,sujeto,motivo)
    VALUES (t,version.ejercicio_id,p,id,esperada+1,accion_solicitada,op,actor,comentario);
    PERFORM pacc.auditar(t,actor,accion_solicitada,'version_plan',id::text,esperada+1,
        jsonb_build_object('estado',vigente.estado,'revision',esperada,'versionId',id),
        jsonb_build_object('estado',destino,'revision',esperada+1,'versionId',id,'ejercicioId',version.ejercicio_id,
            'periodoId',p,'revisionPeriodo',calendario.revision,'referenciaOperacion',op,
            'corte',version.corte,'total',version.total));
END $$;

CREATE OR REPLACE FUNCTION pacc.campos_auditor(datos jsonb)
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
             'suspendido','creado','programado','borrador','en_revision','observado','corregido','aprobado_area',
             'aprobado_presupuesto','rechazado','consolidado','aprobado_autoridad','publicado','iniciado')
        WHEN k='rol' THEN v='null' OR jsonb_typeof(v)='string' AND (v #>> '{}') IN
            ('sin_rol','planificador','director','presupuesto','autoridad','consultor','auditor','administrador','compras')
        ELSE false END
$$;

CREATE OR REPLACE FUNCTION pacc.destinos_pendientes(institucion bigint, objetivo text DEFAULT NULL)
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
        AND pacc.estado_periodo(p.estado,p.desde,p.hasta,statement_timestamp())='abierto'
        AND r.estado IN ('en_revision','aprobado_area')
$$;

CREATE OR REPLACE FUNCTION pacc.validar_revision_requerimiento() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    departamento bigint;
    periodo bigint;
BEGIN
    SELECT r.departamento_id,r.periodo_id INTO departamento,periodo FROM pacc.requerimiento r
    WHERE r.tenant_id=NEW.tenant_id AND r.ejercicio_id=NEW.ejercicio_id
        AND r.requerimiento_id=NEW.requerimiento_id FOR UPDATE;
    IF NOT FOUND THEN RAISE foreign_key_violation; END IF;
    IF NEW.revision <> (SELECT coalesce(max(v.revision),0)+1 FROM pacc.revision_requerimiento v
        WHERE v.tenant_id=NEW.tenant_id AND v.ejercicio_id=NEW.ejercicio_id
            AND v.requerimiento_id=NEW.requerimiento_id) THEN
        RAISE EXCEPTION 'Revisión no consecutiva' USING ERRCODE='23514';
    END IF;
    IF NEW.area_id IS NOT NULL AND NOT EXISTS (
        SELECT FROM pacc.organizacion a JOIN pacc.organizacion u
            ON (u.tenant_id,u.nodo_id)=(a.tenant_id,a.padre_id)
        WHERE a.tenant_id=NEW.tenant_id AND a.nodo_id=NEW.area_id AND a.tipo='area'
          AND u.padre_id=departamento) THEN
        RAISE EXCEPTION 'Área de otro departamento' USING ERRCODE='23503';
    END IF;
    IF NEW.responsable_id IS NOT NULL THEN
        PERFORM FROM pacc.usuario WHERE tenant_id=NEW.tenant_id AND usuario_id=NEW.responsable_id
            AND departamento_id=departamento FOR SHARE;
        IF NOT FOUND THEN RAISE EXCEPTION 'Responsable de otro departamento' USING ERRCODE='23503'; END IF;
    END IF;
    -- Revalidar tras los bloqueos de referencias y antes de registrar cualquier revisión.
    -- Las migraciones de datos históricos sin contexto de aplicación quedan fuera de la captura.
    IF nullif(current_setting('pacc.tenant_id',true),'') IS NOT NULL THEN
        PERFORM pacc.exigir_periodo_abierto(NEW.tenant_id,NEW.ejercicio_id,periodo);
    END IF;
    RETURN NEW;
END $$;

REVOKE ALL ON FUNCTION pacc.gestionar_periodo(bigint,text,text,bigint,bigint,bigint,date,date,text),
    pacc.estado_periodo(text,date,date,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.gestionar_periodo(bigint,text,text,bigint,bigint,bigint,date,date,text),
    pacc.estado_periodo(text,date,date,timestamptz) TO pacc_app;

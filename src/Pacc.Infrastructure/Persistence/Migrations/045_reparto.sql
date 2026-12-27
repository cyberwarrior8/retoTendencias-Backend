-- RF-006, RF-008 y RF-010. Una participación es un techo del departamento dentro del proyecto.
-- Comparte revisiones, RLS, auditoría, reservas e idempotencia con los demás techos.
ALTER TABLE pacc.techo DROP CONSTRAINT techo_check1,
    ADD CONSTRAINT techo_ambito CHECK (
        (nivel='INSTITUCIONAL' AND departamento_id IS NULL AND proyecto_id IS NULL AND fuente_id IS NULL)
        OR (nivel='DEPARTAMENTAL' AND departamento_id IS NOT NULL AND proyecto_id IS NULL AND fuente_id IS NULL)
        OR (nivel='PROYECTO' AND departamento_id IS NULL AND proyecto_id IS NOT NULL)
        OR (nivel='PARTICIPACION' AND departamento_id IS NOT NULL AND proyecto_id IS NOT NULL AND fuente_id IS NULL)
    );

-- En 008 el general podía crearse después de la primera reserva por fuente.
-- El histórico sigue en operacion_presupuestaria. Si ya excede el techo, congelar el saldo a cero.
WITH consumos AS (
    SELECT tenant_id,ejercicio_id,moneda,proyecto_id,sum(monto) AS total
    FROM pacc.operacion_presupuestaria WHERE proyecto_id IS NOT NULL
    GROUP BY tenant_id,ejercicio_id,moneda,proyecto_id
)
UPDATE pacc.techo t SET reservado=least(t.monto,c.total)
FROM consumos c WHERE (t.tenant_id,t.ejercicio_id,t.moneda,t.proyecto_id)
    =(c.tenant_id,c.ejercicio_id,c.moneda,c.proyecto_id)
    AND t.nivel='PROYECTO' AND t.fuente_id IS NULL AND t.reservado<least(t.monto,c.total);

-- Apartar las reservas que todavía no tienen una participación configurada.
CREATE VIEW pacc.reservas_sin_participacion WITH (security_invoker=true) AS
SELECT o.tenant_id,o.ejercicio_id,o.moneda,o.departamento_id,o.proyecto_id,sum(o.monto) AS total
FROM pacc.operacion_presupuestaria o
WHERE o.proyecto_id IS NOT NULL AND NOT EXISTS (
    SELECT FROM pacc.techo t
    WHERE t.nivel='PARTICIPACION' AND t.tenant_id=o.tenant_id AND t.ejercicio_id=o.ejercicio_id
        AND t.moneda=o.moneda AND t.departamento_id=o.departamento_id AND t.proyecto_id=o.proyecto_id
)
GROUP BY o.tenant_id,o.ejercicio_id,o.moneda,o.departamento_id,o.proyecto_id;
GRANT SELECT ON pacc.reservas_sin_participacion TO pacc_app;

-- Al regularizar un proyecto anterior, reconocer sus operaciones sin generar una segunda reserva.
CREATE FUNCTION pacc.saldo_inicial_techo() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF NEW.nivel='PARTICIPACION' OR (NEW.nivel='PROYECTO' AND NEW.fuente_id IS NULL) THEN
        SELECT greatest(NEW.reservado,coalesce(sum(o.monto),0.00)) INTO NEW.reservado
        FROM pacc.operacion_presupuestaria o
        WHERE o.tenant_id=NEW.tenant_id AND o.ejercicio_id=NEW.ejercicio_id
          AND o.moneda=NEW.moneda AND o.proyecto_id=NEW.proyecto_id
          AND (NEW.departamento_id IS NULL OR o.departamento_id=NEW.departamento_id);
    END IF;
    RETURN NEW;
END $$;
-- Se ejecuta después de validar, que prohíbe introducir una reserva inicial desde el cliente.
CREATE TRIGGER verificar_saldo_inicial BEFORE INSERT OR UPDATE OF monto ON pacc.techo
    FOR EACH ROW EXECUTE FUNCTION pacc.saldo_inicial_techo();

CREATE FUNCTION pacc.validar_reparto() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    institucional numeric;
    departamental numeric;
    proyecto numeric;
    departamentos numeric;
    mayor_proyecto numeric;
    participaciones_departamento numeric;
    participaciones_proyecto numeric;
    fuentes numeric;
    maximo numeric;
    minimo numeric := 0;
BEGIN
    -- Las asignaciones se serializan entre sí sin competir por el bloqueo fiscal de las aprobaciones.
    -- La consulta posterior ve las asignaciones confirmadas durante la espera.
    PERFORM pg_advisory_xact_lock(hashtextextended('reparto/'||NEW.tenant_id||'/'||NEW.ejercicio_id,0));
    SELECT max(monto) FILTER (WHERE nivel='INSTITUCIONAL'),
           max(monto) FILTER (WHERE nivel='DEPARTAMENTAL' AND departamento_id=NEW.departamento_id),
           max(monto) FILTER (WHERE nivel='PROYECTO' AND proyecto_id=NEW.proyecto_id AND fuente_id IS NULL),
           coalesce(sum(monto) FILTER (WHERE nivel='DEPARTAMENTAL'),0),
           coalesce(max(monto) FILTER (WHERE nivel='PROYECTO'),0),
           coalesce(sum(monto) FILTER (WHERE nivel='PARTICIPACION' AND departamento_id=NEW.departamento_id),0),
           coalesce(sum(monto) FILTER (WHERE nivel='PARTICIPACION' AND proyecto_id=NEW.proyecto_id),0),
           coalesce(sum(monto) FILTER (WHERE nivel='PROYECTO' AND proyecto_id=NEW.proyecto_id
                                       AND fuente_id IS NOT NULL),0)
      INTO institucional,departamental,proyecto,departamentos,mayor_proyecto,
           participaciones_departamento,participaciones_proyecto,fuentes
      FROM pacc.techo t
      WHERE t.tenant_id=NEW.tenant_id AND t.ejercicio_id=NEW.ejercicio_id AND t.moneda=NEW.moneda
        AND t.techo_id<>NEW.techo_id;

    IF NEW.nivel IN ('DEPARTAMENTAL','PARTICIPACION','PROYECTO') THEN
        SELECT participaciones_departamento + coalesce(sum(total) FILTER (WHERE departamento_id=NEW.departamento_id),0),
               participaciones_proyecto + coalesce(sum(total) FILTER (WHERE proyecto_id=NEW.proyecto_id),0)
        INTO participaciones_departamento,participaciones_proyecto
        FROM pacc.reservas_sin_participacion
        WHERE tenant_id=NEW.tenant_id AND ejercicio_id=NEW.ejercicio_id AND moneda=NEW.moneda;
    END IF;
    IF NEW.nivel='INSTITUCIONAL' THEN
        SELECT greatest(departamentos,mayor_proyecto,coalesce(max(s.total),0)) INTO minimo
        FROM (
            SELECT sum(t.monto) AS total FROM pacc.techo t
            WHERE t.tenant_id=NEW.tenant_id AND t.ejercicio_id=NEW.ejercicio_id AND t.moneda=NEW.moneda
              AND t.nivel='PROYECTO' AND t.fuente_id IS NOT NULL GROUP BY t.proyecto_id
        ) s;
    ELSIF institucional IS NULL AND (TG_OP='INSERT' OR NEW.monto>=OLD.monto) THEN
        RAISE EXCEPTION 'Configure primero el techo institucional del ejercicio.' USING ERRCODE='PB003';
    ELSIF NEW.nivel='DEPARTAMENTAL' THEN
        maximo := institucional-departamentos;
        minimo := participaciones_departamento;
    ELSIF NEW.nivel='PROYECTO' AND NEW.fuente_id IS NULL THEN
        maximo := institucional;
        minimo := greatest(participaciones_proyecto,fuentes);
    ELSIF NEW.nivel='PARTICIPACION' THEN
        IF departamental IS NULL OR proyecto IS NULL THEN
            RAISE EXCEPTION 'Configure los techos del departamento y del proyecto antes de repartir.'
                USING ERRCODE='PB003';
        END IF;
        maximo := least(least(departamental,institucional)-participaciones_departamento,
                        least(proyecto,institucional)-participaciones_proyecto);
    ELSE
        IF proyecto IS NULL THEN
            IF TG_OP='INSERT' OR NEW.monto>=OLD.monto THEN
                RAISE EXCEPTION 'Configure primero el techo general del proyecto.' USING ERRCODE='PB003';
            END IF;
            -- Permitir reducir fuentes históricas sin techo general antes de crear el techo faltante.
            maximo := institucional-fuentes;
        ELSE
            maximo := least(proyecto,institucional)-fuentes;
        END IF;
    END IF;
    IF NEW.monto<minimo THEN
        RAISE EXCEPTION 'Las asignaciones vigentes requieren al menos % %.',NEW.moneda,round(minimo,2)
            USING ERRCODE='PB003';
    END IF;
    IF NEW.monto>maximo AND NOT (TG_OP='UPDATE' AND NEW.monto<OLD.monto) THEN
        RAISE EXCEPTION 'El máximo que puede asignar es % %.',NEW.moneda,round(greatest(0,maximo),2)
            USING ERRCODE='PB003';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER reparto AFTER INSERT OR UPDATE OF monto ON pacc.techo
    FOR EACH ROW EXECUTE FUNCTION pacc.validar_reparto();

-- Una participación en cero retira el acceso sin borrar el historial.
CREATE FUNCTION pacc.exigir_participacion(institucion bigint, ejercicio bigint, departamento bigint, proyecto bigint)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    PERFORM FROM pacc.techo t
    WHERE t.tenant_id=institucion AND t.ejercicio_id=ejercicio AND t.nivel='PARTICIPACION'
        AND t.departamento_id=departamento AND t.proyecto_id=proyecto AND t.monto>0 FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Departamento sin participación en el proyecto' USING ERRCODE='PH002',COLUMN='proyectoId';
    END IF;
END $$;
REVOKE ALL ON FUNCTION pacc.saldo_inicial_techo(),pacc.validar_reparto(),
    pacc.exigir_participacion(bigint,bigint,bigint,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.exigir_participacion(bigint,bigint,bigint,bigint) TO pacc_app;

CREATE OR REPLACE FUNCTION pacc.techos_aplicables(
    institucion bigint, ejercicio bigint, divisa text, departamento bigint,
    proyecto bigint DEFAULT NULL, fuente bigint DEFAULT NULL
) RETURNS TABLE (nivel text, techo_id bigint, revision bigint, monto numeric,
                 disponible numeric, condicion text)
LANGUAGE sql STABLE SECURITY INVOKER AS $$
    WITH contexto AS (
        SELECT e.tenant_id, e.ejercicio_id, e.moneda
        FROM pacc.ejercicio e
        JOIN pacc.institucion i USING (tenant_id)
        JOIN pacc.organizacion d USING (tenant_id)
        WHERE i.activa AND e.tenant_id=$1 AND e.ejercicio_id=$2 AND e.moneda=$3
            AND d.nodo_id=$4 AND d.activa AND d.tipo='departamento'
            AND ($5 IS NULL OR EXISTS (SELECT FROM pacc.proyecto p WHERE p.tenant_id=$1
                AND p.ejercicio_id=$2 AND p.proyecto_id=$5 AND p.activo))
            AND ($6 IS NULL OR EXISTS (SELECT FROM pacc.fuente f WHERE f.tenant_id=$1
                AND f.ejercicio_id=$2 AND f.fuente_id=$6 AND f.activo))
    ), niveles(orden, nivel, departamento_id, proyecto_id, fuente_id) AS (
        VALUES (1,'INSTITUCIONAL',NULL::bigint,NULL::bigint,NULL::bigint),
               (2,'DEPARTAMENTAL',$4,NULL,NULL),
               (3,'PROYECTO',NULL,$5,NULL),
               (4,'PARTICIPACION',$4,$5,NULL),
               (5,'PROYECTO',NULL,$5,$6)
    )
    SELECT n.nivel, t.techo_id, t.revision, t.monto, t.disponible,
        CASE WHEN t.techo_id IS NULL THEN 'TECHO_NO_CONFIGURADO'
             WHEN t.monto = 0 THEN 'CERO'
             WHEN t.disponible = 0 THEN 'AGOTADO'
             ELSE 'DISPONIBLE' END
    FROM contexto c CROSS JOIN niveles n
    LEFT JOIN pacc.techo t ON t.tenant_id=c.tenant_id AND t.ejercicio_id=c.ejercicio_id
        AND t.moneda=c.moneda AND t.nivel=n.nivel
        AND t.departamento_id IS NOT DISTINCT FROM n.departamento_id
        AND t.proyecto_id IS NOT DISTINCT FROM n.proyecto_id
        AND t.fuente_id IS NOT DISTINCT FROM n.fuente_id
    WHERE n.orden <= 2
       OR (n.orden IN (3,4) AND $5 IS NOT NULL)
       OR (n.orden=5 AND $5 IS NOT NULL AND $6 IS NOT NULL)
    ORDER BY n.orden
$$;

CREATE OR REPLACE FUNCTION pacc.guardar_cabecera(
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
        PERFORM pacc.exigir_participacion(institucion,ejercicio,departamento,proyecto);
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

CREATE OR REPLACE FUNCTION pacc.validar_referencias_captura(institucion bigint, ejercicio bigint, departamento bigint,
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
        IF NOT EXISTS (SELECT FROM pacc.techo t WHERE t.tenant_id=institucion AND t.ejercicio_id=ejercicio
                AND t.nivel='PARTICIPACION' AND t.departamento_id=departamento AND t.proyecto_id=proyecto
                AND t.monto>0) THEN
            RAISE EXCEPTION 'Departamento sin participación' USING ERRCODE='PH002', COLUMN='proyectoId';
        END IF;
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

CREATE OR REPLACE FUNCTION pacc.aprobar_presupuesto(institucion bigint,operador text,departamento bigint,objetivo text,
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
                COLUMN=CASE WHEN nivel IN ('INSTITUCIONAL','DEPARTAMENTAL','PROYECTO','PARTICIPACION') THEN nivel ELSE 'aplicable' END;
        WHEN foreign_key_violation THEN
            RAISE EXCEPTION 'Ámbito no disponible' USING ERRCODE='PH002',COLUMN='ejercicioId';
    END;
    PERFORM pacc.exigir_periodo_abierto(institucion,r.ejercicio_id,r.periodo_id);
    PERFORM pacc.registrar_transicion(r,v,operador,operacion,'AprobarPresupuesto','aprobado_presupuesto',comentario,total);
END $$;

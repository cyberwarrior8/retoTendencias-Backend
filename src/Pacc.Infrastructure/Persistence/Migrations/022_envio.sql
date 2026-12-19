-- BE-04-01. Historial confirmado por sujeto y referencia de operación.
CREATE TABLE pacc.transicion_requerimiento (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    requerimiento_id text NOT NULL,
    revision bigint NOT NULL CHECK (revision>1),
    sujeto text NOT NULL CHECK (btrim(sujeto)<>''),
    referencia uuid NOT NULL,
    accion text NOT NULL CHECK (btrim(accion)<>''),
    motivo text CHECK (length(btrim(motivo)) BETWEEN 1 AND 1000),
    monto numeric(18,2) NOT NULL CHECK (monto>=0),
    PRIMARY KEY (tenant_id,sujeto,referencia),
    UNIQUE (tenant_id,ejercicio_id,requerimiento_id,revision),
    FOREIGN KEY (tenant_id,ejercicio_id,requerimiento_id,revision) REFERENCES pacc.revision_requerimiento
);
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.transicion_requerimiento
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento();
ALTER TABLE pacc.transicion_requerimiento ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.transicion_requerimiento FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.transicion_requerimiento TO pacc_app;

-- El estado de la bandeja corresponde a la última revisión, incluso tras una devolución.
CREATE VIEW pacc.requerimiento_actual WITH (security_invoker=true) AS
    SELECT r.tenant_id,r.ejercicio_id,r.periodo_id,r.departamento_id,r.requerimiento_id,
        v.revision,v.estado,v.numero_lineas,v.proyecto_id,v.fuente_id,v.area_id,v.responsable_id,v.instante,
        e.anio,e.moneda
    FROM pacc.requerimiento r JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
    CROSS JOIN LATERAL (
        SELECT * FROM pacc.revision_requerimiento h
        WHERE h.tenant_id=r.tenant_id AND h.ejercicio_id=r.ejercicio_id AND h.requerimiento_id=r.requerimiento_id
        ORDER BY h.revision DESC LIMIT 1
    ) v;
GRANT SELECT ON pacc.requerimiento_actual TO pacc_app;

-- Misma selección y orden de bloqueo que 009, sin reservar ni cambiar revisiones de techo.
CREATE FUNCTION pacc.comprobar_saldo(r pacc.requerimiento,v pacc.revision_requerimiento,total numeric)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    divisa text;
    ids bigint[];
    nivel_faltante text;
    limite record;
BEGIN
    SELECT moneda INTO STRICT divisa FROM pacc.ejercicio
    WHERE tenant_id=r.tenant_id AND ejercicio_id=r.ejercicio_id FOR SHARE;
    SELECT array_agg(a.techo_id ORDER BY a.techo_id),min(a.nivel) FILTER (WHERE a.techo_id IS NULL)
    INTO ids,nivel_faltante FROM pacc.techos_aplicables(r.tenant_id,r.ejercicio_id,divisa,
        r.departamento_id,v.proyecto_id,v.fuente_id) a;
    IF ids IS NULL THEN
        RAISE EXCEPTION 'Ámbito no disponible' USING ERRCODE='PH002',COLUMN='ejercicioId';
    END IF;
    IF nivel_faltante IS NOT NULL THEN
        RAISE EXCEPTION 'TECHO_NO_CONFIGURADO' USING ERRCODE='P9002',COLUMN=nivel_faltante;
    END IF;
    FOR limite IN
        SELECT disponible,nivel FROM pacc.techo
        WHERE tenant_id=r.tenant_id AND ejercicio_id=r.ejercicio_id AND moneda=divisa AND techo_id=ANY(ids)
        ORDER BY CASE nivel WHEN 'INSTITUCIONAL' THEN 1 WHEN 'DEPARTAMENTAL' THEN 2 ELSE 3 END,
            fuente_id NULLS FIRST,techo_id FOR SHARE
    LOOP
        IF limite.disponible<total THEN
            RAISE EXCEPTION 'PRESUPUESTO_INSUFICIENTE' USING ERRCODE='P9001',COLUMN=limite.nivel;
        END IF;
    END LOOP;
    IF ids IS DISTINCT FROM (SELECT array_agg(a.techo_id ORDER BY a.techo_id)
        FROM pacc.techos_aplicables(r.tenant_id,r.ejercicio_id,divisa,
            r.departamento_id,v.proyecto_id,v.fuente_id) a) THEN
        RAISE EXCEPTION 'Cambió el conjunto de techos' USING ERRCODE='40001';
    END IF;
END $$;

-- Solo los comandos validados llaman a este auxiliar, con la cabecera bloqueada.
CREATE FUNCTION pacc.registrar_transicion(r pacc.requerimiento,v pacc.revision_requerimiento,
    operador text,operacion uuid,actuar text,destino text,comentario text,total numeric)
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
        sujeto,referencia,accion,motivo,monto)
    VALUES (r.tenant_id,r.ejercicio_id,r.requerimiento_id,nueva.revision,operador,operacion,actuar,comentario,total);
    contexto := jsonb_build_object('periodoId',r.periodo_id,'departamentoId',r.departamento_id,'montoAnual',total);
    PERFORM pacc.auditar(r.tenant_id,operador,actuar,'requerimiento',r.requerimiento_id,nueva.revision,
        contexto || pacc.campos_cabecera(v),contexto || pacc.campos_cabecera(nueva));
END $$;

CREATE FUNCTION pacc.enviar_revision(institucion bigint,operador text,departamento bigint,objetivo text,
    esperada bigint,operacion uuid,comentario text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    r pacc.requerimiento;
    v pacc.revision_requerimiento;
    previa pacc.transicion_requerimiento;
    total numeric;
    hoy date;
BEGIN
    IF institucion IS NULL OR departamento IS NULL OR
        current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('transicion:'||institucion::text||':'||operacion::text,0));
    SELECT * INTO r FROM pacc.requerimiento
    WHERE tenant_id=institucion AND departamento_id=departamento AND requerimiento_id=objetivo FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    SELECT * INTO previa FROM pacc.transicion_requerimiento
    WHERE tenant_id=institucion AND sujeto=operador AND referencia=operacion;
    IF FOUND THEN
        IF (previa.requerimiento_id,previa.revision-1,previa.accion,previa.motivo)
            IS DISTINCT FROM (objetivo,esperada,'EnviarRevision'::text,comentario) THEN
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
    IF v.estado NOT IN ('borrador','corregido') THEN
        RAISE EXCEPTION 'Transición no disponible' USING ERRCODE='PT001';
    END IF;
    PERFORM pg_advisory_xact_lock_shared(hashtextextended('catalogo:'||institucion::text,0));
    PERFORM pacc.exigir_periodo_abierto(institucion,r.ejercicio_id,r.periodo_id);
    IF v.proyecto_id IS NULL OR v.fuente_id IS NULL OR v.area_id IS NULL OR v.responsable_id IS NULL THEN
        RAISE EXCEPTION 'Cabecera incompleta' USING ERRCODE='PT002',
            COLUMN=CASE WHEN v.proyecto_id IS NULL THEN 'proyectoId' WHEN v.fuente_id IS NULL THEN 'fuenteId'
                WHEN v.area_id IS NULL THEN 'areaId' ELSE 'responsableId' END;
    END IF;
    PERFORM pacc.validar_referencias_captura(institucion,r.ejercicio_id,departamento,
        v.proyecto_id,v.fuente_id,v.area_id,v.responsable_id);
    SELECT sum(importe_anual) INTO total FROM pacc.linea_requerimiento
    WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id AND requerimiento_id=objetivo AND revision=esperada;
    IF coalesce(total,0)<=0 OR EXISTS (
        SELECT FROM pacc.linea_requerimiento WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id
            AND requerimiento_id=objetivo AND revision=esperada
            AND (rubro IS NULL OR precio_unitario<=0 OR cantidad_t1+cantidad_t2+cantidad_t3+cantidad_t4<=0)
    ) THEN
        RAISE EXCEPTION 'Detalle incompleto' USING ERRCODE='PT003',COLUMN='lineas';
    END IF;
    -- Tomar la fecha y verificar los maestros después de obtener los saldos bloqueados.
    -- Un cambio de techo puede haberse confirmado junto con la inactivación de una unidad.
    PERFORM pacc.comprobar_saldo(r,v,total);
    hoy := (clock_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date;
    IF EXISTS (
        WITH solicitadas AS (
            SELECT DISTINCT codigo_insumo,revision_insumo FROM pacc.linea_requerimiento
            WHERE tenant_id=institucion AND ejercicio_id=r.ejercicio_id
              AND requerimiento_id=objetivo AND revision=esperada
        ), vigentes AS (
            SELECT i.codigo_insumo,i.revision FROM solicitadas s
            CROSS JOIN LATERAL (
                SELECT * FROM pacc.insumo c
                WHERE c.tenant_id=institucion AND c.codigo_insumo=s.codigo_insumo AND c.vigente_desde<=hoy
                ORDER BY c.vigente_desde DESC,c.revision DESC LIMIT 1
            ) i
            JOIN pacc.unspsc u USING (tenant_id,codigo_unspsc)
            JOIN pacc.auxiliares_presupuestarios a USING (tenant_id,codigo_auxiliar)
            JOIN pacc.unidades_medida m USING (tenant_id,codigo_unidad)
            WHERE i.estado='ACTIVO' AND u.activo AND a.activo AND m.activo
            FOR SHARE OF u,a,m
        )
        SELECT FROM solicitadas s WHERE NOT EXISTS (SELECT FROM vigentes i
            WHERE i.codigo_insumo=s.codigo_insumo AND i.revision=s.revision_insumo)
    ) THEN
        RAISE EXCEPTION 'Catálogo modificado' USING ERRCODE='PT004',COLUMN='lineas';
    END IF;
    -- Una reactivación del maestro puede incorporar a la vez un nuevo techo general.
    PERFORM pacc.comprobar_saldo(r,v,total);
    IF hoy IS DISTINCT FROM (clock_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date THEN
        RAISE EXCEPTION 'Cambió la fecha de vigencia' USING ERRCODE='40001';
    END IF;
    PERFORM pacc.exigir_periodo_abierto(institucion,r.ejercicio_id,r.periodo_id);
    PERFORM pacc.registrar_transicion(r,v,operador,operacion,'EnviarRevision','en_revision',comentario,total);
END $$;

REVOKE ALL ON FUNCTION pacc.comprobar_saldo(pacc.requerimiento,pacc.revision_requerimiento,numeric),
    pacc.registrar_transicion(pacc.requerimiento,pacc.revision_requerimiento,text,uuid,text,text,text,numeric),
    pacc.enviar_revision(bigint,text,bigint,text,bigint,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.enviar_revision(bigint,text,bigint,text,bigint,uuid,text) TO pacc_app;

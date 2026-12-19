-- BE-05-01. El registro previo sobrevive a la pérdida de conexión durante el cálculo.
CREATE TABLE pacc.consolidacion (
    tenant_id bigint NOT NULL,
    operacion uuid NOT NULL,
    sujeto text NOT NULL CHECK (btrim(sujeto)<>''),
    ejercicio_id bigint NOT NULL,
    periodo_id bigint NOT NULL,
    revision_periodo bigint NOT NULL CHECK (revision_periodo>0),
    motivo text CHECK (length(motivo) BETWEEN 1 AND 1000),
    iniciada timestamptz NOT NULL DEFAULT clock_timestamp(),
    version_id bigint,
    error text,
    duplicados jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(duplicados)='array'),
    PRIMARY KEY (tenant_id,operacion),
    UNIQUE (tenant_id,version_id),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id) REFERENCES pacc.periodo(tenant_id,ejercicio_id,periodo_id),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id,version_id)
        REFERENCES pacc.version_plan(tenant_id,ejercicio_id,periodo_id,version_id),
    CHECK (error IS NULL OR version_id IS NULL)
);
ALTER TABLE pacc.consolidacion ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.consolidacion FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.consolidacion TO pacc_app;

-- El administrador de arranque se autoriza en la API. El emisor y sus permisos proceden del directorio.
CREATE FUNCTION pacc.iniciar_consolidacion(t bigint,actor text,e bigint,p bigint,r bigint,op uuid,razon text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    previa pacc.consolidacion;
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.institucion WHERE tenant_id=t AND activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('plan:'||t::text||':'||op::text,0));
    SELECT * INTO previa FROM pacc.consolidacion WHERE tenant_id=t AND operacion=op;
    IF FOUND THEN
        IF (previa.sujeto,previa.ejercicio_id,previa.periodo_id,previa.revision_periodo,previa.motivo)
            IS DISTINCT FROM (actor,e,p,r,razon) THEN
            RAISE EXCEPTION 'Referencia incompatible' USING ERRCODE='PH001';
        END IF;
        IF previa.error IS NOT NULL THEN
            UPDATE pacc.consolidacion SET error=NULL WHERE tenant_id=t AND operacion=op;
        END IF;
        RETURN;
    END IF;
    IF EXISTS (SELECT FROM pacc.version_plan WHERE tenant_id=t AND operacion=op) THEN
        RAISE EXCEPTION 'Referencia ya utilizada' USING ERRCODE='PH001';
    END IF;
    PERFORM FROM pacc.periodo WHERE tenant_id=t AND ejercicio_id=e AND periodo_id=p;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    INSERT INTO pacc.consolidacion(tenant_id,operacion,sujeto,ejercicio_id,periodo_id,revision_periodo,motivo)
    VALUES (t,op,actor,e,p,r,razon);
END $$;

-- Lectura independiente de las entradas del corte para contrastarlas con el conjunto canónico de 018.
-- Se conservan repeticiones para poder distinguirlas de dos líneas diferentes del mismo grupo.
CREATE VIEW pacc.entradas_consolidacion WITH (security_invoker=true) AS
    SELECT r.tenant_id,r.ejercicio_id,r.periodo_id,r.requerimiento_id,l.linea_id,q.trimestre,
        v.revision,q.importe,q.cantidad,l.precio_unitario,l.codigo_insumo,l.revision_insumo,
        v.proyecto_id,v.fuente_id,r.departamento_id,l.codigo_unspsc,l.rubro,l.codigo_unidad,l.codigo_auxiliar,f.moneda
    FROM pacc.requerimiento r
    JOIN pacc.ejercicio f USING (tenant_id,ejercicio_id)
    CROSS JOIN LATERAL (
        SELECT h.revision,h.estado,h.proyecto_id,h.fuente_id FROM pacc.revision_requerimiento h
        WHERE (h.tenant_id,h.ejercicio_id,h.requerimiento_id)=(r.tenant_id,r.ejercicio_id,r.requerimiento_id)
        ORDER BY h.revision DESC LIMIT 1
    ) v
    JOIN pacc.detalle_requerimiento l ON (l.tenant_id,l.ejercicio_id,l.requerimiento_id,l.revision)
        =(r.tenant_id,r.ejercicio_id,r.requerimiento_id,v.revision)
    CROSS JOIN LATERAL (VALUES (1,l.cantidad_t1,l.importe_t1),(2,l.cantidad_t2,l.importe_t2),
        (3,l.cantidad_t3,l.importe_t3),(4,l.cantidad_t4,l.importe_t4)) q(trimestre,cantidad,importe)
    WHERE v.estado='aprobado_presupuesto' AND q.cantidad>0;

CREATE FUNCTION pacc.verificar_entradas(t bigint,e bigint,p bigint,id bigint) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    conflicto boolean;
    incidencias jsonb;
BEGIN
    -- Cada entrada debe coincidir en identidad y datos con un único origen, y viceversa.
    WITH entradas AS (
        SELECT a.*,count(*) OVER (PARTITION BY requerimiento_id,linea_id,trimestre) AS veces
        FROM pacc.entradas_consolidacion a WHERE tenant_id=t AND ejercicio_id=e AND periodo_id=p
    ), canonicas AS (
        SELECT o.*,g.departamento_id,g.codigo_unspsc,g.rubro,g.codigo_unidad,g.codigo_auxiliar,g.moneda
        FROM pacc.procedencia_plan o JOIN pacc.grupo_plan g USING (tenant_id,version_id,grupo_id)
        WHERE o.tenant_id=t AND o.version_id=id
    ), cotejo AS (
        SELECT a.requerimiento_id,a.linea_id,a.trimestre,a.revision,a.veces,
            (a.revision,a.importe,a.cantidad,a.precio_unitario,a.codigo_insumo,a.revision_insumo,
             a.proyecto_id,a.fuente_id,a.departamento_id,a.codigo_unspsc,a.rubro,a.codigo_unidad,a.codigo_auxiliar,a.moneda)
            IS DISTINCT FROM
            (c.revision,c.importe,c.cantidad,c.precio_unitario,c.codigo_insumo,c.revision_insumo,
             c.proyecto_id,c.fuente_id,c.departamento_id,c.codigo_unspsc,c.rubro,c.codigo_unidad,c.codigo_auxiliar,c.moneda)
            AS incompatible
        FROM entradas a FULL JOIN canonicas c USING (requerimiento_id,linea_id,trimestre)
    )
    SELECT bool_or(incompatible),coalesce(jsonb_agg(DISTINCT jsonb_build_object(
        'requerimientoId',requerimiento_id,'lineaId',linea_id,'trimestre',trimestre,
        'revision',revision,'repeticiones',veces-1)) FILTER (WHERE veces>1),'[]'::jsonb)
    INTO conflicto,incidencias FROM cotejo;
    IF conflicto IS DISTINCT FROM false THEN
        RAISE EXCEPTION 'Origen contradictorio' USING ERRCODE='PV001';
    END IF;
    RETURN incidencias;
END $$;

CREATE FUNCTION pacc.consolidar(t bigint,actor text,op uuid)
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
    ELSIF periodo.estado NOT IN ('abierto','cerrado') THEN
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

REVOKE ALL ON FUNCTION pacc.iniciar_consolidacion(bigint,text,bigint,bigint,bigint,uuid,text),
    pacc.verificar_entradas(bigint,bigint,bigint,bigint),pacc.consolidar(bigint,text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.iniciar_consolidacion(bigint,text,bigint,bigint,bigint,uuid,text),
    pacc.consolidar(bigint,text,uuid) TO pacc_app;

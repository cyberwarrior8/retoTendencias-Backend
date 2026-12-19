-- BE-05-03. Los documentos son inmutables. BE-05-04 aportará decisiones y publicación a esta vista.
CREATE VIEW pacc.estado_version WITH (security_invoker=true) AS
    SELECT tenant_id,ejercicio_id,periodo_id,version_id,'consolidado'::text AS estado,
        1::bigint AS revision,false AS publicada_vigente
    FROM pacc.version_plan;
GRANT SELECT ON pacc.estado_version TO pacc_app;

-- La versión identifica el contenido, el origen, el UUID, el motivo y el actor. Este recibo
-- conserva también las precondiciones de la recuperación para distinguir otro intento.
CREATE TABLE pacc.recuperacion_plan (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    periodo_id bigint NOT NULL,
    version_id bigint NOT NULL,
    version_anterior bigint NOT NULL,
    revision_anterior bigint NOT NULL CHECK (revision_anterior>0),
    revision_periodo bigint NOT NULL CHECK (revision_periodo>0),
    PRIMARY KEY (tenant_id,version_id),
    CHECK (version_anterior<version_id),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id,version_id)
        REFERENCES pacc.version_plan(tenant_id,ejercicio_id,periodo_id,version_id),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id,version_anterior)
        REFERENCES pacc.version_plan(tenant_id,ejercicio_id,periodo_id,version_id)
);
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.recuperacion_plan
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento();
ALTER TABLE pacc.recuperacion_plan ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.recuperacion_plan FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.recuperacion_plan TO pacc_app;

-- La API comprueba administrador institucional con planes.recuperar en el directorio de arranque.
CREATE FUNCTION pacc.recuperar_plan(t bigint,actor text,p bigint,origen bigint,actual bigint,esperada bigint,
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
    IF periodo.estado NOT IN ('abierto','cerrado') THEN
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
REVOKE ALL ON FUNCTION pacc.recuperar_plan(bigint,text,bigint,bigint,bigint,bigint,bigint,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.recuperar_plan(bigint,text,bigint,bigint,bigint,bigint,bigint,uuid,text) TO pacc_app;

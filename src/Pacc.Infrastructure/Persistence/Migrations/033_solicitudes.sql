-- BE-06-03. La línea, el importe y la modalidad se leen del proceso confirmado.
CREATE TABLE pacc.solicitud_compra (
    tenant_id bigint NOT NULL,
    solicitud_id bigint GENERATED ALWAYS AS IDENTITY,
    proceso_id bigint NOT NULL,
    expediente_id bigint NOT NULL,
    sujeto text NOT NULL CHECK (btrim(sujeto)<>''),
    operacion uuid NOT NULL CHECK (operacion<>'00000000-0000-0000-0000-000000000000'),
    creada timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,solicitud_id),
    UNIQUE (tenant_id,solicitud_id,expediente_id),
    UNIQUE (tenant_id,proceso_id),
    UNIQUE (tenant_id,operacion),
    FOREIGN KEY (tenant_id,proceso_id,expediente_id)
        REFERENCES pacc.expediente(tenant_id,proceso_id,expediente_id)
);
ALTER TABLE pacc.solicitud_compra ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.solicitud_compra FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.solicitud_compra TO pacc_app;
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.solicitud_compra
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento();

CREATE FUNCTION pacc.generar_solicitud(t bigint,actor text,proceso bigint,esperada bigint,op uuid)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    actual pacc.proceso_compra;
    previa pacc.solicitud_compra;
    carpeta bigint;
    id bigint;
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('solicitud:'||t::text||':'||op::text,0));
    SELECT * INTO actual FROM pacc.proceso_compra WHERE tenant_id=t AND proceso_id=proceso FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    PERFORM pacc.exigir_compras(t,actor,true);
    SELECT * INTO previa FROM pacc.solicitud_compra WHERE tenant_id=t AND operacion=op;
    IF FOUND THEN
        IF (previa.sujeto,previa.proceso_id,esperada) IS DISTINCT FROM (actor,proceso,1::bigint) THEN
            RAISE EXCEPTION 'Referencia reutilizada' USING ERRCODE='PH001';
        END IF;
        RETURN previa.solicitud_id;
    END IF;
    IF actual.revision IS DISTINCT FROM esperada THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PH003';
    END IF;
    IF EXISTS (SELECT FROM pacc.solicitud_compra WHERE tenant_id=t AND proceso_id=proceso) THEN
        RAISE EXCEPTION 'El proceso ya tiene solicitud' USING ERRCODE='PC606';
    END IF;
    -- Una publicación posterior no rompe un vínculo de 031 ya confirmado.
    SELECT x.expediente_id INTO carpeta FROM pacc.expediente x
      WHERE x.tenant_id=t AND x.proceso_id=proceso AND actual.estado='iniciado'
        AND EXISTS (SELECT FROM pacc.origen_compra c WHERE c.tenant_id=t AND c.proceso_id=proceso)
        AND NOT EXISTS (
            SELECT FROM pacc.origen_plan o
            WHERE (o.tenant_id,o.version_id,o.grupo_id)=(t,actual.version_id,actual.grupo_id)
            AND NOT EXISTS (SELECT FROM pacc.origen_compra c
                WHERE (c.tenant_id,c.proceso_id,c.requerimiento_id,c.linea_id,c.trimestre)
                    =(t,proceso,o.requerimiento_id,o.linea_id,o.trimestre)));
    IF NOT FOUND THEN RAISE EXCEPTION 'Proceso incompleto o inactivo' USING ERRCODE='PC607'; END IF;
    INSERT INTO pacc.solicitud_compra(tenant_id,proceso_id,expediente_id,sujeto,operacion)
        VALUES(t,proceso,carpeta,actor,op) RETURNING solicitud_id INTO STRICT id;
    PERFORM pacc.auditar(t,actor,'GenerarSolicitud','solicitud_compra',id::text,1,NULL,
        jsonb_build_object('estado','creado','revision',1,'periodoId',actual.periodo_id,'procesoId',proceso,
            'expedienteId',carpeta,'versionId',actual.version_id,'grupoId',actual.grupo_id,'referenciaOperacion',op));
    RETURN id;
END $$;
REVOKE ALL ON FUNCTION pacc.generar_solicitud(bigint,text,bigint,bigint,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.generar_solicitud(bigint,text,bigint,bigint,uuid) TO pacc_app;

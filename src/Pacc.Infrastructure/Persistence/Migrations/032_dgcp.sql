-- INT-02-01. Archivo JSON de ensayo y diagnóstico de una generación sin transporte.
CREATE TABLE pacc.generacion_dgcp (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    periodo_id bigint NOT NULL,
    version_id bigint NOT NULL,
    revision_publicacion bigint NOT NULL DEFAULT 3 CHECK (revision_publicacion=3),
    referencia uuid NOT NULL CHECK (referencia<>'00000000-0000-0000-0000-000000000000'),
    sujeto text NOT NULL CHECK (btrim(sujeto)<>''),
    formato text NOT NULL CHECK (formato ~ '^[A-Z0-9_-]{1,64}$'),
    canal text NOT NULL DEFAULT 'simulador_local' CHECK (canal='simulador_local'),
    generado timestamptz NOT NULL DEFAULT clock_timestamp(),
    estado text NOT NULL,
    filas integer NOT NULL,
    archivo bytea,
    codigo_error text,
    campo_error text,
    PRIMARY KEY (tenant_id,referencia),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id,version_id,revision_publicacion)
        REFERENCES pacc.decision_plan(tenant_id,ejercicio_id,periodo_id,version_id,revision),
    CHECK ((estado='preparado' AND formato='PACC-DGCP-ENSAYO-V1' AND filas>0
            AND archivo IS NOT NULL AND octet_length(archivo) BETWEEN 1 AND 20000000 AND codigo_error IS NULL AND campo_error IS NULL)
        OR (estado='rechazado' AND filas=0 AND archivo IS NULL
            AND codigo_error IS NOT NULL AND campo_error IS NOT NULL))
);
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.generacion_dgcp
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento();
ALTER TABLE pacc.generacion_dgcp ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.generacion_dgcp FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.generacion_dgcp TO pacc_app;

-- El administrador y sus permisos proceden del directorio de arranque. La función mantiene el
-- vínculo al corte e impide confirmar sobre una publicación sustituida durante la preparación.
CREATE FUNCTION pacc.guardar_dgcp(t bigint,p bigint,v bigint,actor text,op uuid,esquema text,
    cantidad integer,documento bytea,codigo text,campo text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    publicada pacc.version_publicada;
    resultado text := CASE WHEN codigo IS NULL THEN 'preparado' ELSE 'rechazado' END;
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.institucion WHERE tenant_id=t AND activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    PERFORM FROM pacc.periodo WHERE tenant_id=t AND periodo_id=p FOR SHARE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    SELECT * INTO publicada FROM pacc.version_publicada WHERE tenant_id=t AND periodo_id=p;
    IF NOT FOUND OR publicada.version_id IS DISTINCT FROM v THEN
        RAISE EXCEPTION 'Publicación no vigente' USING ERRCODE='PD001';
    END IF;
    INSERT INTO pacc.generacion_dgcp(tenant_id,ejercicio_id,periodo_id,version_id,referencia,sujeto,formato,
        estado,filas,archivo,codigo_error,campo_error)
    VALUES (t,publicada.ejercicio_id,p,v,op,actor,esquema,resultado,cantidad,documento,codigo,campo);
    PERFORM pacc.auditar(t,actor,'GenerarDgcp','generacion_dgcp',op::text,1,NULL,
        jsonb_build_object('ejercicioId',publicada.ejercicio_id,'periodoId',p,'versionId',v,'revisionPublicacion',3,
            'corte',publicada.corte,'total',publicada.total,'moneda',publicada.moneda,'filas',cantidad,
            'estado',resultado,'codigoError',codigo));
END $$;
REVOKE ALL ON FUNCTION pacc.guardar_dgcp(bigint,bigint,bigint,text,uuid,text,integer,bytea,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.guardar_dgcp(bigint,bigint,bigint,text,uuid,text,integer,bytea,text,text) TO pacc_app;

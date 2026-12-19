-- BE-09-02. Mantener las referencias de la orden aunque luego se cierre su partida.
CREATE TABLE pacc.detalle_orden (
    tenant_id bigint NOT NULL,
    registro_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    proveedor text CHECK (proveedor=btrim(proveedor) AND length(proveedor) BETWEEN 1 AND 120
        AND proveedor !~ '[[:cntrl:]]'),
    partida_id bigint,
    PRIMARY KEY (tenant_id,registro_id),
    FOREIGN KEY (tenant_id,registro_id) REFERENCES pacc.registro_ejecucion,
    FOREIGN KEY (tenant_id,ejercicio_id,partida_id) REFERENCES pacc.partida,
    CHECK (proveedor IS NOT NULL OR partida_id IS NOT NULL)
);
ALTER TABLE pacc.detalle_orden ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.detalle_orden FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.detalle_orden TO pacc_app;
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.detalle_orden
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento();

CREATE FUNCTION pacc.documentar_ejecucion(t bigint,actor text,sol bigint,carpeta bigint,clase text,
    nro text,padre bigint,divisa text,monto numeric,unidades numeric,dia date,op uuid,empresa text,partida_elegida bigint)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    previo boolean;
    id bigint;
    ejercicio bigint;
    detalle pacc.detalle_orden;
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('ejecucion:'||t::text||':'||op::text,0));
    previo:=EXISTS (SELECT FROM pacc.registro_ejecucion WHERE tenant_id=t AND operacion=op);
    id:=pacc.registrar_ejecucion(t,actor,sol,carpeta,clase,nro,padre,divisa,monto,unidades,dia,op);
    IF previo THEN
        SELECT * INTO detalle FROM pacc.detalle_orden WHERE tenant_id=t AND registro_id=id;
        IF (detalle.proveedor,detalle.partida_id) IS DISTINCT FROM (empresa,partida_elegida) THEN
            RAISE EXCEPTION 'Referencia reutilizada' USING ERRCODE='PH001';
        END IF;
    ELSIF empresa IS NOT NULL OR partida_elegida IS NOT NULL THEN
        IF clase<>'orden' THEN RAISE EXCEPTION 'Origen incompatible' USING ERRCODE='PE702'; END IF;
        SELECT p.ejercicio_id INTO STRICT ejercicio FROM pacc.solicitud_compra s
            JOIN pacc.proceso_compra p USING (tenant_id,proceso_id)
            WHERE s.tenant_id=t AND s.solicitud_id=sol;
        IF partida_elegida IS NOT NULL THEN
            PERFORM FROM pacc.partida b WHERE b.tenant_id=t AND b.ejercicio_id=ejercicio
                AND b.partida_id=partida_elegida AND b.activo FOR SHARE;
            IF NOT FOUND THEN RAISE no_data_found; END IF;
        END IF;
        INSERT INTO pacc.detalle_orden(tenant_id,registro_id,ejercicio_id,proveedor,partida_id)
            VALUES(t,id,ejercicio,empresa,partida_elegida);
    END IF;
    RETURN id;
END $$;
REVOKE ALL ON FUNCTION pacc.documentar_ejecucion(bigint,text,bigint,bigint,text,text,bigint,text,numeric,numeric,date,uuid,text,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.documentar_ejecucion(bigint,text,bigint,bigint,text,text,bigint,text,numeric,numeric,date,uuid,text,bigint) TO pacc_app;
REVOKE EXECUTE ON FUNCTION pacc.registrar_ejecucion(bigint,text,bigint,bigint,text,text,bigint,text,numeric,numeric,date,uuid) FROM pacc_app;

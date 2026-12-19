-- BE-02-01. Aplicar como pacc_migration en una sola transacción.
CREATE TABLE pacc.periodo (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    periodo_id bigint GENERATED ALWAYS AS IDENTITY,
    desde date NOT NULL,
    hasta date NOT NULL,
    estado text NOT NULL DEFAULT 'creado' CHECK (estado IN ('creado','abierto','suspendido','cerrado')),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    PRIMARY KEY (tenant_id,periodo_id),
    UNIQUE (tenant_id,ejercicio_id,periodo_id),
    UNIQUE (tenant_id,ejercicio_id,desde,hasta),
    FOREIGN KEY (tenant_id,ejercicio_id) REFERENCES pacc.ejercicio,
    CHECK (isfinite(desde) AND isfinite(hasta) AND desde<=hasta)
);
ALTER TABLE pacc.periodo ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.periodo FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.periodo TO pacc_app;

-- Fechas inclusivas del calendario fiscal. El instante de decisión se toma tras el bloqueo.
CREATE FUNCTION pacc.en_plazo(desde date,hasta date,instante timestamptz) RETURNS boolean
LANGUAGE sql STABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
    SELECT (instante AT TIME ZONE 'America/Santo_Domingo')::date BETWEEN desde AND hasta
$$;
CREATE FUNCTION pacc.acciones_periodo(estado text) RETURNS text[]
LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
    SELECT CASE estado
        WHEN 'creado' THEN ARRAY['abrir']
        WHEN 'abierto' THEN ARRAY['suspender','cerrar']
        WHEN 'suspendido' THEN ARRAY['reabrir','cerrar']
        WHEN 'cerrado' THEN ARRAY['reabrir']
        ELSE ARRAY[]::text[] END
$$;

-- Punto común para guardar, importar o enviar en la misma transacción de negocio.
CREATE FUNCTION pacc.exigir_periodo_abierto(institucion bigint, ejercicio bigint, objetivo bigint)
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
    IF actual.estado<>'abierto' OR NOT pacc.en_plazo(actual.desde,actual.hasta,clock_timestamp()) THEN
        RAISE EXCEPTION 'Periodo fuera de captura' USING ERRCODE='PP003';
    END IF;
END $$;

CREATE FUNCTION pacc.gestionar_periodo(institucion bigint, sujeto text, accion text, objetivo bigint,
    esperada bigint, ejercicio bigint, inicio date, fin date) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    previa pacc.periodo;
    guardada pacc.periodo;
    fiscal smallint;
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
        IF accion IS NULL OR NOT accion=ANY(pacc.acciones_periodo(previa.estado)) THEN
            RAISE EXCEPTION 'Cambio de estado no permitido' USING ERRCODE='PP002';
        END IF;
        UPDATE pacc.periodo SET revision=revision+1,
            estado=CASE accion WHEN 'cerrar' THEN 'cerrado' WHEN 'suspender' THEN 'suspendido' ELSE 'abierto' END
        WHERE tenant_id=institucion AND periodo_id=objetivo RETURNING * INTO guardada;
    END IF;
    PERFORM pacc.auditar(institucion,sujeto,accion,'periodo',guardada.periodo_id::text,guardada.revision,
        CASE WHEN previa.periodo_id IS NOT NULL THEN to_jsonb(previa) END,to_jsonb(guardada));
    RETURN guardada.periodo_id;
END $$;
REVOKE ALL ON FUNCTION pacc.gestionar_periodo(bigint,text,text,bigint,bigint,bigint,date,date),
    pacc.exigir_periodo_abierto(bigint,bigint,bigint),pacc.acciones_periodo(text),
    pacc.en_plazo(date,date,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.gestionar_periodo(bigint,text,text,bigint,bigint,bigint,date,date),
    pacc.exigir_periodo_abierto(bigint,bigint,bigint),pacc.acciones_periodo(text),
    pacc.en_plazo(date,date,timestamptz) TO pacc_app;

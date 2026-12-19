-- BE-01-02. Ejecutar como pacc_migration en una transacción.
-- Los objetos y las instantáneas se confirman junto con la configuración.
CREATE TABLE pacc.logo_institucion (
    tenant_id bigint NOT NULL REFERENCES pacc.institucion,
    referencia text NOT NULL,
    contenido bytea NOT NULL CHECK (octet_length(contenido) BETWEEN 1 AND 262144),
    PRIMARY KEY (tenant_id, referencia)
);
CREATE TABLE pacc.historial_institucion (
    tenant_id bigint NOT NULL,
    revision bigint NOT NULL,
    instante timestamptz NOT NULL DEFAULT clock_timestamp(),
    sujeto text NOT NULL CHECK (btrim(sujeto) <> ''),
    accion text NOT NULL CHECK (accion IN ('alta','edicion','estado')),
    anterior jsonb,
    posterior jsonb NOT NULL,
    PRIMARY KEY (tenant_id, revision),
    FOREIGN KEY (tenant_id, revision) REFERENCES pacc.configuracion
);

-- Solo el servicio de aplicación establece el ámbito de plataforma, tras comprobar su permiso.
-- Las cuentas de lectura institucional nunca reciben ejecución de estas funciones.
CREATE FUNCTION pacc.instituciones_visibles(objetivo bigint)
RETURNS TABLE (
    tenant_id bigint, codigo text, nombre text, dominio text, activa boolean,
    ejercicio_id bigint, anio smallint, moneda text, parametros jsonb, logo bytea, revision bigint
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT i.tenant_id, i.codigo, i.nombre, i.dominio, i.activa, c.ejercicio_id,
           c.anio_ejercicio, c.moneda_ejercicio, c.parametros, l.contenido, c.revision
    FROM pacc.institucion i
    JOIN pacc.configuracion c ON c.tenant_id=i.tenant_id AND c.vigente
    LEFT JOIN pacc.logo_institucion l ON l.tenant_id=c.tenant_id AND l.referencia=c.logo_ref
    WHERE (objetivo IS NULL OR objetivo=i.tenant_id)
      AND (current_setting('pacc.tenant_id',true)='0'
        OR i.activa AND i.tenant_id::text=current_setting('pacc.tenant_id',true))
    ORDER BY i.codigo;
$$;

CREATE FUNCTION pacc.gestionar_institucion(
    accion text, objetivo bigint, sujeto text, esperada bigint, datos jsonb, logo bytea
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    ambito text := current_setting('pacc.tenant_id',true);
    inst pacc.institucion;
    actual pacc.configuracion;
    ejercicio pacc.ejercicio;
    anterior jsonb;
    nueva bigint;
    referencia text;
    parametros jsonb;
BEGIN
    IF nullif(ambito,'') IS NULL OR
        (ambito <> '0' AND (accion='alta' OR objetivo IS NULL OR objetivo::text<>ambito)) THEN
        RAISE insufficient_privilege;
    END IF;
    IF accion='alta' THEN
        INSERT INTO pacc.institucion (codigo,nombre,dominio)
        VALUES (datos->>'codigo',datos->>'nombre',datos->>'dominio') RETURNING * INTO inst;
        nueva := 1;
    ELSE
        SELECT * INTO inst FROM pacc.institucion WHERE tenant_id=objetivo FOR UPDATE;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        IF NOT inst.activa AND (ambito<>'0' OR accion<>'estado') THEN
            RAISE insufficient_privilege;
        END IF;
        SELECT * INTO actual FROM pacc.configuracion WHERE tenant_id=objetivo AND vigente FOR UPDATE;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        IF actual.revision IS DISTINCT FROM esperada THEN
            RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PI001';
        END IF;
        anterior := to_jsonb(inst) || to_jsonb(actual);
        nueva := actual.revision + 1;
        IF accion='estado' THEN
            IF inst.activa = (datos->>'activa')::boolean THEN
                RAISE EXCEPTION 'Estado sin cambio' USING ERRCODE='PI002';
            END IF;
            UPDATE pacc.institucion SET activa=(datos->>'activa')::boolean
            WHERE tenant_id=objetivo RETURNING * INTO inst;
        ELSIF accion='edicion' AND inst.codigo=datos->>'codigo' THEN
            UPDATE pacc.institucion SET nombre=datos->>'nombre', dominio=datos->>'dominio'
            WHERE tenant_id=objetivo RETURNING * INTO inst;
        ELSE
            RAISE EXCEPTION 'Código inmutable' USING ERRCODE='PI003';
        END IF;
        UPDATE pacc.configuracion SET vigente=false WHERE tenant_id=objetivo AND vigente;
    END IF;

    IF accion='estado' THEN
        ejercicio.ejercicio_id := actual.ejercicio_id;
        referencia := actual.logo_ref;
        parametros := actual.parametros;
    ELSE
        SELECT * INTO ejercicio FROM pacc.ejercicio
        WHERE tenant_id=inst.tenant_id AND anio=(datos->>'anio')::smallint;
        IF NOT FOUND THEN
            INSERT INTO pacc.ejercicio (tenant_id,anio,moneda)
            VALUES (inst.tenant_id,(datos->>'anio')::smallint,datos->>'moneda') RETURNING * INTO ejercicio;
        ELSIF ejercicio.moneda<>datos->>'moneda' THEN
            RAISE EXCEPTION 'Ejercicio incompatible' USING ERRCODE='PI004';
        END IF;
        parametros := datos->'parametros';
        IF logo IS NOT NULL THEN
            referencia := 'logo/' || inst.tenant_id || '/' || nueva || '.png';
            INSERT INTO pacc.logo_institucion VALUES (inst.tenant_id,referencia,logo);
        END IF;
    END IF;

    INSERT INTO pacc.configuracion (tenant_id,revision,ejercicio_id,parametros,logo_ref)
    VALUES (inst.tenant_id,nueva,ejercicio.ejercicio_id,parametros,referencia)
    RETURNING * INTO actual;
    INSERT INTO pacc.historial_institucion (tenant_id,revision,sujeto,accion,anterior,posterior)
    VALUES (inst.tenant_id,nueva,sujeto,accion,anterior,to_jsonb(inst) || to_jsonb(actual));
    RETURN inst.tenant_id;
END $$;

REVOKE ALL ON FUNCTION pacc.instituciones_visibles(bigint),
    pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.instituciones_visibles(bigint),
    pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea) TO pacc_app;

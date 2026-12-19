-- SEC-01-03. El escritor es el propietario de las funciones de negocio.
CREATE TABLE pacc.evento_auditoria (
    evento_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id bigint NOT NULL REFERENCES pacc.institucion,
    sujeto text NOT NULL CHECK (btrim(sujeto) <> ''),
    instante timestamptz NOT NULL DEFAULT clock_timestamp(),
    ip inet NOT NULL,
    correlacion text NOT NULL CHECK (btrim(correlacion) <> ''),
    accion text NOT NULL CHECK (btrim(accion) <> ''),
    entidad text NOT NULL CHECK (btrim(entidad) <> ''),
    clave text NOT NULL CHECK (btrim(clave) <> ''),
    revision bigint NOT NULL CHECK (revision > 0),
    anterior jsonb CHECK (jsonb_typeof(anterior)='object'),
    posterior jsonb CHECK (jsonb_typeof(posterior)='object'),
    CHECK (anterior IS NOT NULL OR posterior IS NOT NULL)
);
CREATE INDEX auditoria_recurso ON pacc.evento_auditoria(tenant_id,entidad,clave,revision);
CREATE INDEX auditoria_instante ON pacc.evento_auditoria(tenant_id,instante,evento_id);
REVOKE ALL ON pacc.evento_auditoria FROM PUBLIC, pacc_app;

CREATE FUNCTION pacc.auditar(bigint,text,text,text,text,bigint,jsonb,jsonb) RETURNS void
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF coalesce(current_setting('pacc.tenant_id',true),'') NOT IN ('0',$1::text) THEN
        RAISE insufficient_privilege;
    END IF;
    INSERT INTO pacc.evento_auditoria
        (tenant_id,sujeto,accion,entidad,clave,revision,anterior,posterior,ip,correlacion)
    VALUES ($1,$2,$3,$4,$5,$6,$7,$8,nullif(current_setting('pacc.ip',true),'')::inet,
            current_setting('pacc.correlacion',true));
EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION 'Auditoría no disponible' USING ERRCODE = 'PA501';
END $$;

-- Lista cerrada. No se copian parámetros libres, rutas ni contenido del logo.
CREATE FUNCTION pacc.campos_institucion(jsonb) RETURNS jsonb
LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
    SELECT jsonb_build_object('codigo',$1->'codigo','nombre',$1->'nombre','dominio',$1->'dominio',
        'activa',$1->'activa','anio',$1->'anio_ejercicio','moneda',$1->'moneda_ejercicio',
        'revision',$1->'revision','tieneLogo',($1->>'logo_ref') IS NOT NULL);
$$;
CREATE FUNCTION pacc.auditar_institucion() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM pacc.auditar(NEW.tenant_id,NEW.sujeto,NEW.accion,'institucion',NEW.tenant_id::text,
        NEW.revision,pacc.campos_institucion(NEW.anterior),pacc.campos_institucion(NEW.posterior));
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION pacc.auditar(bigint,text,text,text,text,bigint,jsonb,jsonb),
    pacc.campos_institucion(jsonb), pacc.auditar_institucion() FROM PUBLIC;
CREATE TRIGGER registrar_institucion AFTER INSERT ON pacc.historial_institucion
FOR EACH ROW EXECUTE FUNCTION pacc.auditar_institucion();

-- Las mutaciones de configuración pasan por gestionar_institucion y su historial.
REVOKE INSERT (tenant_id,revision,ejercicio_id,parametros,logo_ref), UPDATE (vigente)
    ON pacc.configuracion FROM pacc_app;

CREATE TABLE pacc.unspsc (
    tenant_id bigint NOT NULL REFERENCES pacc.institucion,
    codigo_unspsc text NOT NULL CHECK (codigo_unspsc ~ '^[0-9]{8}$'),
    nombre text NOT NULL CHECK (btrim(nombre) <> ''),
    activo boolean NOT NULL DEFAULT true,
    PRIMARY KEY (tenant_id, codigo_unspsc)
);
CREATE TABLE pacc.auxiliares_presupuestarios (
    tenant_id bigint NOT NULL REFERENCES pacc.institucion,
    codigo_auxiliar text NOT NULL CHECK (codigo_auxiliar ~ '^[A-Z0-9.-]{2,20}$'),
    nombre text NOT NULL CHECK (btrim(nombre) <> ''),
    activo boolean NOT NULL DEFAULT true,
    PRIMARY KEY (tenant_id, codigo_auxiliar)
);
CREATE TABLE pacc.unidades_medida (
    tenant_id bigint NOT NULL REFERENCES pacc.institucion,
    codigo_unidad text NOT NULL CHECK (codigo_unidad ~ '^[A-Z0-9]{2,16}$'),
    nombre text NOT NULL CHECK (btrim(nombre) <> ''),
    activo boolean NOT NULL DEFAULT true,
    PRIMARY KEY (tenant_id, codigo_unidad)
);

-- Historial por inserción. Una revisión futura no sustituye a la de hoy.
CREATE TABLE pacc.insumo (
    tenant_id bigint NOT NULL REFERENCES pacc.institucion,
    codigo_insumo text NOT NULL CHECK (codigo_insumo ~ '^[A-Z0-9_-]{2,32}$'),
    revision bigint NOT NULL CHECK (revision > 0),
    nombre_insumo text NOT NULL CHECK (length(nombre_insumo) <= 200
        AND length(regexp_replace(nombre_insumo, '^[[:space:]]+|[[:space:]]+$', '', 'g')) >= 3
        AND nombre_insumo !~ '^[[:space:]]*[=+@-]'),
    descripcion_tecnica text CHECK (length(descripcion_tecnica) <= 500
        AND descripcion_tecnica !~ '^[[:space:]]*[=+@-]'),
    codigo_unspsc text NOT NULL,
    codigo_auxiliar text NOT NULL,
    codigo_unidad text NOT NULL,
    precio_referencia numeric NOT NULL CHECK (precio_referencia BETWEEN 0 AND 9999999999999999.99
        AND scale(precio_referencia) <= 2),
    estado text NOT NULL CHECK (estado IN ('ACTIVO','INACTIVO')),
    vigente_desde date NOT NULL CHECK (isfinite(vigente_desde)),
    PRIMARY KEY (tenant_id, codigo_insumo, revision),
    FOREIGN KEY (tenant_id, codigo_unspsc) REFERENCES pacc.unspsc,
    FOREIGN KEY (tenant_id, codigo_auxiliar) REFERENCES pacc.auxiliares_presupuestarios,
    FOREIGN KEY (tenant_id, codigo_unidad) REFERENCES pacc.unidades_medida
);

CREATE INDEX insumo_por_fecha ON pacc.insumo
    (tenant_id, codigo_insumo, vigente_desde DESC, revision DESC);

DO $$
DECLARE tabla text;
BEGIN
    FOREACH tabla IN ARRAY ARRAY['unspsc','auxiliares_presupuestarios','unidades_medida','insumo'] LOOP
        EXECUTE format('ALTER TABLE pacc.%I ENABLE ROW LEVEL SECURITY', tabla);
        EXECUTE format('CREATE POLICY ambito ON pacc.%I TO pacc_app
            USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion))', tabla);
        EXECUTE format('GRANT SELECT ON pacc.%I TO pacc_app', tabla);
    END LOOP;
END $$;

CREATE FUNCTION pacc.catalogo_en(fecha date) RETURNS SETOF pacc.insumo
LANGUAGE sql STABLE STRICT SECURITY INVOKER AS $$
    SELECT i.* FROM (
        SELECT DISTINCT ON (tenant_id, codigo_insumo) *
        FROM pacc.insumo WHERE vigente_desde <= fecha
        ORDER BY tenant_id, codigo_insumo, vigente_desde DESC, revision DESC
    ) i
    JOIN pacc.unspsc u USING (tenant_id, codigo_unspsc)
    JOIN pacc.auxiliares_presupuestarios a USING (tenant_id, codigo_auxiliar)
    JOIN pacc.unidades_medida m USING (tenant_id, codigo_unidad)
    WHERE i.estado = 'ACTIVO' AND u.activo AND a.activo AND m.activo
$$;
REVOKE ALL ON FUNCTION pacc.catalogo_en(date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.catalogo_en(date) TO pacc_app;

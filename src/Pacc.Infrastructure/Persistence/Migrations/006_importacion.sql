-- DB-02-03. El registro confirmado y las revisiones se escriben en la misma transacción.
CREATE TABLE pacc.importacion_catalogo (
    tenant_id bigint NOT NULL REFERENCES pacc.institucion,
    importacion_id uuid NOT NULL,
    referencia_operacion text NOT NULL CHECK (length(btrim(referencia_operacion)) BETWEEN 1 AND 128),
    sha256_archivo text NOT NULL CHECK (sha256_archivo ~ '^[A-F0-9]{64}$'),
    sujeto text NOT NULL CHECK (btrim(sujeto) <> ''),
    instante timestamptz NOT NULL DEFAULT clock_timestamp(),
    estado text NOT NULL CHECK (estado = 'CONFIRMADO'),
    filas jsonb NOT NULL CHECK (jsonb_typeof(filas)='array' AND jsonb_array_length(filas) BETWEEN 1 AND 5000),
    PRIMARY KEY (tenant_id, importacion_id),
    UNIQUE (tenant_id, referencia_operacion)
);
ALTER TABLE pacc.importacion_catalogo ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.importacion_catalogo TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT, INSERT ON pacc.importacion_catalogo TO pacc_app;
GRANT INSERT ON pacc.insumo TO pacc_app;

-- Revalidar bajo bloqueo sin conceder UPDATE de los maestros a la aplicación.
CREATE FUNCTION pacc.verificar_referencias_insumo() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE campo text;
BEGIN
    PERFORM FROM pacc.unspsc
      WHERE tenant_id=NEW.tenant_id AND codigo_unspsc=NEW.codigo_unspsc AND activo FOR SHARE;
    IF NOT FOUND THEN campo := 'codigo_unspsc'; END IF;
    PERFORM FROM pacc.auxiliares_presupuestarios
      WHERE tenant_id=NEW.tenant_id AND codigo_auxiliar=NEW.codigo_auxiliar AND activo FOR SHARE;
    IF NOT FOUND THEN campo := 'codigo_auxiliar'; END IF;
    PERFORM FROM pacc.unidades_medida
      WHERE tenant_id=NEW.tenant_id AND codigo_unidad=NEW.codigo_unidad AND activo FOR SHARE;
    IF NOT FOUND THEN campo := 'codigo_unidad'; END IF;
    IF campo IS NOT NULL THEN
        RAISE EXCEPTION 'Referencia de catálogo no disponible'
            USING ERRCODE='P6001', COLUMN=campo, HINT=NEW.codigo_insumo;
    END IF;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION pacc.verificar_referencias_insumo() FROM PUBLIC;
CREATE TRIGGER referencias_insumo AFTER INSERT ON pacc.insumo
    FOR EACH ROW EXECUTE FUNCTION pacc.verificar_referencias_insumo();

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

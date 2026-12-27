-- Solo para el ensayo local. Los códigos no expresan umbrales ni dictámenes.
INSERT INTO pacc.modalidad_compra(tenant_id,codigo,nombre,desde)
SELECT i.tenant_id,m.codigo,m.nombre,DATE '2000-01-01'
FROM pacc.institucion i CROSS JOIN (VALUES
    ('CD','Contratación Directa'),
    ('CM','Compra Menor'),
    ('CP','Comparación de Precios'),
    ('EX','Procesos por Excepción'),
    ('LPI','Licitación Pública Internacional'),
    ('LPN','Licitación Pública Nacional'),
    ('SO','Sorteo de Obras')
) m(codigo,nombre)
WHERE i.tenant_id IN (101,202) ON CONFLICT DO NOTHING;

-- Mantener las claves de expedientes históricos. No alterar nombres personalizados.
UPDATE pacc.modalidad_compra SET hasta=(statement_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date - 1
WHERE tenant_id IN (101,202) AND codigo IN ('DEMO-A','DEMO-B')
  AND nombre='Modalidad de ensayo '||right(codigo,1)
  AND desde=DATE '2000-01-01' AND hasta IS NULL;

-- Insumos artificiales de demostración. Sin umbrales ni interpretación normativa.
INSERT INTO pacc.modalidad_compra(tenant_id,codigo,nombre,desde)
SELECT i.tenant_id,'DEMO-'||m.letra,'Modalidad de ensayo '||m.letra,'2000-01-01'::date
FROM pacc.institucion i CROSS JOIN (VALUES ('A'),('B')) m(letra)
WHERE i.tenant_id IN (101,202) ON CONFLICT DO NOTHING;

-- Cargar una sola vez, tras aislamiento.sql y clasificadores.sql.
INSERT INTO pacc.techo (tenant_id, ejercicio_id, moneda, nivel, departamento_id, monto, sujeto) VALUES
    (101, 1001, 'DOP', 'INSTITUCIONAL', NULL, 500.00, 'presupuesto-a'),
    (101, 1001, 'DOP', 'DEPARTAMENTAL', 11, 200.00, 'presupuesto-a'),
    (101, 1001, 'DOP', 'DEPARTAMENTAL', 12, 0.00, 'presupuesto-a'),
    (202, 2001, 'DOP', 'INSTITUCIONAL', NULL, 900.00, 'presupuesto-b'),
    (202, 2001, 'DOP', 'DEPARTAMENTAL', 22, 300.00, 'presupuesto-b');

INSERT INTO pacc.techo (tenant_id, ejercicio_id, moneda, nivel, proyecto_id, monto, sujeto)
SELECT tenant_id, ejercicio_id, 'DOP', 'PROYECTO', proyecto_id, 60.00, 'presupuesto-a'
FROM pacc.proyecto WHERE tenant_id=101 AND ejercicio_id=1001 AND codigo='PR-01' AND activo;

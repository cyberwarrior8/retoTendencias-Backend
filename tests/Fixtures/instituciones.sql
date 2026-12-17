-- Solo ensayo, en una base desechable. Identificadores de ejemplo reservados.
INSERT INTO pacc.institucion (tenant_id, codigo, nombre, dominio) VALUES
    (101, 'A', 'Institución A', 'a.example.invalid'),
    (202, 'B', 'Institución B', 'b.example.invalid');
INSERT INTO pacc.ejercicio (tenant_id, ejercicio_id, anio, moneda) VALUES
    (101, 1001, 2026, 'DOP'), (202, 2001, 2026, 'DOP');
INSERT INTO pacc.configuracion (tenant_id, revision, ejercicio_id) VALUES
    (101, 1, 1001), (202, 1, 2001);

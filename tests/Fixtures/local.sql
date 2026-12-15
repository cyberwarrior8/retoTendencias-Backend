-- Datos de arranque aislados del modelo funcional de DB-01-01.
BEGIN;
CREATE SCHEMA demo;
CREATE TABLE demo.instituciones (
    codigo text PRIMARY KEY,
    nombre text NOT NULL,
    usuario text UNIQUE NOT NULL,
    destinatario text UNIQUE NOT NULL,
    expediente text UNIQUE NOT NULL
);
INSERT INTO demo.instituciones VALUES
    ('A', 'Institución A', 'planificador-a', 'planificador-a@example.invalid', 'EXP-DEMO-A'),
    ('B', 'Institución B', 'planificador-b', 'planificador-b@example.invalid', 'EXP-DEMO-B');
GRANT USAGE ON SCHEMA demo TO pacc_app;
GRANT SELECT ON demo.instituciones TO pacc_app;
COMMIT;

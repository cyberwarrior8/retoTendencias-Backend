-- Solo para una base desechable recién migrada.
\ir instituciones.sql
\ir organizacion.sql
INSERT INTO pacc.institucion (tenant_id, codigo, nombre, dominio, activa)
VALUES (303, 'C', 'Institución inactiva', 'c.example.invalid', false);
-- Las muestras anteriores asignan claves explícitas. Reservarlas antes de probar altas.
ALTER TABLE pacc.institucion ALTER COLUMN tenant_id RESTART WITH 304;
ALTER TABLE pacc.ejercicio ALTER COLUMN ejercicio_id RESTART WITH 2002;
ALTER TABLE pacc.organizacion ALTER COLUMN nodo_id RESTART WITH 24;

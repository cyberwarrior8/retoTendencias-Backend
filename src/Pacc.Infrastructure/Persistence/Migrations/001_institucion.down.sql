-- Solo para una instalación vacía. No eliminar datos históricos ni objetos dependientes.
-- Mantener el bloqueo hasta los DROP en la misma transacción (psql -1).
LOCK TABLE pacc.institucion IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.institucion) THEN
        RAISE EXCEPTION 'Existen instituciones. Recupere el respaldo en otra base.';
    END IF;
END $$;
DROP VIEW pacc.contexto;
DROP TABLE pacc.configuracion, pacc.ejercicio, pacc.institucion;
DROP FUNCTION pacc.proteger_revision();
DROP SCHEMA pacc;

-- Solo para una instalación vacía. No eliminar datos históricos ni objetos dependientes.
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.institucion) THEN
        RAISE EXCEPTION 'Existen instituciones. Recupere el respaldo en otra base.';
    END IF;
END $$;
DROP VIEW pacc.contexto;
DROP TABLE pacc.configuracion, pacc.ejercicio, pacc.institucion;
DROP SCHEMA pacc;

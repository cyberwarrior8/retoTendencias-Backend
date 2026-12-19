LOCK TABLE pacc.registro_ejecucion IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.registro_ejecucion) THEN
        RAISE EXCEPTION 'Hay documentos de ejecución. Restaurar una copia independiente.';
    END IF;
END $$;
DROP FUNCTION pacc.registrar_ejecucion(bigint,text,bigint,bigint,text,text,bigint,text,numeric,numeric,date,uuid);
DROP VIEW pacc.cabecera_ejecucion;
DROP TABLE pacc.registro_ejecucion;
DROP TABLE pacc.vinculo_ejecucion;

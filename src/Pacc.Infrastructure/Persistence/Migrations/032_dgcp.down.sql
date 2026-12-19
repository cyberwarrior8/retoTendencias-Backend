LOCK TABLE pacc.generacion_dgcp IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.generacion_dgcp) THEN
        RAISE EXCEPTION 'Conserve los archivos y diagnósticos. Restaure una copia en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.guardar_dgcp(bigint,bigint,bigint,text,uuid,text,integer,bytea,text,text);
DROP TABLE pacc.generacion_dgcp;

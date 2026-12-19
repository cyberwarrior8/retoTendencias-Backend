LOCK TABLE pacc.importacion_lineas IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.importacion_lineas) THEN
        RAISE EXCEPTION 'Hay cargas confirmadas. Restaure el respaldo en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.confirmar_importacion(bigint,text,bigint,text,bigint,uuid,text,text,text,integer[],jsonb);
DROP FUNCTION pacc.prevalidar_importacion(bigint,bigint,text,bigint);
DROP TABLE pacc.importacion_lineas;

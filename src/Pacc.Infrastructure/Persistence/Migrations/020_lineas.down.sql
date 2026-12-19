LOCK TABLE pacc.operacion_lineas IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.operacion_lineas) THEN
        RAISE EXCEPTION 'Hay operaciones confirmadas. Restaure el respaldo en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.guardar_lineas(bigint,text,bigint,text,bigint,uuid,text,jsonb);
DROP FUNCTION pacc.validar_referencias_captura(bigint,bigint,bigint,bigint,bigint,bigint,bigint);
DROP TABLE pacc.operacion_lineas;

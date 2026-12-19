LOCK TABLE pacc.solicitud_compra IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.solicitud_compra) THEN
        RAISE EXCEPTION 'Hay solicitudes de compra. Restaurar una copia independiente.';
    END IF;
END $$;
DROP FUNCTION pacc.generar_solicitud(bigint,text,bigint,bigint,uuid);
DROP TABLE pacc.solicitud_compra;

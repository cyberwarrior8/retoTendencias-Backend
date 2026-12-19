LOCK TABLE pacc.detalle_orden IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.detalle_orden) THEN
        RAISE EXCEPTION 'Conservar las referencias de órdenes en uso.';
    END IF;
END $$;
DROP FUNCTION pacc.documentar_ejecucion(bigint,text,bigint,bigint,text,text,bigint,text,numeric,numeric,date,uuid,text,bigint);
DROP TABLE pacc.detalle_orden;
GRANT EXECUTE ON FUNCTION pacc.registrar_ejecucion(bigint,text,bigint,bigint,text,text,bigint,text,numeric,numeric,date,uuid) TO pacc_app;

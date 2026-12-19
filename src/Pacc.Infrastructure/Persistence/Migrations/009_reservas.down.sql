-- DB-03-03 · Ejecutar como pacc_migration en una transacción.
LOCK TABLE pacc.operacion_presupuestaria, pacc.movimiento_presupuestario IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.operacion_presupuestaria)
        OR EXISTS (SELECT FROM pacc.movimiento_presupuestario) THEN
        RAISE EXCEPTION 'Conserve las reservas y restaure el respaldo en una base separada';
    END IF;
END $$;
DROP FUNCTION pacc.reservar_presupuesto(bigint,bigint,text,bigint,bigint,bigint,text,bigint,numeric,text,text);
DROP TABLE pacc.movimiento_presupuestario, pacc.operacion_presupuestaria;
DROP FUNCTION pacc.conservar_movimiento();

-- Con decisiones confirmadas, restaurar en otra base para conservar la cadena contable.
LOCK TABLE pacc.transicion_requerimiento IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.transicion_requerimiento WHERE accion='AprobarPresupuesto') THEN
        RAISE EXCEPTION 'Hay aprobaciones presupuestarias. Restaure el respaldo en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.aprobar_presupuesto(bigint,text,bigint,text,bigint,uuid,text);
GRANT EXECUTE ON FUNCTION pacc.reservar_presupuesto(bigint,bigint,text,bigint,bigint,bigint,text,bigint,numeric,text,text)
    TO pacc_app;

LOCK TABLE pacc.registro_ejecucion IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.registro_ejecucion WHERE tipo IN ('recepcion','factura','pago')) THEN
        RAISE EXCEPTION 'Conservar la ejecución registrada. Restaurar una copia independiente.';
    END IF;
END $$;
DELETE FROM pacc.vinculo_ejecucion WHERE tipo IN ('recepcion','factura','pago');

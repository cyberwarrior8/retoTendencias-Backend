-- BE-07-03. Cada registro se descuenta solo de su origen inmediato. La función
-- de 035 impide mezclar contratos y recepciones directas bajo una misma orden.
INSERT INTO pacc.vinculo_ejecucion(tipo,origen,con_cantidad) VALUES
    ('recepcion','orden',true),
    ('recepcion','contrato',true),
    ('factura','recepcion',false),
    ('pago','factura',false);

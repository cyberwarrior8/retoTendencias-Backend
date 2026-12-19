LOCK TABLE pacc.importacion_catalogo IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.importacion_catalogo) THEN
        RAISE EXCEPTION 'Conservar los lotes antes de retirar 006';
    END IF;
END $$;
REVOKE INSERT ON pacc.insumo FROM pacc_app;
DROP TRIGGER referencias_insumo ON pacc.insumo;
DROP FUNCTION pacc.verificar_referencias_insumo();
DROP TABLE pacc.importacion_catalogo;

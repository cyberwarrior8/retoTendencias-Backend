LOCK TABLE pacc.insumo, pacc.unspsc, pacc.auxiliares_presupuestarios, pacc.unidades_medida
    IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.insumo) OR EXISTS (SELECT FROM pacc.unspsc)
       OR EXISTS (SELECT FROM pacc.auxiliares_presupuestarios)
       OR EXISTS (SELECT FROM pacc.unidades_medida) THEN
        RAISE EXCEPTION 'Conserve el catálogo antes de retirar la migración';
    END IF;
END $$;
DROP FUNCTION pacc.catalogo_en(date);
DROP TABLE pacc.insumo, pacc.unspsc, pacc.auxiliares_presupuestarios, pacc.unidades_medida;

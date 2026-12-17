DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.organizacion) THEN
        RAISE EXCEPTION 'Existe un organigrama. Recupere el respaldo en otra base.';
    END IF;
END $$;
DROP TABLE pacc.organizacion;
DROP FUNCTION pacc.validar_organizacion();

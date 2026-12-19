LOCK TABLE pacc.consolidacion IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.consolidacion) THEN
        RAISE EXCEPTION 'Conserve los intentos y versiones. Restaure una copia en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.consolidar(bigint,text,uuid),pacc.verificar_entradas(bigint,bigint,bigint,bigint),
    pacc.iniciar_consolidacion(bigint,text,bigint,bigint,bigint,uuid,text);
DROP VIEW pacc.entradas_consolidacion;
DROP TABLE pacc.consolidacion;

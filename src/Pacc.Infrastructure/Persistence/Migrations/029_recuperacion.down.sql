LOCK TABLE pacc.recuperacion_plan IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.recuperacion_plan) THEN
        RAISE EXCEPTION 'Conserve las recuperaciones y sus referencias. Restaure una copia en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.recuperar_plan(bigint,text,bigint,bigint,bigint,bigint,bigint,uuid,text);
DROP VIEW pacc.estado_version;
DROP TABLE pacc.recuperacion_plan;

LOCK TABLE pacc.periodo IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.periodo) THEN
        RAISE EXCEPTION 'Hay periodos registrados. Restaure en una base separada.';
    END IF;
END $$;
DROP FUNCTION pacc.gestionar_periodo(bigint,text,text,bigint,bigint,bigint,date,date),
    pacc.exigir_periodo_abierto(bigint,bigint,bigint),pacc.acciones_periodo(text),pacc.en_plazo(date,date,timestamptz);
DROP TABLE pacc.periodo;

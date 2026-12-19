LOCK TABLE pacc.operacion_cabecera IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.operacion_cabecera) THEN
        RAISE EXCEPTION 'Hay operaciones confirmadas. Restaure el respaldo en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.guardar_cabecera(bigint,text,bigint,text,bigint,uuid,bigint,integer,bigint,bigint,bigint,bigint,bigint);
DROP FUNCTION pacc.campos_cabecera(pacc.revision_requerimiento);
DROP TABLE pacc.operacion_cabecera;

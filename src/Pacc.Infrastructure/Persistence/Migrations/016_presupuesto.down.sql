-- DB-03-04. Conservar la cobertura de auditoría en un entorno ya utilizado.
LOCK TABLE pacc.partida,pacc.programa,pacc.subprograma,pacc.actividad,pacc.proyecto,
    pacc.fondo,pacc.fuente,pacc.financiador,pacc.clasificacion_presupuestaria,pacc.techo
    IN ACCESS EXCLUSIVE MODE;
DO $$
DECLARE tabla text;
BEGIN
    IF EXISTS (SELECT FROM pacc.evento_auditoria WHERE entidad IN ('partida','programa','subprograma',
        'actividad','proyecto','fondo','fuente','financiador','clasificacion_presupuestaria','techo')) THEN
        RAISE EXCEPTION 'Hay operaciones presupuestarias auditadas. Conserve la migración 016.';
    END IF;
    FOREACH tabla IN ARRAY ARRAY['partida','programa','subprograma','actividad','proyecto','fondo',
                                 'fuente','financiador','clasificacion_presupuestaria','techo'] LOOP
        EXECUTE format('DROP TRIGGER registrar_presupuesto ON pacc.%I',tabla);
    END LOOP;
END $$;
DROP FUNCTION pacc.auditar_presupuesto();
DROP FUNCTION pacc.guardar_clasificador(bigint,bigint,text,bigint,text,text,bigint);
DROP VIEW pacc.clasificadores;

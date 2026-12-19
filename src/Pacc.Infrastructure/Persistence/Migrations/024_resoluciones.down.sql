LOCK TABLE pacc.transicion_requerimiento IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.transicion_requerimiento WHERE accion IN ('Observar','Corregir','Rechazar')) THEN
        RAISE EXCEPTION 'Hay decisiones registradas. Restaure el respaldo en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.resolver_revision(bigint,text,bigint,text,bigint,uuid,text,text,text);
DROP FUNCTION pacc.guardar_cabecera(bigint,text,bigint,text,bigint,uuid,bigint,integer,bigint,bigint,bigint,bigint,bigint);
ALTER FUNCTION pacc.guardar_cabecera_019(bigint,text,bigint,text,bigint,uuid,bigint,integer,bigint,bigint,bigint,bigint,bigint) RENAME TO guardar_cabecera;
GRANT EXECUTE ON FUNCTION pacc.guardar_cabecera(bigint,text,bigint,text,bigint,uuid,bigint,integer,bigint,bigint,bigint,bigint,bigint) TO pacc_app;
DROP FUNCTION pacc.guardar_lineas(bigint,text,bigint,text,bigint,uuid,text,jsonb);
ALTER FUNCTION pacc.guardar_lineas_020(bigint,text,bigint,text,bigint,uuid,text,jsonb) RENAME TO guardar_lineas;
GRANT EXECUTE ON FUNCTION pacc.guardar_lineas(bigint,text,bigint,text,bigint,uuid,text,jsonb) TO pacc_app;
DROP FUNCTION pacc.puede_consultar_revision(bigint,bigint,bigint,text,text,text);

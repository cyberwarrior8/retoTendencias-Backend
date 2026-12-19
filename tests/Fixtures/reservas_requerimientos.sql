-- Solo para bases de ensayo. Cargar tras los clasificadores, antes de probar reservas.
DO $$
DECLARE
    caso record;
    periodo bigint;
    anio_fiscal int;
BEGIN
    IF to_regclass('pacc.revision_requerimiento') IS NULL THEN RETURN; END IF;
    FOR caso IN SELECT * FROM (VALUES
        (101,1001,11,'REQ-1'),(101,1001,11,'REQ-2'),(101,1002,11,'REQ-3'),(202,2001,22,'REQ-1')
    ) AS ejemplos(t,e,d,r) LOOP
        SELECT anio INTO anio_fiscal FROM pacc.ejercicio WHERE tenant_id=caso.t AND ejercicio_id=caso.e;
        IF NOT FOUND THEN CONTINUE; END IF;
        INSERT INTO pacc.periodo(tenant_id,ejercicio_id,desde,hasta,estado)
            VALUES (caso.t,caso.e,make_date(anio_fiscal,1,1),make_date(anio_fiscal,12,31),'abierto')
            ON CONFLICT DO NOTHING;
        SELECT periodo_id INTO STRICT periodo FROM pacc.periodo WHERE tenant_id=caso.t AND ejercicio_id=caso.e
            AND desde=make_date(anio_fiscal,1,1) AND hasta=make_date(anio_fiscal,12,31);
        INSERT INTO pacc.requerimiento(tenant_id,ejercicio_id,requerimiento_id,periodo_id,departamento_id,creador)
            VALUES(caso.t,caso.e,caso.r,periodo,caso.d,'ensayo');
        FOR numero IN 1..2 LOOP
            INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,sujeto)
                VALUES (caso.t,caso.e,caso.r,numero,'ensayo');
        END LOOP;
    END LOOP;
END $$;

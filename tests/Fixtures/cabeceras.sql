-- Opcional, solo para una base sintética preparada con infra/migrate.py.
-- La muestra no reabre periodos que el operador haya cerrado.
DO $$
DECLARE
    fiscal integer := extract(year FROM clock_timestamp() AT TIME ZONE 'America/Santo_Domingo');
    t bigint;
    e bigint;
BEGIN
    FOREACH t IN ARRAY ARRAY[101,202] LOOP
        INSERT INTO pacc.ejercicio(tenant_id,anio,moneda) VALUES (t,fiscal,'DOP')
            ON CONFLICT (tenant_id,anio) DO NOTHING;
        SELECT ejercicio_id INTO STRICT e FROM pacc.ejercicio WHERE tenant_id=t AND anio=fiscal;
        INSERT INTO pacc.periodo(tenant_id,ejercicio_id,desde,hasta,estado)
            VALUES (t,e,make_date(fiscal,1,1),make_date(fiscal,12,31),'abierto') ON CONFLICT DO NOTHING;
        INSERT INTO pacc.proyecto(tenant_id,ejercicio_id,codigo,nombre)
            VALUES (t,e,'DEMO-P','Equipamiento de oficinas') ON CONFLICT DO NOTHING;
        INSERT INTO pacc.fuente(tenant_id,ejercicio_id,codigo,nombre)
            VALUES (t,e,'DEMO-F','Recursos propios') ON CONFLICT DO NOTHING;
    END LOOP;
    INSERT INTO pacc.organizacion(tenant_id,tipo,codigo,nombre,padre_id)
        VALUES (202,'area','AR-B','Área responsable B',23) ON CONFLICT DO NOTHING;
END $$;

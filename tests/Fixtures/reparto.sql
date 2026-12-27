-- Base desechable después de cabeceras.sql. Sin techo por fuente hasta que lo solicite la prueba.
DO $$
DECLARE r record;
BEGIN
    FOR r IN SELECT tenant_id,ejercicio_id,proyecto_id,CASE tenant_id WHEN 101 THEN 11 ELSE 22 END AS departamento
        FROM pacc.proyecto WHERE tenant_id IN (101,202) AND codigo='DEMO-P'
    LOOP
        PERFORM set_config('pacc.tenant_id',r.tenant_id::text,true),set_config('pacc.sujeto','presupuesto',true),
            set_config('pacc.correlacion','reparto-demo',true),set_config('pacc.ip','127.0.0.1',true);
        INSERT INTO pacc.techo(tenant_id,ejercicio_id,moneda,nivel,departamento_id,proyecto_id,monto,sujeto)
        VALUES (r.tenant_id,r.ejercicio_id,'DOP','INSTITUCIONAL',NULL,NULL,500,'presupuesto'),
               (r.tenant_id,r.ejercicio_id,'DOP','DEPARTAMENTAL',r.departamento,NULL,200,'presupuesto'),
               (r.tenant_id,r.ejercicio_id,'DOP','PROYECTO',NULL,r.proyecto_id,100,'presupuesto'),
               (r.tenant_id,r.ejercicio_id,'DOP','PARTICIPACION',r.departamento,r.proyecto_id,100,'presupuesto');
    END LOOP;
END $$;

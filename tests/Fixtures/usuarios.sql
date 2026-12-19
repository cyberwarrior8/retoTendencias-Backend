-- Solo las cuentas de ensayo de desarrollo. El directorio de arranque vincula el emisor local.
SELECT set_config('pacc.tenant_id','0',true) AS ambito_demo, set_config('pacc.ip','127.0.0.1',true) AS ip_demo,
    set_config('pacc.correlacion','demo-usuarios',true) AS referencia_demo \gset
INSERT INTO pacc.usuario (tenant_id,nombre,correo,departamento_id,emisor,cuenta,sujeto,estado,resultado,actor)
SELECT tenant_id,nombre,cuenta || '@example.invalid',departamento_id,'demo',cuenta,sujeto,'activo','ALTA_DEMO','demo'
FROM (VALUES
    (101,'Planificador A',11,'planificador-a','00000000-0000-4000-8000-000000000101'),
    (202,'Planificador B',22,'planificador-b','00000000-0000-4000-8000-000000000202')
) AS demo(tenant_id,nombre,departamento_id,cuenta,sujeto)
WHERE EXISTS (SELECT FROM pacc.organizacion o WHERE o.tenant_id=demo.tenant_id
    AND o.nodo_id=demo.departamento_id AND o.tipo='departamento' AND o.activa);
SELECT set_config('pacc.tenant_id','',true) AS ambito_demo, set_config('pacc.ip','',true) AS ip_demo,
    set_config('pacc.correlacion','',true) AS referencia_demo \gset

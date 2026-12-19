-- Carga única tras demo-usuarios. No volver a conceder un rol revocado.
SELECT set_config('pacc.tenant_id','0',true) AS ambito_demo, set_config('pacc.ip','127.0.0.1',true) AS ip_demo,
    set_config('pacc.correlacion','demo-permisos',true) AS referencia_demo \gset
UPDATE pacc.usuario SET rol='planificador',
    permisos=ARRAY['requerimientos.consultar','requerimientos.editar','requerimientos.enviar',
                   'catalogo.consultar','techos.consultar','periodos.consultar'],
    resultado='PERFIL_DEMO',actor='demo',revision=revision+1
WHERE emisor='demo' AND rol='sin_rol' AND estado<>'desactivado'
  AND (tenant_id,cuenta) IN ((101,'planificador-a'),(202,'planificador-b'));
SELECT set_config('pacc.tenant_id','',true) AS ambito_demo, set_config('pacc.ip','',true) AS ip_demo,
    set_config('pacc.correlacion','',true) AS referencia_demo \gset

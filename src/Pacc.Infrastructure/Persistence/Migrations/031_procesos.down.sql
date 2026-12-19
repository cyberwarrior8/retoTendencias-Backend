-- En caso de uso conservar la base y las referencias. Nunca eliminar expedientes de una entrega.
LOCK TABLE pacc.proceso_compra,pacc.expediente,pacc.origen_compra,pacc.modalidad_compra IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.proceso_compra) OR EXISTS (SELECT FROM pacc.usuario WHERE rol='compras')
        OR EXISTS (SELECT FROM pacc.modalidad_compra
            WHERE tenant_id NOT IN (101,202) OR codigo NOT IN ('DEMO-A','DEMO-B')
                OR desde<>'2000-01-01' OR hasta IS NOT NULL OR nombre<>('Modalidad de ensayo '||right(codigo,1))) THEN
        RAISE EXCEPTION 'Conservar procesos y modalidades. Restaurar en una base independiente.';
    END IF;
END $$;
DROP FUNCTION pacc.iniciar_compra(bigint,text,bigint,bigint,bigint,text,uuid);
DROP FUNCTION pacc.exigir_compras(bigint,text,boolean);
DROP VIEW pacc.lineas_compra;
DROP TABLE pacc.origen_compra;
DROP INDEX pacc.origen_grupo_exacto;
DROP TABLE pacc.expediente;
DROP TABLE pacc.proceso_compra;
DROP TABLE pacc.modalidad_compra;
DELETE FROM pacc.rol_delegable WHERE rol='compras';

CREATE OR REPLACE FUNCTION pacc.campos_auditor(datos jsonb)
RETURNS jsonb LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog,pg_temp AS $$
    SELECT coalesce(jsonb_object_agg(k,v),'{}'::jsonb)
    FROM jsonb_each(datos) AS campos(k,v)
    WHERE CASE
        WHEN k IN ('revision','anio','ejercicioId','periodoId','departamentoId','proyectoId','fuenteId',
                   'areaId','numeroLineas','filas','montoAnual','monto','disponible','reservado','total')
            THEN jsonb_typeof(v) IN ('number','null')
        WHEN k IN ('activa','activo','tieneLogo') THEN jsonb_typeof(v) IN ('boolean','null')
        WHEN k='moneda' THEN v='null' OR jsonb_typeof(v)='string' AND (v #>> '{}') ~ '^[A-Z]{3}$'
        WHEN k='estado' THEN v='null' OR jsonb_typeof(v)='string' AND (v #>> '{}') IN
            ('activo','invitado','bloqueado','desactivado','ACTIVO','INACTIVO','abierto','cerrado',
             'suspendido','creado','borrador','en_revision','observado','corregido','aprobado_area',
             'aprobado_presupuesto','rechazado','consolidado','aprobado_autoridad','publicado')
        WHEN k='rol' THEN v='null' OR jsonb_typeof(v)='string' AND (v #>> '{}') IN
            ('sin_rol','planificador','director','presupuesto','autoridad','consultor','auditor','administrador')
        ELSE false END
$$;

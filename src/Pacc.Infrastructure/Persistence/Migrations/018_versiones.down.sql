LOCK TABLE pacc.version_plan,pacc.linea_requerimiento IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.version_plan) OR EXISTS (SELECT FROM pacc.linea_requerimiento WHERE rubro IS NOT NULL) THEN
        RAISE EXCEPTION 'Existen versiones o rubros. Conservar el historial y restaurar aparte.';
    END IF;
END $$;
DROP VIEW pacc.comparacion_plan,pacc.procedencia_plan;
DROP TABLE pacc.origen_plan,pacc.grupo_plan,pacc.version_plan;
DROP FUNCTION pacc.crear_version(bigint,bigint,bigint,uuid,text,bigint,text),pacc.conciliar_plan(),pacc.verificar_plan();
DROP VIEW pacc.detalle_requerimiento;
ALTER TABLE pacc.linea_requerimiento DROP COLUMN rubro;
CREATE VIEW pacc.detalle_requerimiento WITH (security_invoker=true) AS
    SELECT l.*,i.nombre_insumo,i.codigo_unspsc,i.codigo_auxiliar,i.codigo_unidad
    FROM pacc.linea_requerimiento l JOIN pacc.insumo i
    ON (i.tenant_id,i.codigo_insumo,i.revision)=(l.tenant_id,l.codigo_insumo,l.revision_insumo);
GRANT SELECT ON pacc.detalle_requerimiento TO pacc_app;

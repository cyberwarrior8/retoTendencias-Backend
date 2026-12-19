LOCK TABLE pacc.requerimiento IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.requerimiento) THEN
        RAISE EXCEPTION 'Hay requerimientos. Conserve las revisiones y restaure en otra base.';
    END IF;
END $$;
ALTER TABLE pacc.operacion_presupuestaria DROP CONSTRAINT operacion_revision_requerimiento;
DROP VIEW pacc.detalle_requerimiento;
DROP TABLE pacc.linea_requerimiento,pacc.revision_requerimiento,pacc.requerimiento;
DROP DOMAIN pacc.cantidad_trimestral,pacc.precio_unitario;
DROP FUNCTION pacc.validar_revision_requerimiento(),pacc.validar_total_requerimiento(),pacc.conservar_requerimiento(),
    pacc.verificar_lineas();

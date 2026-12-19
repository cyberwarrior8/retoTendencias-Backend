-- Solo para una instalación vacía. Retirar antes las vistas de auditoría.
LOCK TABLE pacc.evento_auditoria IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.evento_auditoria) THEN
        RAISE EXCEPTION 'Se conservan eventos de auditoría';
    END IF;
END $$;
DROP TRIGGER registrar_institucion ON pacc.historial_institucion;
DROP FUNCTION pacc.auditar_institucion(), pacc.campos_institucion(jsonb),
    pacc.auditar(bigint,text,text,text,text,bigint,jsonb,jsonb);
DROP TABLE pacc.evento_auditoria;
GRANT INSERT (tenant_id,revision,ejercicio_id,parametros,logo_ref), UPDATE (vigente)
    ON pacc.configuracion TO pacc_app;

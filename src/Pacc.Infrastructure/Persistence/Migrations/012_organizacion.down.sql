-- Ejecutar en una transacción. No descartar el historial de responsables.
LOCK TABLE pacc.revision_organizacion IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.revision_organizacion) THEN
        RAISE EXCEPTION 'Ya hay revisiones de organización. Restaure el respaldo en una base separada.';
    END IF;
END $$;
DROP TRIGGER proteger_responsable ON pacc.usuario;
DROP FUNCTION pacc.proteger_responsable(),
    pacc.gestionar_nodo(bigint,text,bigint,bigint,text,text,text,bigint,bigint,boolean),
    pacc.registrar_nodo(bigint,bigint,bigint,text,text,pacc.organigrama);
DROP VIEW pacc.organigrama;
DROP TABLE pacc.revision_organizacion;
GRANT INSERT (tenant_id,tipo,codigo,nombre,padre_id), UPDATE (activa)
    ON pacc.organizacion TO pacc_app;

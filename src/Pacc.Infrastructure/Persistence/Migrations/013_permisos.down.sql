-- Solo para un esquema aún sin asignaciones.
LOCK TABLE pacc.usuario IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.usuario WHERE rol <> 'sin_rol') OR
        EXISTS (SELECT FROM pacc.evento_auditoria WHERE entidad='permisos') THEN
        RAISE EXCEPTION 'Conserve las asignaciones y su auditoría. Restaure en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.asignar_permisos(bigint,bigint,text,bigint,text,text[]);
ALTER TABLE pacc.usuario DROP COLUMN rol, DROP COLUMN permisos;
DROP TABLE pacc.rol_delegable;

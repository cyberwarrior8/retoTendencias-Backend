-- No perder una selección pendiente ni modificar accesos que ya entraron en vigor.
LOCK TABLE pacc.usuario IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.usuario WHERE rol_inicial IS NOT NULL) THEN
        RAISE EXCEPTION 'Hay invitaciones con acceso inicial pendiente. Active o cancele esas invitaciones antes de revertir.';
    END IF;
END $$;
DROP TRIGGER acceso_inicial ON pacc.usuario;
DROP FUNCTION pacc.aplicar_acceso_inicial();
ALTER TABLE pacc.usuario DROP CONSTRAINT acceso_inicial_pendiente, DROP COLUMN rol_inicial,
    DROP COLUMN ambito_inicial, DROP COLUMN permisos_iniciales;

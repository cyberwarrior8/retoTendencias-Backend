-- Una base poblada requiere restauración separada.
LOCK TABLE pacc.historial_institucion, pacc.logo_institucion IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.historial_institucion) OR EXISTS (SELECT FROM pacc.logo_institucion) THEN
        RAISE EXCEPTION 'Existen registros institucionales. Restaure el respaldo en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.instituciones_visibles(bigint),
    pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea);
DROP TABLE pacc.historial_institucion, pacc.logo_institucion;

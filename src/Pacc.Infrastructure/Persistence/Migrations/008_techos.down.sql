-- Aplicar con psql -1 antes de retirar los clasificadores y la organización.
LOCK TABLE pacc.techo, pacc.revision_techo IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.techo) OR EXISTS (SELECT FROM pacc.revision_techo) THEN
        RAISE EXCEPTION 'Existen techos. Restaure el respaldo en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.techos_aplicables(bigint,bigint,text,bigint,bigint,bigint);
DROP TABLE pacc.revision_techo, pacc.techo;
DROP FUNCTION pacc.conservar_techo();
DROP FUNCTION pacc.registrar_revision_techo();
DROP FUNCTION pacc.validar_techo();

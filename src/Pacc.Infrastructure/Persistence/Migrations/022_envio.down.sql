LOCK TABLE pacc.transicion_requerimiento IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.transicion_requerimiento) THEN
        RAISE EXCEPTION 'Existen decisiones. Restaure el respaldo en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.enviar_revision(bigint,text,bigint,text,bigint,uuid,text),
    pacc.comprobar_saldo(pacc.requerimiento,pacc.revision_requerimiento,numeric),
    pacc.registrar_transicion(pacc.requerimiento,pacc.revision_requerimiento,text,uuid,text,text,text,numeric);
DROP VIEW pacc.requerimiento_actual;
DROP TABLE pacc.transicion_requerimiento;

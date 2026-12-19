LOCK TABLE pacc.decision_plan IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.decision_plan) THEN
        RAISE EXCEPTION 'Conserve las decisiones y publicaciones. Restaure una copia en otra base.';
    END IF;
END $$;
DROP FUNCTION pacc.decidir_plan(bigint,text,bigint,bigint,text,bigint,uuid,text,boolean);
DROP TRIGGER referencia_decision ON pacc.version_plan;
DROP TRIGGER referencia_decision ON pacc.consolidacion;
DROP FUNCTION pacc.comprobar_referencia_plan();
CREATE OR REPLACE VIEW pacc.estado_version WITH (security_invoker=true) AS
    SELECT tenant_id,ejercicio_id,periodo_id,version_id,'consolidado'::text AS estado,
        1::bigint AS revision,false AS publicada_vigente
    FROM pacc.version_plan;
DROP VIEW pacc.version_publicada;
DROP TABLE pacc.decision_plan;

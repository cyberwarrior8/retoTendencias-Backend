-- BE-05-04. El corte de 018 sigue sellado. Cada decisión confirmada es un recibo inmutable.
CREATE TABLE pacc.decision_plan (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    periodo_id bigint NOT NULL,
    version_id bigint NOT NULL,
    revision bigint NOT NULL,
    accion text NOT NULL,
    operacion uuid NOT NULL CHECK (operacion<>'00000000-0000-0000-0000-000000000000'),
    sujeto text NOT NULL CHECK (btrim(sujeto)<>''),
    motivo text CHECK (length(motivo) BETWEEN 1 AND 1000),
    instante timestamptz NOT NULL DEFAULT clock_timestamp(),
    revision_aprobacion bigint GENERATED ALWAYS AS (CASE WHEN revision=3 THEN 2 END) STORED,
    PRIMARY KEY (tenant_id,version_id,revision),
    UNIQUE (tenant_id,operacion),
    UNIQUE (tenant_id,ejercicio_id,periodo_id,version_id,revision),
    CHECK ((revision=2 AND accion='AprobarVersion') OR (revision=3 AND accion='Publicar')),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id,version_id)
        REFERENCES pacc.version_plan(tenant_id,ejercicio_id,periodo_id,version_id),
    FOREIGN KEY (tenant_id,version_id,revision_aprobacion)
        REFERENCES pacc.decision_plan(tenant_id,version_id,revision)
);
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.decision_plan
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento();
ALTER TABLE pacc.decision_plan ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.decision_plan FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.decision_plan TO pacc_app;

-- 027 y 029 toman el mismo bloqueo de referencia antes de insertar. También se impide
-- reutilizar el identificador de una decisión en una consolidación o recuperación posterior.
CREATE FUNCTION pacc.comprobar_referencia_plan() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF EXISTS (SELECT FROM pacc.decision_plan WHERE tenant_id=NEW.tenant_id AND operacion=NEW.operacion) THEN
        RAISE EXCEPTION 'Referencia de decisión' USING ERRCODE='PH001';
    END IF;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION pacc.comprobar_referencia_plan() FROM PUBLIC;
CREATE TRIGGER referencia_decision BEFORE INSERT ON pacc.consolidacion
    FOR EACH ROW EXECUTE FUNCTION pacc.comprobar_referencia_plan();
CREATE TRIGGER referencia_decision BEFORE INSERT ON pacc.version_plan
    FOR EACH ROW EXECUTE FUNCTION pacc.comprobar_referencia_plan();

-- La más reciente publicada puede ser anterior a la última candidata.
CREATE VIEW pacc.version_publicada WITH (security_invoker=true) AS
    SELECT DISTINCT ON (d.tenant_id,d.periodo_id)
        d.tenant_id,d.ejercicio_id,d.periodo_id,d.version_id,d.revision,d.operacion,d.instante,v.corte,v.total,e.moneda
    FROM pacc.decision_plan d
    JOIN pacc.version_plan v USING (tenant_id,ejercicio_id,periodo_id,version_id)
    JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
    WHERE d.revision=3
    ORDER BY d.tenant_id,d.periodo_id,d.version_id DESC;
GRANT SELECT ON pacc.version_publicada TO pacc_app;

CREATE OR REPLACE VIEW pacc.estado_version WITH (security_invoker=true) AS
    SELECT v.tenant_id,v.ejercicio_id,v.periodo_id,v.version_id,
        CASE WHEN pub.revision IS NOT NULL THEN 'publicado'
            WHEN ap.revision IS NOT NULL THEN 'aprobado_autoridad' ELSE 'consolidado' END AS estado,
        coalesce(pub.revision,ap.revision,1::bigint) AS revision,
        vigente.version_id IS NOT NULL AS publicada_vigente
    FROM pacc.version_plan v
    LEFT JOIN pacc.decision_plan ap ON (ap.tenant_id,ap.version_id,ap.revision)=(v.tenant_id,v.version_id,2)
    LEFT JOIN pacc.decision_plan pub ON (pub.tenant_id,pub.version_id,pub.revision)=(v.tenant_id,v.version_id,3)
    LEFT JOIN pacc.version_publicada vigente ON (vigente.tenant_id,vigente.version_id)=(v.tenant_id,v.version_id);

CREATE FUNCTION pacc.decidir_plan(t bigint,actor text,p bigint,id bigint,accion_solicitada text,
    esperada bigint,op uuid,comentario text,canal_interno boolean)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    calendario pacc.periodo;
    version pacc.version_plan;
    vigente pacc.estado_version;
    previa pacc.decision_plan;
    permiso text;
    destino text;
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    CASE accion_solicitada
        WHEN 'AprobarVersion' THEN permiso := 'planes.aprobar'; destino := 'aprobado_autoridad';
        WHEN 'Publicar' THEN permiso := 'planes.publicar'; destino := 'publicado';
        ELSE RAISE EXCEPTION 'Acción no disponible' USING ERRCODE='PT001';
    END CASE;
    PERFORM FROM pacc.institucion WHERE tenant_id=t AND activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('plan:'||t::text||':'||op::text,0));

    -- El periodo serializa las decisiones con 027 y 029. Revalidar el permiso después de la espera.
    SELECT * INTO STRICT calendario FROM pacc.periodo WHERE tenant_id=t AND periodo_id=p FOR UPDATE;
    PERFORM pacc.exigir_sujeto_unico(t,actor);
    IF NOT EXISTS (
        SELECT FROM pacc.usuario u JOIN pacc.rol_delegable r USING (rol)
        WHERE u.tenant_id=t AND u.sujeto=decidir_plan.actor AND u.rol='autoridad' AND r.ambito='institucion'
            AND u.estado='activo' AND u.pendiente IS NULL AND u.permisos <@ r.permisos
            AND u.permisos @> ARRAY['planes.consultar',permiso]
    ) THEN
        RAISE insufficient_privilege;
    END IF;
    SELECT * INTO previa FROM pacc.decision_plan WHERE tenant_id=t AND operacion=op;
    IF FOUND THEN
        IF (previa.sujeto,previa.periodo_id,previa.version_id,previa.accion,previa.revision-1,previa.motivo)
            IS DISTINCT FROM (actor,p,id,accion_solicitada,esperada,comentario) THEN
            RAISE EXCEPTION 'La operación ya existe' USING ERRCODE='PH001';
        END IF;
        RETURN;
    END IF;
    IF EXISTS (SELECT FROM pacc.consolidacion WHERE tenant_id=t AND operacion=op)
       OR EXISTS (SELECT FROM pacc.version_plan WHERE tenant_id=t AND operacion=op) THEN
        RAISE EXCEPTION 'Referencia de otra operación' USING ERRCODE='PH001';
    END IF;

    SELECT * INTO STRICT version FROM pacc.version_plan WHERE tenant_id=t AND periodo_id=p AND version_id=id;
    SELECT * INTO STRICT vigente FROM pacc.estado_version
        WHERE tenant_id=t AND periodo_id=p ORDER BY version_id DESC LIMIT 1;
    IF (vigente.version_id,vigente.revision) IS DISTINCT FROM (id,esperada) THEN
        RAISE EXCEPTION 'Cambió la versión' USING ERRCODE='PH003';
    END IF;
    IF calendario.estado NOT IN ('abierto','cerrado') THEN
        RAISE EXCEPTION 'Periodo no habilitado' USING ERRCODE='PP003';
    END IF;
    IF (accion_solicitada='AprobarVersion' AND vigente.estado<>'consolidado')
       OR (accion_solicitada='Publicar' AND vigente.estado<>'aprobado_autoridad') THEN
        RAISE EXCEPTION 'Transición no disponible' USING ERRCODE='PT001';
    END IF;
    IF accion_solicitada='Publicar' AND canal_interno IS NOT TRUE THEN
        RAISE EXCEPTION 'Publicación interna deshabilitada' USING ERRCODE='PV003';
    END IF;

    -- Los ajustes y las recuperaciones conservan su corte. Se concilian los datos sellados,
    -- nunca el conjunto actual de solicitudes, que puede incluir aprobaciones posteriores.
    IF version.total<=0 OR version.total IS DISTINCT FROM (
            SELECT sum(importe) FROM pacc.grupo_plan WHERE tenant_id=t AND version_id=id)
        OR EXISTS (
            SELECT FROM pacc.grupo_plan g LEFT JOIN pacc.origen_plan o USING (tenant_id,version_id,grupo_id)
            WHERE g.tenant_id=t AND g.version_id=id GROUP BY g.tenant_id,g.version_id,g.grupo_id
            HAVING g.importe IS DISTINCT FROM sum(o.importe))
        OR EXISTS (
            SELECT FROM pacc.origen_plan o JOIN pacc.revision_requerimiento r
                USING (tenant_id,ejercicio_id,requerimiento_id,revision)
            WHERE o.tenant_id=t AND o.version_id=id AND r.estado<>'aprobado_presupuesto') THEN
        RAISE EXCEPTION 'Versión sin conciliar' USING ERRCODE='23514';
    END IF;
    INSERT INTO pacc.decision_plan(tenant_id,ejercicio_id,periodo_id,version_id,revision,accion,operacion,sujeto,motivo)
    VALUES (t,version.ejercicio_id,p,id,esperada+1,accion_solicitada,op,actor,comentario);
    PERFORM pacc.auditar(t,actor,accion_solicitada,'version_plan',id::text,esperada+1,
        jsonb_build_object('estado',vigente.estado,'revision',esperada,'versionId',id),
        jsonb_build_object('estado',destino,'revision',esperada+1,'versionId',id,'ejercicioId',version.ejercicio_id,
            'periodoId',p,'revisionPeriodo',calendario.revision,'referenciaOperacion',op,
            'corte',version.corte,'total',version.total));
END $$;
REVOKE ALL ON FUNCTION pacc.decidir_plan(bigint,text,bigint,bigint,text,bigint,uuid,text,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.decidir_plan(bigint,text,bigint,bigint,text,bigint,uuid,text,boolean) TO pacc_app;

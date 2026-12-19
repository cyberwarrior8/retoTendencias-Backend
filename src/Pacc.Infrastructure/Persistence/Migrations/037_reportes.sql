-- BE-09-01. La delegación efectiva sigue siendo explícita.
UPDATE pacc.rol_delegable SET permisos=array_append(permisos,'reportes.consultar')
    WHERE rol IN ('autoridad','auditor','consultor');

CREATE FUNCTION pacc.exigir_reportes(t bigint,actor text,perfil text,departamento bigint,periodo_objetivo bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pacc.exigir_sujeto_unico(t,actor);
    PERFORM FROM pacc.usuario u JOIN pacc.rol_delegable r USING (rol) JOIN pacc.institucion i USING (tenant_id)
        WHERE u.tenant_id=t AND i.activa AND u.sujeto=exigir_reportes.actor AND u.estado='activo'
            AND u.pendiente IS NULL AND u.rol=perfil AND u.permisos <@ r.permisos
            AND 'reportes.consultar'=ANY(u.permisos)
            AND ((u.rol IN ('autoridad','auditor') AND departamento IS NULL AND r.ambito='institucion')
                OR (u.rol='consultor' AND u.departamento_id=departamento AND r.ambito='departamento'))
        FOR SHARE OF u,i;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    -- En READ COMMITTED cada paso ve las altas confirmadas durante la espera anterior.
    -- El orden coincide con publicación/apertura (030/031), solicitud (033) y ejecución (035).
    -- El instante de consulta se obtiene en otra sentencia, una vez resueltas las tres esperas.
    IF periodo_objetivo IS NOT NULL THEN
        PERFORM FROM pacc.periodo WHERE tenant_id=t AND periodo_id=periodo_objetivo FOR SHARE;
        IF NOT FOUND THEN RETURN; END IF;
        PERFORM FROM pacc.proceso_compra p JOIN pacc.grupo_plan g USING (tenant_id,version_id,grupo_id)
            WHERE p.tenant_id=t AND p.periodo_id=periodo_objetivo
              AND (departamento IS NULL OR g.departamento_id=departamento)
            ORDER BY p.proceso_id FOR SHARE OF p;
        PERFORM FROM pacc.solicitud_compra s JOIN pacc.proceso_compra p USING (tenant_id,proceso_id)
            JOIN pacc.grupo_plan g USING (tenant_id,version_id,grupo_id)
            WHERE p.tenant_id=t AND p.periodo_id=periodo_objetivo
              AND (departamento IS NULL OR g.departamento_id=departamento)
            ORDER BY s.solicitud_id FOR SHARE OF s;
    END IF;
END $$;
REVOKE ALL ON FUNCTION pacc.exigir_reportes(bigint,text,text,bigint,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.exigir_reportes(bigint,text,text,bigint,bigint) TO pacc_app;

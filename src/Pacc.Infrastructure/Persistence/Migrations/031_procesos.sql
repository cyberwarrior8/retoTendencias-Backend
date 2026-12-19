-- BE-06-02. Sin liberación automática de una procedencia reservada (DEC-09/10).
INSERT INTO pacc.rol_delegable(rol,ambito,permisos)
VALUES ('compras','institucion',ARRAY['compras.consultar','compras.iniciar']);

CREATE TABLE pacc.modalidad_compra (
    tenant_id bigint NOT NULL REFERENCES pacc.institucion,
    codigo text NOT NULL CHECK (codigo ~ '^[A-Z0-9_-]{1,40}$'),
    nombre text NOT NULL CHECK (btrim(nombre)<>''),
    desde date NOT NULL,
    hasta date CHECK (hasta>=desde),
    PRIMARY KEY (tenant_id,codigo)
);
CREATE TABLE pacc.proceso_compra (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    periodo_id bigint NOT NULL,
    proceso_id bigint GENERATED ALWAYS AS IDENTITY,
    version_id bigint NOT NULL,
    grupo_id bigint NOT NULL,
    trimestre smallint NOT NULL,
    revision_publicada bigint NOT NULL CHECK (revision_publicada=3),
    modalidad text NOT NULL,
    operacion uuid NOT NULL CHECK (operacion<>'00000000-0000-0000-0000-000000000000'),
    sujeto text NOT NULL CHECK (btrim(sujeto)<>''),
    creado timestamptz NOT NULL DEFAULT clock_timestamp(),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision=1),
    estado text NOT NULL DEFAULT 'iniciado' CHECK (estado='iniciado'),
    PRIMARY KEY (tenant_id,proceso_id),
    UNIQUE (tenant_id,operacion),
    UNIQUE (tenant_id,version_id,grupo_id),
    UNIQUE (tenant_id,proceso_id,version_id,grupo_id,trimestre),
    FOREIGN KEY (tenant_id,modalidad) REFERENCES pacc.modalidad_compra,
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id,version_id,revision_publicada)
        REFERENCES pacc.decision_plan(tenant_id,ejercicio_id,periodo_id,version_id,revision),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id,version_id,grupo_id,trimestre)
        REFERENCES pacc.grupo_plan(tenant_id,ejercicio_id,periodo_id,version_id,grupo_id,trimestre)
);
CREATE TABLE pacc.expediente (
    tenant_id bigint NOT NULL,
    expediente_id bigint GENERATED ALWAYS AS IDENTITY,
    proceso_id bigint NOT NULL,
    creado timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,expediente_id),
    UNIQUE (tenant_id,proceso_id),
    UNIQUE (tenant_id,proceso_id,expediente_id),
    FOREIGN KEY (tenant_id,proceso_id) REFERENCES pacc.proceso_compra
);
CREATE UNIQUE INDEX origen_grupo_exacto ON pacc.origen_plan
    (tenant_id,version_id,grupo_id,requerimiento_id,linea_id,trimestre);
CREATE TABLE pacc.origen_compra (
    tenant_id bigint NOT NULL,
    proceso_id bigint NOT NULL,
    version_id bigint NOT NULL,
    grupo_id bigint NOT NULL,
    requerimiento_id text NOT NULL,
    linea_id uuid NOT NULL,
    trimestre smallint NOT NULL,
    -- La clave no depende de la versión, la revisión o el grupo que figure en el nuevo corte.
    PRIMARY KEY (tenant_id,requerimiento_id,linea_id,trimestre),
    FOREIGN KEY (tenant_id,proceso_id,version_id,grupo_id,trimestre)
        REFERENCES pacc.proceso_compra(tenant_id,proceso_id,version_id,grupo_id,trimestre),
    FOREIGN KEY (tenant_id,version_id,grupo_id,requerimiento_id,linea_id,trimestre)
        REFERENCES pacc.origen_plan(tenant_id,version_id,grupo_id,requerimiento_id,linea_id,trimestre)
);
CREATE INDEX origen_por_compra ON pacc.origen_compra(tenant_id,proceso_id);

ALTER TABLE pacc.modalidad_compra ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.modalidad_compra FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));

ALTER TABLE pacc.proceso_compra ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.proceso_compra FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.proceso_compra
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento();

ALTER TABLE pacc.expediente ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.expediente FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.expediente
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento();

ALTER TABLE pacc.origen_compra ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.origen_compra FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.origen_compra
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento();
GRANT SELECT ON pacc.modalidad_compra,pacc.proceso_compra,pacc.expediente,pacc.origen_compra TO pacc_app;

CREATE VIEW pacc.lineas_compra WITH (security_invoker=true) AS
    SELECT g.tenant_id,g.ejercicio_id,g.periodo_id,g.version_id,g.grupo_id,p.revision,p.corte,
        g.departamento_id,g.trimestre,g.codigo_unspsc,g.rubro,g.codigo_unidad,g.codigo_auxiliar,
        g.moneda,g.importe,r.origenes,
        CASE WHEN r.ocupada THEN 'PROCESO_ACTIVO'
             WHEN r.origenes=0 OR r.suma<>g.importe THEN 'ORIGEN_INDETERMINADO' END AS bloqueo
    FROM pacc.version_publicada p JOIN pacc.grupo_plan g USING (tenant_id,ejercicio_id,periodo_id,version_id)
    CROSS JOIN LATERAL (
        SELECT count(*)::integer AS origenes,sum(o.importe) AS suma,bool_or(c.proceso_id IS NOT NULL) AS ocupada
        FROM pacc.origen_plan o LEFT JOIN pacc.origen_compra c
            USING (tenant_id,requerimiento_id,linea_id,trimestre)
        WHERE (o.tenant_id,o.version_id,o.grupo_id)=(g.tenant_id,g.version_id,g.grupo_id)
    ) r;
GRANT SELECT ON pacc.lineas_compra TO pacc_app;

CREATE FUNCTION pacc.exigir_compras(t bigint,actor text,escritura boolean) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    PERFORM pacc.exigir_sujeto_unico(t,actor);
    PERFORM FROM pacc.usuario u JOIN pacc.rol_delegable r USING (rol) JOIN pacc.institucion i USING (tenant_id)
        WHERE u.tenant_id=t AND i.activa AND u.sujeto=exigir_compras.actor AND u.estado='activo'
            AND u.pendiente IS NULL AND u.rol='compras' AND r.ambito='institucion'
            AND u.permisos <@ r.permisos AND 'compras.consultar'=ANY(u.permisos)
            AND (NOT escritura OR 'compras.iniciar'=ANY(u.permisos)) FOR SHARE OF u,i;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
END $$;

CREATE FUNCTION pacc.iniciar_compra(t bigint,actor text,v bigint,g bigint,esperada bigint,
    codigo_elegido text,op uuid) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    previa pacc.proceso_compra;
    linea pacc.lineas_compra;
    id bigint;
    carpeta bigint;
    vinculados bigint;
    hoy date;
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.institucion WHERE tenant_id=t AND activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('compra:'||t::text||':'||op::text,0));
    -- Compartir el orden de bloqueo con la publicación y volver a leer el corte tras la espera.
    PERFORM FROM pacc.periodo p JOIN pacc.grupo_plan l USING (tenant_id,ejercicio_id,periodo_id)
        WHERE l.tenant_id=t AND l.version_id=v AND l.grupo_id=g FOR UPDATE OF p;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    PERFORM pacc.exigir_compras(t,actor,true);
    SELECT * INTO previa FROM pacc.proceso_compra WHERE tenant_id=t AND operacion=op;
    IF FOUND THEN
        IF (previa.sujeto,previa.version_id,previa.grupo_id,previa.revision_publicada,previa.modalidad)
            IS DISTINCT FROM (actor,v,g,esperada,codigo_elegido) THEN
            RAISE EXCEPTION 'Referencia reutilizada' USING ERRCODE='PH001';
        END IF;
        RETURN previa.proceso_id;
    END IF;
    SELECT * INTO linea FROM pacc.lineas_compra WHERE tenant_id=t AND version_id=v AND grupo_id=g;
    IF NOT FOUND THEN RAISE EXCEPTION 'Publicación no vigente' USING ERRCODE='PC601'; END IF;
    IF esperada IS DISTINCT FROM linea.revision THEN
        RAISE EXCEPTION 'Revisión de publicación obsoleta' USING ERRCODE='PH003';
    END IF;
    IF linea.bloqueo='PROCESO_ACTIVO' THEN RAISE EXCEPTION 'Origen ocupado' USING ERRCODE='PC602'; END IF;
    IF linea.bloqueo IS NOT NULL THEN RAISE EXCEPTION 'Origen sin conciliar' USING ERRCODE='PC603'; END IF;
    hoy:=(clock_timestamp() AT TIME ZONE 'America/Santo_Domingo')::date;
    PERFORM FROM pacc.modalidad_compra m WHERE m.tenant_id=t AND m.codigo=codigo_elegido
        AND m.desde<=hoy AND (m.hasta IS NULL OR hoy<=m.hasta) FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Modalidad no vigente' USING ERRCODE='PC604'; END IF;
    BEGIN
        INSERT INTO pacc.proceso_compra(tenant_id,ejercicio_id,periodo_id,version_id,grupo_id,trimestre,
            revision_publicada,modalidad,operacion,sujeto)
        VALUES(t,linea.ejercicio_id,linea.periodo_id,v,g,linea.trimestre,esperada,codigo_elegido,op,actor)
        RETURNING proceso_id INTO STRICT id;
        INSERT INTO pacc.origen_compra(tenant_id,proceso_id,version_id,grupo_id,requerimiento_id,linea_id,trimestre)
            SELECT t,id,v,g,o.requerimiento_id,o.linea_id,o.trimestre FROM pacc.origen_plan o
            WHERE o.tenant_id=t AND o.version_id=v AND o.grupo_id=g ORDER BY o.requerimiento_id,o.linea_id;
        GET DIAGNOSTICS vinculados = ROW_COUNT;
        IF vinculados <> linea.origenes THEN
            RAISE EXCEPTION 'Origen sin conciliar' USING ERRCODE='PC603';
        END IF;
    EXCEPTION WHEN unique_violation THEN
        RAISE EXCEPTION 'Proceso ya activo' USING ERRCODE='PC602';
    END;
    BEGIN
        INSERT INTO pacc.expediente(tenant_id,proceso_id) VALUES(t,id) RETURNING expediente_id INTO STRICT carpeta;
    EXCEPTION WHEN OTHERS THEN
        RAISE EXCEPTION 'Expediente no disponible' USING ERRCODE='PC605';
    END;
    PERFORM pacc.auditar(t,actor,'IniciarCompra','proceso_compra',id::text,1,NULL,
        jsonb_build_object('estado','iniciado','revision',1,'periodoId',linea.periodo_id,'versionId',v,
            'grupoId',g,'expedienteId',carpeta,'referenciaOperacion',op,'monto',linea.importe,'moneda',linea.moneda));
    RETURN id;
END $$;
REVOKE ALL ON FUNCTION pacc.exigir_compras(bigint,text,boolean),
    pacc.iniciar_compra(bigint,text,bigint,bigint,bigint,text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.exigir_compras(bigint,text,boolean),
    pacc.iniciar_compra(bigint,text,bigint,bigint,bigint,text,uuid) TO pacc_app;

-- Conservar la política de 028 y permitir el perfil y estado adicionales.
CREATE OR REPLACE FUNCTION pacc.campos_auditor(datos jsonb)
RETURNS jsonb LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog,pg_temp AS $$
    SELECT coalesce(jsonb_object_agg(k,v),'{}'::jsonb)
    FROM jsonb_each(datos) AS campos(k,v)
    WHERE CASE
        WHEN k IN ('revision','anio','ejercicioId','periodoId','departamentoId','proyectoId','fuenteId',
                   'areaId','numeroLineas','filas','montoAnual','monto','disponible','reservado','total')
            THEN jsonb_typeof(v) IN ('number','null')
        WHEN k IN ('activa','activo','tieneLogo') THEN jsonb_typeof(v) IN ('boolean','null')
        WHEN k='moneda' THEN v='null' OR jsonb_typeof(v)='string' AND (v #>> '{}') ~ '^[A-Z]{3}$'
        WHEN k='estado' THEN v='null' OR jsonb_typeof(v)='string' AND (v #>> '{}') IN
            ('activo','invitado','bloqueado','desactivado','ACTIVO','INACTIVO','abierto','cerrado',
             'suspendido','creado','borrador','en_revision','observado','corregido','aprobado_area',
             'aprobado_presupuesto','rechazado','consolidado','aprobado_autoridad','publicado','iniciado')
        WHEN k='rol' THEN v='null' OR jsonb_typeof(v)='string' AND (v #>> '{}') IN
            ('sin_rol','planificador','director','presupuesto','autoridad','consultor','auditor','administrador','compras')
        ELSE false END
$$;

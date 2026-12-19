-- DB-04-03. El periodo identifica el conjunto. La publicación es un evento posterior.
ALTER TABLE pacc.linea_requerimiento ADD COLUMN rubro text
    CHECK (rubro=btrim(rubro) AND length(rubro) BETWEEN 1 AND 120);
CREATE OR REPLACE VIEW pacc.detalle_requerimiento WITH (security_invoker=true) AS
    SELECT l.tenant_id,l.ejercicio_id,l.requerimiento_id,l.revision,l.linea_id,l.codigo_insumo,l.revision_insumo,
        l.descripcion_tecnica,l.precio_unitario,l.cantidad_t1,l.cantidad_t2,l.cantidad_t3,l.cantidad_t4,
        l.importe_t1,l.importe_t2,l.importe_t3,l.importe_t4,l.importe_anual,
        i.nombre_insumo,i.codigo_unspsc,i.codigo_auxiliar,i.codigo_unidad,l.rubro
    FROM pacc.linea_requerimiento l JOIN pacc.insumo i
    ON (i.tenant_id,i.codigo_insumo,i.revision)=(l.tenant_id,l.codigo_insumo,l.revision_insumo);

CREATE TABLE pacc.version_plan (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    periodo_id bigint NOT NULL,
    version_id bigint GENERATED ALWAYS AS IDENTITY,
    operacion uuid NOT NULL,
    sujeto text NOT NULL CHECK (btrim(sujeto)<>''),
    motivo text,
    creada timestamptz NOT NULL DEFAULT clock_timestamp(),
    corte timestamptz NOT NULL,
    criterios text NOT NULL,
    recuperada_de bigint,
    exclusiones jsonb NOT NULL CHECK (jsonb_typeof(exclusiones)='array'),
    total numeric(18,2) NOT NULL CHECK (total>=0),
    transaccion xid8 NOT NULL DEFAULT pg_current_xact_id(),
    PRIMARY KEY (tenant_id,version_id),
    UNIQUE (tenant_id,operacion),
    UNIQUE (tenant_id,ejercicio_id,periodo_id,version_id),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id) REFERENCES pacc.periodo(tenant_id,ejercicio_id,periodo_id),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id,recuperada_de)
        REFERENCES pacc.version_plan(tenant_id,ejercicio_id,periodo_id,version_id),
    CHECK (recuperada_de IS NULL OR (recuperada_de<version_id AND coalesce(btrim(motivo),'')<>''))
);

CREATE TABLE pacc.grupo_plan (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    periodo_id bigint NOT NULL,
    version_id bigint NOT NULL,
    grupo_id bigint NOT NULL,
    departamento_id bigint NOT NULL,
    codigo_unspsc text NOT NULL,
    rubro text NOT NULL,
    trimestre smallint NOT NULL CHECK (trimestre BETWEEN 1 AND 4),
    codigo_unidad text NOT NULL,
    codigo_auxiliar text NOT NULL,
    moneda text NOT NULL,
    importe numeric(18,2) NOT NULL CHECK (importe>=0),
    PRIMARY KEY (tenant_id,version_id,grupo_id),
    UNIQUE (tenant_id,ejercicio_id,periodo_id,version_id,grupo_id,trimestre),
    UNIQUE (tenant_id,version_id,departamento_id,codigo_unspsc,rubro,trimestre,codigo_unidad,codigo_auxiliar,moneda),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id,version_id)
        REFERENCES pacc.version_plan(tenant_id,ejercicio_id,periodo_id,version_id)
);

CREATE TABLE pacc.origen_plan (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    periodo_id bigint NOT NULL,
    version_id bigint NOT NULL,
    grupo_id bigint NOT NULL,
    trimestre smallint NOT NULL,
    requerimiento_id text NOT NULL,
    revision bigint NOT NULL,
    linea_id uuid NOT NULL,
    importe numeric(18,2) NOT NULL CHECK (importe>=0),
    PRIMARY KEY (tenant_id,version_id,requerimiento_id,linea_id,trimestre),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id,version_id,grupo_id,trimestre)
        REFERENCES pacc.grupo_plan(tenant_id,ejercicio_id,periodo_id,version_id,grupo_id,trimestre),
    FOREIGN KEY (tenant_id,ejercicio_id,requerimiento_id,revision,linea_id)
        REFERENCES pacc.linea_requerimiento
);
CREATE INDEX origen_historico ON pacc.origen_plan(tenant_id,requerimiento_id,linea_id,trimestre);
CREATE INDEX origen_por_grupo ON pacc.origen_plan(tenant_id,version_id,grupo_id);

-- Cada versión se construye en una sola transacción. Ninguna compra verá adiciones posteriores.
CREATE FUNCTION pacc.verificar_plan() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF EXISTS (SELECT FROM nuevas n JOIN pacc.version_plan v USING (tenant_id,version_id)
        WHERE v.transaccion<>pg_current_xact_id()) THEN
        RAISE EXCEPTION 'Versión sellada' USING ERRCODE='23514';
    END IF;
    RETURN NULL;
END $$;

CREATE FUNCTION pacc.conciliar_plan() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.total IS DISTINCT FROM (SELECT sum(importe) FROM pacc.grupo_plan
            WHERE tenant_id=NEW.tenant_id AND version_id=NEW.version_id)
        OR EXISTS (
            SELECT FROM pacc.grupo_plan g LEFT JOIN pacc.origen_plan o USING (tenant_id,version_id,grupo_id)
            WHERE g.tenant_id=NEW.tenant_id AND g.version_id=NEW.version_id
            GROUP BY g.tenant_id,g.version_id,g.grupo_id HAVING g.importe IS DISTINCT FROM sum(o.importe)
        ) OR EXISTS (
            SELECT FROM pacc.origen_plan o JOIN pacc.grupo_plan g USING (tenant_id,version_id,grupo_id)
            JOIN pacc.detalle_requerimiento d ON (d.tenant_id,d.ejercicio_id,d.requerimiento_id,d.revision,d.linea_id)
                =(o.tenant_id,o.ejercicio_id,o.requerimiento_id,o.revision,o.linea_id)
            JOIN pacc.requerimiento r ON (r.tenant_id,r.requerimiento_id)=(o.tenant_id,o.requerimiento_id)
            JOIN pacc.ejercicio e ON (e.tenant_id,e.ejercicio_id)=(o.tenant_id,o.ejercicio_id)
            JOIN pacc.revision_requerimiento v ON (v.tenant_id,v.ejercicio_id,v.requerimiento_id,v.revision)
                =(o.tenant_id,o.ejercicio_id,o.requerimiento_id,o.revision)
            WHERE o.tenant_id=NEW.tenant_id AND o.version_id=NEW.version_id AND
              (v.estado<>'aprobado_presupuesto' OR
              (g.periodo_id,g.departamento_id,g.codigo_unspsc,g.rubro,g.codigo_unidad,g.codigo_auxiliar,g.moneda,o.importe)
              IS DISTINCT FROM
              (r.periodo_id,r.departamento_id,d.codigo_unspsc,d.rubro,d.codigo_unidad,d.codigo_auxiliar,e.moneda,
                (ARRAY[d.importe_t1,d.importe_t2,d.importe_t3,d.importe_t4])[o.trimestre]))
        ) THEN
        RAISE EXCEPTION 'Versión sin conciliar' USING ERRCODE='23514';
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER conciliar AFTER INSERT ON pacc.version_plan
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION pacc.conciliar_plan();

DO $$
DECLARE tabla text;
BEGIN
    FOREACH tabla IN ARRAY ARRAY['version_plan','grupo_plan','origen_plan'] LOOP
        EXECUTE format('CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.%I
            FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento()',tabla);
        IF tabla<>'version_plan' THEN
            EXECUTE format('CREATE TRIGGER sellar AFTER INSERT ON pacc.%I REFERENCING NEW TABLE AS nuevas
                FOR EACH STATEMENT EXECUTE FUNCTION pacc.verificar_plan()',tabla);
        END IF;
        EXECUTE format('ALTER TABLE pacc.%I ENABLE ROW LEVEL SECURITY',tabla);
        EXECUTE format('CREATE POLICY ambito ON pacc.%I FOR SELECT TO pacc_app
            USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion))',tabla);
        EXECUTE format('GRANT SELECT ON pacc.%I TO pacc_app',tabla);
    END LOOP;
END $$;

-- Operación interna. El servicio de consolidación deberá comprobar permiso, sujeto y auditoría.
CREATE FUNCTION pacc.crear_version(t bigint,e bigint,p bigint,op uuid,actor text,
    recuperar bigint DEFAULT NULL, razon text DEFAULT NULL) RETURNS bigint
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    anterior pacc.version_plan;
    resultado bigint;
    instante_corte timestamptz;
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'Se requiere READ COMMITTED' USING ERRCODE='0A000';
    END IF;
    PERFORM FROM pacc.periodo WHERE tenant_id=t AND ejercicio_id=e AND periodo_id=p FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    SELECT * INTO anterior FROM pacc.version_plan WHERE tenant_id=t AND operacion=op;
    IF FOUND THEN
        IF (anterior.ejercicio_id,anterior.periodo_id,anterior.sujeto,anterior.recuperada_de,anterior.motivo)
            IS DISTINCT FROM (e,p,actor,recuperar,razon) THEN
            RAISE EXCEPTION 'Operación incompatible' USING ERRCODE='23505';
        END IF;
        RETURN anterior.version_id;
    END IF;
    IF recuperar IS NOT NULL THEN
        INSERT INTO pacc.version_plan(tenant_id,ejercicio_id,periodo_id,operacion,sujeto,motivo,corte,
            criterios,recuperada_de,exclusiones,total)
        SELECT t,e,p,op,actor,razon,corte,criterios,recuperar,exclusiones,total
        FROM pacc.version_plan WHERE tenant_id=t AND ejercicio_id=e AND periodo_id=p AND version_id=recuperar
        RETURNING version_id INTO resultado;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        INSERT INTO pacc.grupo_plan
        SELECT t,e,p,resultado,grupo_id,departamento_id,codigo_unspsc,rubro,trimestre,codigo_unidad,
            codigo_auxiliar,moneda,importe FROM pacc.grupo_plan WHERE tenant_id=t AND version_id=recuperar;
        INSERT INTO pacc.origen_plan
        SELECT t,e,p,resultado,grupo_id,trimestre,requerimiento_id,revision,linea_id,importe
        FROM pacc.origen_plan WHERE tenant_id=t AND version_id=recuperar;
        RETURN resultado;
    END IF;

    -- Una única instantánea MVCC. No se filtra por estado hasta elegir la última revisión.
    instante_corte := clock_timestamp();
    WITH vigentes AS MATERIALIZED (
        SELECT DISTINCT ON (r.requerimiento_id) r.requerimiento_id,r.departamento_id,v.revision,v.estado,
            v.numero_lineas,f.moneda
        FROM pacc.requerimiento r JOIN pacc.revision_requerimiento v USING (tenant_id,ejercicio_id,requerimiento_id)
        JOIN pacc.ejercicio f USING (tenant_id,ejercicio_id)
        WHERE r.tenant_id=t AND r.ejercicio_id=e AND r.periodo_id=p
        ORDER BY r.requerimiento_id,v.revision DESC
    ), aportes AS MATERIALIZED (
        SELECT v.requerimiento_id,v.revision,d.linea_id,v.departamento_id,d.codigo_unspsc,d.rubro,
            q.trimestre,d.codigo_unidad,d.codigo_auxiliar,v.moneda,q.importe,
            dense_rank() OVER (ORDER BY v.departamento_id,d.codigo_unspsc,d.rubro,q.trimestre,
                d.codigo_unidad,d.codigo_auxiliar,v.moneda) AS grupo_id
        FROM vigentes v JOIN pacc.detalle_requerimiento d USING (requerimiento_id,revision)
        CROSS JOIN LATERAL (VALUES
            (1,d.cantidad_t1,d.importe_t1),(2,d.cantidad_t2,d.importe_t2),
            (3,d.cantidad_t3,d.importe_t3),(4,d.cantidad_t4,d.importe_t4)
        ) AS q(trimestre,cantidad,importe)
        WHERE d.tenant_id=t AND d.ejercicio_id=e AND v.estado='aprobado_presupuesto' AND q.cantidad>0
    ), cabecera AS (
        INSERT INTO pacc.version_plan(tenant_id,ejercicio_id,periodo_id,operacion,sujeto,motivo,
            corte,criterios,exclusiones,total)
        SELECT t,e,p,op,actor,razon,instante_corte,'DEC-09/v1',
            coalesce((SELECT jsonb_agg(jsonb_build_object('requerimiento',requerimiento_id,'revision',revision,
                'estado',estado,'lineas',numero_lineas) ORDER BY requerimiento_id)
                FROM vigentes WHERE estado<>'aprobado_presupuesto'),'[]'),sum(importe)
        FROM aportes HAVING count(*)>0 RETURNING version_id
    ), grupos AS (
        INSERT INTO pacc.grupo_plan
        SELECT t,e,p,c.version_id,a.grupo_id,a.departamento_id,a.codigo_unspsc,a.rubro,
            a.trimestre,a.codigo_unidad,a.codigo_auxiliar,a.moneda,sum(a.importe)
        FROM aportes a CROSS JOIN cabecera c
        GROUP BY c.version_id,a.grupo_id,a.departamento_id,a.codigo_unspsc,a.rubro,
            a.trimestre,a.codigo_unidad,a.codigo_auxiliar,a.moneda
        RETURNING version_id,grupo_id
    ), origenes AS (
        INSERT INTO pacc.origen_plan
        SELECT t,e,p,g.version_id,a.grupo_id,a.trimestre,a.requerimiento_id,a.revision,a.linea_id,a.importe
        FROM aportes a JOIN grupos g USING (grupo_id)
    )
    SELECT version_id INTO resultado FROM cabecera;
    IF resultado IS NULL THEN RAISE EXCEPTION 'Sin aportes elegibles' USING ERRCODE='P0002'; END IF;
    RETURN resultado;
END $$;

CREATE VIEW pacc.procedencia_plan WITH (security_invoker=true) AS
    SELECT o.*,r.proyecto_id,r.fuente_id,d.codigo_insumo,d.revision_insumo,
        (ARRAY[d.cantidad_t1,d.cantidad_t2,d.cantidad_t3,d.cantidad_t4])[o.trimestre] AS cantidad,d.precio_unitario
    FROM pacc.origen_plan o JOIN pacc.revision_requerimiento r USING (tenant_id,ejercicio_id,requerimiento_id,revision)
    JOIN pacc.linea_requerimiento d USING (tenant_id,ejercicio_id,requerimiento_id,revision,linea_id);

-- Firma de cada grupo para comparar tanto el importe como su composición histórica.
CREATE VIEW pacc.comparacion_plan WITH (security_invoker=true) AS
    SELECT g.*,v.criterios,x.origenes
    FROM pacc.grupo_plan g JOIN pacc.version_plan v USING (tenant_id,version_id)
    JOIN LATERAL (
        SELECT jsonb_agg(jsonb_build_array(o.requerimiento_id,o.linea_id,o.revision,o.importe)
            ORDER BY o.requerimiento_id,o.linea_id) AS origenes
        FROM pacc.origen_plan o
        WHERE o.tenant_id=g.tenant_id AND o.version_id=g.version_id AND o.grupo_id=g.grupo_id
    ) x ON true;
GRANT SELECT ON pacc.procedencia_plan,pacc.comparacion_plan TO pacc_app;
REVOKE ALL ON FUNCTION pacc.verificar_plan(),pacc.conciliar_plan(),
    pacc.crear_version(bigint,bigint,bigint,uuid,text,bigint,text) FROM PUBLIC;

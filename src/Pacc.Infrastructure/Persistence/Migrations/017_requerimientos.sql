-- DB-04-01. Migración transaccional tras 014. Solo lecturas para pacc_app.
CREATE TABLE pacc.requerimiento (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    requerimiento_id text NOT NULL DEFAULT gen_random_uuid()::text CHECK (btrim(requerimiento_id)<>''),
    periodo_id bigint NOT NULL,
    departamento_id bigint NOT NULL,
    tipo_departamento text GENERATED ALWAYS AS ('departamento'::text) STORED,
    creador text NOT NULL CHECK (btrim(creador)<>''),
    creado timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,requerimiento_id),
    UNIQUE (tenant_id,ejercicio_id,requerimiento_id),
    FOREIGN KEY (tenant_id,ejercicio_id,periodo_id) REFERENCES pacc.periodo(tenant_id,ejercicio_id,periodo_id),
    FOREIGN KEY (tenant_id,departamento_id,tipo_departamento) REFERENCES pacc.organizacion(tenant_id,nodo_id,tipo)
);
CREATE INDEX requerimientos_por_periodo ON pacc.requerimiento(tenant_id,periodo_id,departamento_id);

CREATE TABLE pacc.revision_requerimiento (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    requerimiento_id text NOT NULL,
    revision bigint NOT NULL CHECK (revision>0),
    numero_lineas integer NOT NULL DEFAULT 0 CHECK (numero_lineas>=0),
    estado text NOT NULL DEFAULT 'borrador' CHECK (estado IN
        ('borrador','en_revision','observado','corregido','aprobado_area','aprobado_presupuesto','rechazado')),
    proyecto_id bigint,
    fuente_id bigint,
    area_id bigint,
    tipo_area text GENERATED ALWAYS AS ('area'::text) STORED,
    responsable_id bigint,
    sujeto text NOT NULL CHECK (btrim(sujeto)<>''),
    instante timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,ejercicio_id,requerimiento_id,revision),
    FOREIGN KEY (tenant_id,ejercicio_id,requerimiento_id)
        REFERENCES pacc.requerimiento(tenant_id,ejercicio_id,requerimiento_id),
    FOREIGN KEY (tenant_id,ejercicio_id,proyecto_id) REFERENCES pacc.proyecto,
    FOREIGN KEY (tenant_id,ejercicio_id,fuente_id) REFERENCES pacc.fuente,
    FOREIGN KEY (tenant_id,area_id,tipo_area) REFERENCES pacc.organizacion(tenant_id,nodo_id,tipo),
    FOREIGN KEY (tenant_id,responsable_id) REFERENCES pacc.usuario
);

-- La aprobación conserva el vínculo con la revisión que se sometió a presupuesto.
ALTER TABLE pacc.operacion_presupuestaria ADD CONSTRAINT operacion_revision_requerimiento
    FOREIGN KEY (tenant_id,ejercicio_id,requerimiento_id,revision_requerimiento)
    REFERENCES pacc.revision_requerimiento;

CREATE FUNCTION pacc.validar_revision_requerimiento() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    departamento bigint;
BEGIN
    SELECT r.departamento_id INTO departamento FROM pacc.requerimiento r
    WHERE r.tenant_id=NEW.tenant_id AND r.ejercicio_id=NEW.ejercicio_id
        AND r.requerimiento_id=NEW.requerimiento_id FOR UPDATE;
    IF NOT FOUND THEN RAISE foreign_key_violation; END IF;
    IF NEW.revision <> (SELECT coalesce(max(v.revision),0)+1 FROM pacc.revision_requerimiento v
        WHERE v.tenant_id=NEW.tenant_id AND v.ejercicio_id=NEW.ejercicio_id
            AND v.requerimiento_id=NEW.requerimiento_id) THEN
        RAISE EXCEPTION 'Revisión no consecutiva' USING ERRCODE='23514';
    END IF;
    IF NEW.area_id IS NOT NULL AND NOT EXISTS (
        SELECT FROM pacc.organizacion a JOIN pacc.organizacion u
            ON (u.tenant_id,u.nodo_id)=(a.tenant_id,a.padre_id)
        WHERE a.tenant_id=NEW.tenant_id AND a.nodo_id=NEW.area_id AND a.tipo='area'
          AND u.padre_id=departamento) THEN
        RAISE EXCEPTION 'Área de otro departamento' USING ERRCODE='23503';
    END IF;
    IF NEW.responsable_id IS NOT NULL THEN
        PERFORM FROM pacc.usuario WHERE tenant_id=NEW.tenant_id AND usuario_id=NEW.responsable_id
            AND departamento_id=departamento FOR SHARE;
        IF NOT FOUND THEN RAISE EXCEPTION 'Responsable de otro departamento' USING ERRCODE='23503'; END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER validar_revision BEFORE INSERT ON pacc.revision_requerimiento
    FOR EACH ROW EXECUTE FUNCTION pacc.validar_revision_requerimiento();

-- Mantener numeric sin coerción de escala en las entradas para rechazar decimales sobrantes.
CREATE DOMAIN pacc.cantidad_trimestral AS numeric CHECK (
    VALUE BETWEEN 0 AND 99999999999999.9999 AND scale(VALUE)<=4);
CREATE DOMAIN pacc.precio_unitario AS numeric CHECK (
    VALUE BETWEEN 0 AND 9999999999999999.99 AND scale(VALUE)<=2);
CREATE TABLE pacc.linea_requerimiento (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    requerimiento_id text NOT NULL,
    revision bigint NOT NULL,
    linea_id uuid NOT NULL DEFAULT gen_random_uuid(),
    codigo_insumo text NOT NULL,
    revision_insumo bigint NOT NULL,
    descripcion_tecnica text CHECK (length(descripcion_tecnica)<=2000),
    precio_unitario pacc.precio_unitario NOT NULL,
    cantidad_t1 pacc.cantidad_trimestral NOT NULL,
    cantidad_t2 pacc.cantidad_trimestral NOT NULL,
    cantidad_t3 pacc.cantidad_trimestral NOT NULL,
    cantidad_t4 pacc.cantidad_trimestral NOT NULL,
    importe_t1 numeric(18,2) GENERATED ALWAYS AS (round(cantidad_t1*precio_unitario,2)) STORED,
    importe_t2 numeric(18,2) GENERATED ALWAYS AS (round(cantidad_t2*precio_unitario,2)) STORED,
    importe_t3 numeric(18,2) GENERATED ALWAYS AS (round(cantidad_t3*precio_unitario,2)) STORED,
    importe_t4 numeric(18,2) GENERATED ALWAYS AS (round(cantidad_t4*precio_unitario,2)) STORED,
    importe_anual numeric(18,2) GENERATED ALWAYS AS
        (round(cantidad_t1*precio_unitario,2)+round(cantidad_t2*precio_unitario,2)
        +round(cantidad_t3*precio_unitario,2)+round(cantidad_t4*precio_unitario,2)) STORED,
    PRIMARY KEY (tenant_id,ejercicio_id,requerimiento_id,revision,linea_id),
    FOREIGN KEY (tenant_id,ejercicio_id,requerimiento_id,revision) REFERENCES pacc.revision_requerimiento,
    FOREIGN KEY (tenant_id,codigo_insumo,revision_insumo) REFERENCES pacc.insumo
);
CREATE FUNCTION pacc.validar_total_requerimiento() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'Se requiere READ COMMITTED' USING ERRCODE='0A000';
    END IF;
    -- Serializar por solicitud, incluso si dos lotes afectan líneas diferentes.
    PERFORM FROM pacc.requerimiento r
    JOIN (SELECT DISTINCT tenant_id,ejercicio_id,requerimiento_id FROM nuevas) x
        USING (tenant_id,ejercicio_id,requerimiento_id)
    ORDER BY r.tenant_id,r.requerimiento_id FOR NO KEY UPDATE OF r;
    IF EXISTS (
        SELECT FROM pacc.linea_requerimiento
        JOIN pacc.revision_requerimiento USING (tenant_id,ejercicio_id,requerimiento_id,revision)
        JOIN (SELECT DISTINCT tenant_id,ejercicio_id,requerimiento_id,revision FROM nuevas) x
            USING (tenant_id,ejercicio_id,requerimiento_id,revision)
        GROUP BY tenant_id,ejercicio_id,requerimiento_id,revision,numero_lineas
        HAVING count(*)>numero_lineas
    ) THEN
        RAISE EXCEPTION 'La revisión ya está completa' USING ERRCODE='23514';
    END IF;
    IF EXISTS (
        SELECT FROM pacc.linea_requerimiento l
        JOIN (SELECT DISTINCT tenant_id,ejercicio_id,requerimiento_id,revision FROM nuevas) x
            USING (tenant_id,ejercicio_id,requerimiento_id,revision)
        GROUP BY l.tenant_id,l.ejercicio_id,l.requerimiento_id,l.revision
        HAVING sum(l.importe_anual)>9999999999999999.99
    ) THEN
        RAISE EXCEPTION 'Total fuera de rango' USING ERRCODE='22003';
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER verificar_total AFTER INSERT ON pacc.linea_requerimiento
    REFERENCING NEW TABLE AS nuevas FOR EACH STATEMENT EXECUTE FUNCTION pacc.validar_total_requerimiento();

-- El número de líneas se declara al crear la revisión y queda sellado al confirmar.
CREATE FUNCTION pacc.verificar_lineas() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.numero_lineas <> (SELECT count(*) FROM pacc.linea_requerimiento
        WHERE tenant_id=NEW.tenant_id AND ejercicio_id=NEW.ejercicio_id
          AND requerimiento_id=NEW.requerimiento_id AND revision=NEW.revision) THEN
        RAISE EXCEPTION 'Faltan líneas en la revisión' USING ERRCODE='23514';
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER verificar_lineas AFTER INSERT ON pacc.revision_requerimiento
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION pacc.verificar_lineas();

CREATE FUNCTION pacc.conservar_requerimiento() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Guarde una revisión nueva' USING ERRCODE='23514';
END $$;
DO $$
DECLARE tabla text;
BEGIN
    FOREACH tabla IN ARRAY ARRAY['requerimiento','revision_requerimiento','linea_requerimiento'] LOOP
        EXECUTE format('CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.%I
            FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento()',tabla);
        EXECUTE format('ALTER TABLE pacc.%I ENABLE ROW LEVEL SECURITY',tabla);
        EXECUTE format('CREATE POLICY ambito ON pacc.%I FOR SELECT TO pacc_app
            USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion))',tabla);
        EXECUTE format('GRANT SELECT ON pacc.%I TO pacc_app',tabla);
    END LOOP;
END $$;

CREATE VIEW pacc.detalle_requerimiento WITH (security_invoker=true) AS
    SELECT l.*,i.nombre_insumo,i.codigo_unspsc,i.codigo_auxiliar,i.codigo_unidad
    FROM pacc.linea_requerimiento l JOIN pacc.insumo i
    ON (i.tenant_id,i.codigo_insumo,i.revision)=(l.tenant_id,l.codigo_insumo,l.revision_insumo);
GRANT SELECT ON pacc.detalle_requerimiento TO pacc_app;
REVOKE ALL ON FUNCTION pacc.conservar_requerimiento(),pacc.validar_revision_requerimiento(),
    pacc.validar_total_requerimiento(),pacc.verificar_lineas() FROM PUBLIC;

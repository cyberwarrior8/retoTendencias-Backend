-- DB-03-01 · RF-006. Aplicar como pacc_migration en una sola transacción.
-- Identidad por versión. Un código cerrado sigue siendo referenciable en su ejercicio.
DO $$
DECLARE
    dimension text;
    padre text;
BEGIN
    FOREACH dimension IN ARRAY ARRAY['partida','programa','subprograma','actividad',
                                      'proyecto','fondo','fuente','financiador'] LOOP
        padre := CASE dimension WHEN 'subprograma' THEN 'programa'
                                WHEN 'actividad' THEN 'subprograma' END;
        EXECUTE format('CREATE TABLE pacc.%I (
            tenant_id bigint NOT NULL,
            ejercicio_id bigint NOT NULL,
            %I bigint GENERATED ALWAYS AS IDENTITY,
            codigo text NOT NULL CHECK (codigo ~ ''^[^[:space:]]+$''),
            nombre text NOT NULL CHECK (nombre ~ ''[^[:space:]]''),
            activo boolean NOT NULL DEFAULT true,
            PRIMARY KEY (tenant_id, ejercicio_id, %I),
            FOREIGN KEY (tenant_id, ejercicio_id) REFERENCES pacc.ejercicio
        )', dimension, dimension || '_id', dimension || '_id');
        IF padre IS NOT NULL THEN
            EXECUTE format('ALTER TABLE pacc.%I ADD COLUMN %I bigint NOT NULL,
                ADD FOREIGN KEY (tenant_id, ejercicio_id, %I) REFERENCES pacc.%I',
                dimension, padre || '_id', padre || '_id', padre);
        END IF;
        EXECUTE format('CREATE UNIQUE INDEX %I ON pacc.%I
            (tenant_id, ejercicio_id, %s codigo) WHERE activo',
            dimension || '_vigente', dimension,
            CASE WHEN padre IS NULL THEN '' ELSE format('%I,', padre || '_id') END);
    END LOOP;
END $$;

-- El auxiliar del catálogo se asigna explícitamente a la combinación.
-- La actividad determina el subprograma y éste el programa.
CREATE TABLE pacc.clasificacion_presupuestaria (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    clasificacion_id bigint GENERATED ALWAYS AS IDENTITY,
    partida_id bigint NOT NULL,
    codigo_auxiliar text NOT NULL,
    actividad_id bigint NOT NULL,
    proyecto_id bigint,
    fondo_id bigint NOT NULL,
    fuente_id bigint NOT NULL,
    financiador_id bigint NOT NULL,
    activo boolean NOT NULL DEFAULT true,
    PRIMARY KEY (tenant_id, ejercicio_id, clasificacion_id),
    FOREIGN KEY (tenant_id, ejercicio_id, partida_id) REFERENCES pacc.partida,
    FOREIGN KEY (tenant_id, codigo_auxiliar) REFERENCES pacc.auxiliares_presupuestarios,
    FOREIGN KEY (tenant_id, ejercicio_id, actividad_id) REFERENCES pacc.actividad,
    FOREIGN KEY (tenant_id, ejercicio_id, proyecto_id) REFERENCES pacc.proyecto,
    FOREIGN KEY (tenant_id, ejercicio_id, fondo_id) REFERENCES pacc.fondo,
    FOREIGN KEY (tenant_id, ejercicio_id, fuente_id) REFERENCES pacc.fuente,
    FOREIGN KEY (tenant_id, ejercicio_id, financiador_id) REFERENCES pacc.financiador
);

CREATE UNIQUE INDEX clasificacion_vigente ON pacc.clasificacion_presupuestaria
    (tenant_id, ejercicio_id, partida_id, codigo_auxiliar, actividad_id, proyecto_id,
     fondo_id, fuente_id, financiador_id) NULLS NOT DISTINCT WHERE activo;

-- Evidencia independiente del auxiliar. Se conserva el texto de cada par de la fuente.
CREATE TABLE pacc.correspondencia_ccp (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    correspondencia_id bigint GENERATED ALWAYS AS IDENTITY,
    codigo_ccp text NOT NULL CHECK (codigo_ccp ~ '[^[:space:]]'),
    descripcion_ccp text NOT NULL CHECK (descripcion_ccp ~ '[^[:space:]]'),
    cuenta_contable text NOT NULL CHECK (cuenta_contable ~ '[^[:space:]]'),
    descripcion_contable text NOT NULL CHECK (descripcion_contable ~ '[^[:space:]]'),
    activo boolean NOT NULL DEFAULT true,
    PRIMARY KEY (tenant_id, ejercicio_id, correspondencia_id),
    FOREIGN KEY (tenant_id, ejercicio_id) REFERENCES pacc.ejercicio
);
CREATE UNIQUE INDEX correspondencia_vigente ON pacc.correspondencia_ccp
    (tenant_id, ejercicio_id, codigo_ccp, cuenta_contable) WHERE activo;

-- La vista conserva las filas históricas y calcula la vigencia de toda la cadena.
CREATE VIEW pacc.detalle_clasificacion WITH (security_invoker = true) AS
SELECT c.tenant_id, c.ejercicio_id, c.clasificacion_id,
       p.codigo AS partida, c.codigo_auxiliar, g.codigo AS programa, s.codigo AS subprograma,
       a.codigo AS actividad, y.codigo AS proyecto, f.codigo AS fondo,
       u.codigo AS fuente, i.codigo AS financiador,
       c.activo AND p.activo AND x.activo AND a.activo AND s.activo AND g.activo
       AND (c.proyecto_id IS NULL OR y.activo) AND f.activo AND u.activo AND i.activo AS vigente
FROM pacc.clasificacion_presupuestaria c
JOIN pacc.partida p USING (tenant_id, ejercicio_id, partida_id)
JOIN pacc.auxiliares_presupuestarios x USING (tenant_id, codigo_auxiliar)
JOIN pacc.actividad a USING (tenant_id, ejercicio_id, actividad_id)
JOIN pacc.subprograma s USING (tenant_id, ejercicio_id, subprograma_id)
JOIN pacc.programa g USING (tenant_id, ejercicio_id, programa_id)
LEFT JOIN pacc.proyecto y USING (tenant_id, ejercicio_id, proyecto_id)
JOIN pacc.fondo f USING (tenant_id, ejercicio_id, fondo_id)
JOIN pacc.fuente u USING (tenant_id, ejercicio_id, fuente_id)
JOIN pacc.financiador i USING (tenant_id, ejercicio_id, financiador_id);

-- AFTER INSERT: la fila ya pasó RLS. El bloqueo del auxiliar necesita privilegios
-- de su propietario sin otorgar UPDATE sobre el catálogo al rol de aplicación.
CREATE FUNCTION pacc.validar_clasificador() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF TG_TABLE_NAME = 'subprograma' THEN
        PERFORM FROM pacc.programa WHERE tenant_id = NEW.tenant_id
            AND ejercicio_id = NEW.ejercicio_id AND programa_id = NEW.programa_id AND activo
            FOR SHARE;
    ELSIF TG_TABLE_NAME = 'actividad' THEN
        PERFORM FROM pacc.subprograma s JOIN pacc.programa g USING (tenant_id, ejercicio_id, programa_id)
            WHERE s.tenant_id = NEW.tenant_id AND s.ejercicio_id = NEW.ejercicio_id
            AND s.subprograma_id = NEW.subprograma_id AND s.activo AND g.activo
            FOR SHARE;
    ELSE
        -- El proyecto es opcional. No se puede bloquear el lado anulable del LEFT JOIN.
        IF NEW.proyecto_id IS NOT NULL THEN
            PERFORM FROM pacc.proyecto WHERE tenant_id = NEW.tenant_id
                AND ejercicio_id = NEW.ejercicio_id AND proyecto_id = NEW.proyecto_id AND activo
                FOR SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Proyecto ausente o inactivo' USING ERRCODE = '23503';
            END IF;
        END IF;
        PERFORM FROM pacc.clasificacion_presupuestaria c
            JOIN pacc.partida p USING (tenant_id, ejercicio_id, partida_id)
            JOIN pacc.auxiliares_presupuestarios x USING (tenant_id, codigo_auxiliar)
            JOIN pacc.actividad a USING (tenant_id, ejercicio_id, actividad_id)
            JOIN pacc.subprograma s USING (tenant_id, ejercicio_id, subprograma_id)
            JOIN pacc.programa g USING (tenant_id, ejercicio_id, programa_id)
            JOIN pacc.fondo f USING (tenant_id, ejercicio_id, fondo_id)
            JOIN pacc.fuente u USING (tenant_id, ejercicio_id, fuente_id)
            JOIN pacc.financiador i USING (tenant_id, ejercicio_id, financiador_id)
            WHERE c.tenant_id = NEW.tenant_id AND c.ejercicio_id = NEW.ejercicio_id
            AND c.clasificacion_id = NEW.clasificacion_id AND c.activo
            AND p.activo AND x.activo AND a.activo AND s.activo AND g.activo
            AND f.activo AND u.activo AND i.activo
            FOR SHARE OF p, x, a, s, g, f, u, i;
    END IF;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Clasificador ausente o inactivo' USING ERRCODE = '23503';
    END IF;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION pacc.validar_clasificador() FROM PUBLIC;

CREATE FUNCTION pacc.proteger_clasificador() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.activo AND NOT NEW.activo
       AND to_jsonb(OLD) - 'activo' = to_jsonb(NEW) - 'activo' THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Cierre la versión y dé de alta otra' USING ERRCODE = '23514';
END $$;

DO $$
DECLARE tabla text;
BEGIN
    FOREACH tabla IN ARRAY ARRAY['partida','programa','subprograma','actividad','proyecto',
        'fondo','fuente','financiador','clasificacion_presupuestaria','correspondencia_ccp'] LOOP
        EXECUTE format('ALTER TABLE pacc.%I ENABLE ROW LEVEL SECURITY', tabla);
        EXECUTE format('CREATE POLICY ambito ON pacc.%I TO pacc_app
            USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion))', tabla);
        EXECUTE format('GRANT SELECT, UPDATE (activo) ON pacc.%I TO pacc_app', tabla);
        EXECUTE format('CREATE TRIGGER historial BEFORE UPDATE OR DELETE ON pacc.%I
            FOR EACH ROW EXECUTE FUNCTION pacc.proteger_clasificador()', tabla);
        EXECUTE format('CREATE TRIGGER conservar BEFORE TRUNCATE ON pacc.%I
            FOR EACH STATEMENT EXECUTE FUNCTION pacc.proteger_clasificador()', tabla);
        IF tabla IN ('subprograma','actividad','clasificacion_presupuestaria') THEN
            EXECUTE format('CREATE TRIGGER vigencia AFTER INSERT ON pacc.%I
                FOR EACH ROW EXECUTE FUNCTION pacc.validar_clasificador()', tabla);
        END IF;
    END LOOP;
END $$;

GRANT SELECT ON pacc.detalle_clasificacion TO pacc_app;
GRANT INSERT (tenant_id, ejercicio_id, codigo, nombre)
    ON pacc.partida, pacc.programa, pacc.proyecto, pacc.fondo, pacc.fuente, pacc.financiador TO pacc_app;
GRANT INSERT (tenant_id, ejercicio_id, codigo, nombre, programa_id) ON pacc.subprograma TO pacc_app;
GRANT INSERT (tenant_id, ejercicio_id, codigo, nombre, subprograma_id) ON pacc.actividad TO pacc_app;
GRANT INSERT (tenant_id, ejercicio_id, partida_id, codigo_auxiliar, actividad_id, proyecto_id,
    fondo_id, fuente_id, financiador_id) ON pacc.clasificacion_presupuestaria TO pacc_app;
GRANT INSERT (tenant_id, ejercicio_id, codigo_ccp, descripcion_ccp, cuenta_contable,
    descripcion_contable) ON pacc.correspondencia_ccp TO pacc_app;

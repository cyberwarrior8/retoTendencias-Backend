-- DB-03-02 · RF-006 y RF-010. Ejecutar con pacc_migration en una transacción.
CREATE TABLE pacc.techo (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    techo_id bigint GENERATED ALWAYS AS IDENTITY,
    anio smallint NOT NULL,
    moneda text NOT NULL,
    nivel text NOT NULL,
    departamento_id bigint,
    tipo_departamento text GENERATED ALWAYS AS ('departamento'::text) STORED,
    proyecto_id bigint,
    fuente_id bigint,
    monto numeric NOT NULL CHECK (monto BETWEEN 0 AND 9999999999999999.99 AND scale(monto) <= 2),
    reservado numeric NOT NULL DEFAULT 0.00 CHECK (reservado BETWEEN 0 AND monto AND scale(reservado) <= 2),
    disponible numeric(18,2) GENERATED ALWAYS AS (monto - reservado) STORED,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    sujeto text NOT NULL CHECK (sujeto ~ '[^[:space:]]'),
    PRIMARY KEY (tenant_id, ejercicio_id, techo_id),
    UNIQUE NULLS NOT DISTINCT (tenant_id, ejercicio_id, moneda, nivel, departamento_id, proyecto_id, fuente_id),
    FOREIGN KEY (tenant_id, ejercicio_id, anio, moneda)
        REFERENCES pacc.ejercicio (tenant_id, ejercicio_id, anio, moneda),
    FOREIGN KEY (tenant_id, departamento_id, tipo_departamento)
        REFERENCES pacc.organizacion (tenant_id, nodo_id, tipo),
    FOREIGN KEY (tenant_id, ejercicio_id, proyecto_id) REFERENCES pacc.proyecto,
    FOREIGN KEY (tenant_id, ejercicio_id, fuente_id) REFERENCES pacc.fuente,
    CHECK (
        (nivel = 'INSTITUCIONAL' AND departamento_id IS NULL AND proyecto_id IS NULL AND fuente_id IS NULL)
        OR (nivel = 'DEPARTAMENTAL' AND departamento_id IS NOT NULL AND proyecto_id IS NULL AND fuente_id IS NULL)
        OR (nivel = 'PROYECTO' AND departamento_id IS NULL AND proyecto_id IS NOT NULL)
    )
);

-- El ámbito y la moneda son inmutables en techo. El importe se registra en cada revisión.
CREATE TABLE pacc.revision_techo (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    techo_id bigint NOT NULL,
    revision bigint NOT NULL,
    monto numeric(18,2) NOT NULL,
    sujeto text NOT NULL,
    instante timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, ejercicio_id, techo_id, revision),
    FOREIGN KEY (tenant_id, ejercicio_id, techo_id) REFERENCES pacc.techo
);

ALTER TABLE pacc.techo ENABLE ROW LEVEL SECURITY;
ALTER TABLE pacc.revision_techo ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.techo TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
CREATE POLICY ambito ON pacc.revision_techo FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.techo, pacc.revision_techo TO pacc_app;
GRANT INSERT (tenant_id, ejercicio_id, moneda, nivel, departamento_id, proyecto_id, fuente_id, monto, sujeto),
    UPDATE (monto, revision, sujeto) ON pacc.techo TO pacc_app;

CREATE FUNCTION pacc.validar_techo() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT e.anio INTO NEW.anio FROM pacc.ejercicio e
        WHERE e.tenant_id=NEW.tenant_id AND e.ejercicio_id=NEW.ejercicio_id AND e.moneda=NEW.moneda;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Ejercicio o moneda incompatible' USING ERRCODE = '23503';
        END IF;
        IF NEW.revision <> 1 OR NEW.reservado <> 0 THEN
            RAISE EXCEPTION 'El techo empieza en revisión 1 sin reservas' USING ERRCODE = '23514';
        END IF;
    ELSE
        IF (NEW.tenant_id,NEW.ejercicio_id,NEW.techo_id,NEW.anio,NEW.moneda,NEW.nivel,
            NEW.departamento_id,NEW.proyecto_id,NEW.fuente_id)
           IS DISTINCT FROM
           (OLD.tenant_id,OLD.ejercicio_id,OLD.techo_id,OLD.anio,OLD.moneda,OLD.nivel,
            OLD.departamento_id,OLD.proyecto_id,OLD.fuente_id) THEN
            RAISE EXCEPTION 'El ámbito del techo es inmutable' USING ERRCODE = '23514';
        END IF;
        -- El movimiento de saldo de DB-03-03 conserva la revisión de configuración.
        IF NEW.reservado IS DISTINCT FROM OLD.reservado THEN
            IF (NEW.revision,NEW.monto,NEW.sujeto) IS DISTINCT FROM (OLD.revision,OLD.monto,OLD.sujeto) THEN
                RAISE EXCEPTION 'Separe la reserva del cambio de techo' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END IF;
        IF NEW.revision <> OLD.revision + 1 THEN
            RAISE EXCEPTION 'Revisión de techo obsoleta' USING ERRCODE = '23514';
        END IF;
    END IF;
    IF scale(NEW.monto) > 2 THEN
        RAISE EXCEPTION 'El monto admite hasta dos decimales' USING ERRCODE = '23514';
    END IF;
    NEW.monto := round(NEW.monto, 2);
    RETURN NEW;
END $$;

-- Después de RLS y las comprobaciones estructurales, bloquear vínculos vigentes.
-- El rol de la API no dispone de escritura directa en el historial.
CREATE FUNCTION pacc.registrar_revision_techo() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.revision = OLD.revision THEN
        RETURN NEW;
    END IF;
    IF NEW.departamento_id IS NOT NULL THEN
        PERFORM FROM pacc.organizacion WHERE tenant_id=NEW.tenant_id
            AND nodo_id=NEW.departamento_id AND tipo='departamento' AND activa FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Departamento no disponible' USING ERRCODE = '23503';
        END IF;
    END IF;
    IF NEW.proyecto_id IS NOT NULL THEN
        PERFORM FROM pacc.proyecto WHERE tenant_id=NEW.tenant_id AND ejercicio_id=NEW.ejercicio_id
            AND proyecto_id=NEW.proyecto_id AND activo FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Proyecto no disponible' USING ERRCODE = '23503';
        END IF;
    END IF;
    IF NEW.fuente_id IS NOT NULL THEN
        PERFORM FROM pacc.fuente WHERE tenant_id=NEW.tenant_id AND ejercicio_id=NEW.ejercicio_id
            AND fuente_id=NEW.fuente_id AND activo FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Fuente no disponible' USING ERRCODE = '23503';
        END IF;
    END IF;
    INSERT INTO pacc.revision_techo (tenant_id,ejercicio_id,techo_id,revision,monto,sujeto)
    VALUES (NEW.tenant_id,NEW.ejercicio_id,NEW.techo_id,NEW.revision,NEW.monto,NEW.sujeto);
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION pacc.registrar_revision_techo() FROM PUBLIC;

CREATE FUNCTION pacc.conservar_techo() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Conserve las revisiones del techo' USING ERRCODE = '23514';
END $$;
CREATE TRIGGER validar BEFORE INSERT OR UPDATE ON pacc.techo
    FOR EACH ROW EXECUTE FUNCTION pacc.validar_techo();
CREATE TRIGGER historial AFTER INSERT OR UPDATE ON pacc.techo
    FOR EACH ROW EXECUTE FUNCTION pacc.registrar_revision_techo();
CREATE TRIGGER conservar BEFORE DELETE OR TRUNCATE ON pacc.techo
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_techo();
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.revision_techo
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_techo();

-- La consulta devuelve cero filas si el contexto no es válido. Un nivel obligatorio
-- ausente produce en cambio una fila sin importe. La consulta no reserva fondos.
CREATE FUNCTION pacc.techos_aplicables(
    institucion bigint, ejercicio bigint, divisa text, departamento bigint,
    proyecto bigint DEFAULT NULL, fuente bigint DEFAULT NULL
) RETURNS TABLE (nivel text, techo_id bigint, revision bigint, monto numeric,
                 disponible numeric, condicion text)
LANGUAGE sql STABLE SECURITY INVOKER AS $$
    WITH contexto AS (
        SELECT e.tenant_id, e.ejercicio_id, e.moneda
        FROM pacc.ejercicio e
        JOIN pacc.institucion i USING (tenant_id)
        JOIN pacc.organizacion d USING (tenant_id)
        WHERE i.activa AND e.tenant_id=$1 AND e.ejercicio_id=$2 AND e.moneda=$3
            AND d.nodo_id=$4 AND d.activa AND d.tipo='departamento'
            AND ($5 IS NULL OR EXISTS (SELECT FROM pacc.proyecto p WHERE p.tenant_id=$1
                AND p.ejercicio_id=$2 AND p.proyecto_id=$5 AND p.activo))
            AND ($6 IS NULL OR EXISTS (SELECT FROM pacc.fuente f WHERE f.tenant_id=$1
                AND f.ejercicio_id=$2 AND f.fuente_id=$6 AND f.activo))
    ), niveles(orden, nivel, departamento_id, proyecto_id, fuente_id) AS (
        VALUES (1,'INSTITUCIONAL',NULL::bigint,NULL::bigint,NULL::bigint),
               (2,'DEPARTAMENTAL',$4,NULL,NULL),
               (3,'PROYECTO',NULL,$5,NULL),
               (4,'PROYECTO',NULL,$5,$6)
    )
    SELECT n.nivel, t.techo_id, t.revision, t.monto, t.disponible,
        CASE WHEN t.techo_id IS NULL THEN 'TECHO_NO_CONFIGURADO'
             WHEN t.monto = 0 THEN 'CERO'
             WHEN t.disponible = 0 THEN 'AGOTADO'
             ELSE 'DISPONIBLE' END
    FROM contexto c CROSS JOIN niveles n
    LEFT JOIN pacc.techo t ON t.tenant_id=c.tenant_id AND t.ejercicio_id=c.ejercicio_id
        AND t.moneda=c.moneda AND t.nivel=n.nivel
        AND t.departamento_id IS NOT DISTINCT FROM n.departamento_id
        AND t.proyecto_id IS NOT DISTINCT FROM n.proyecto_id
        AND t.fuente_id IS NOT DISTINCT FROM n.fuente_id
    WHERE n.orden <= 2
       OR (n.orden=3 AND $5 IS NOT NULL AND ($6 IS NULL OR t.techo_id IS NOT NULL))
       OR (n.orden=4 AND $5 IS NOT NULL AND $6 IS NOT NULL)
    ORDER BY n.orden
$$;
REVOKE ALL ON FUNCTION pacc.techos_aplicables(bigint,bigint,text,bigint,bigint,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.techos_aplicables(bigint,bigint,text,bigint,bigint,bigint) TO pacc_app;

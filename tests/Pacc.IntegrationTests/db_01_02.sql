\set ON_ERROR_STOP on
BEGIN;
-- En una instalación vacía se permite el vaciado.
TRUNCATE pacc.organizacion;
\ir ../Fixtures/instituciones.sql
\ir ../Fixtures/organizacion.sql

-- Sin hijos ni referencias entrantes, ninguna FK puede impedir el borrado.
INSERT INTO pacc.organizacion (tenant_id, nodo_id, tipo, codigo, nombre, padre_id)
VALUES (101, 19, 'departamento', 'D3', 'Departamento sin hijos', 10);
UPDATE pacc.organizacion SET activa = false WHERE tenant_id = 101 AND nodo_id = 19;

DO $$
BEGIN
    -- Antes de crear la FK de requerimiento, para probar el disparador de sentencia.
    BEGIN
        TRUNCATE pacc.organizacion;
        RAISE EXCEPTION 'Se permitió vaciar el organigrama con historial';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    IF NOT EXISTS (
        SELECT FROM pacc.organizacion WHERE tenant_id = 101 AND nodo_id = 19 AND NOT activa
    ) THEN RAISE EXCEPTION 'TRUNCATE eliminó el departamento cerrado'; END IF;
    BEGIN
        DELETE FROM pacc.organizacion WHERE tenant_id = 101 AND nodo_id = 19;
        RAISE EXCEPTION 'Se borró un departamento histórico';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    IF NOT EXISTS (
        SELECT FROM pacc.organizacion WHERE tenant_id = 101 AND nodo_id = 19 AND NOT activa
    ) THEN RAISE EXCEPTION 'Se perdió el departamento cerrado'; END IF;
    BEGIN
        INSERT INTO pacc.organizacion (tenant_id, tipo, codigo, nombre, padre_id)
        VALUES (101, 'unidad', 'U2', 'Padre en B', 22);
        RAISE EXCEPTION 'Se aceptó un padre ajeno';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.organizacion (tenant_id, tipo, codigo, nombre, padre_id)
        VALUES (101, 'unidad', 'U2', 'Nivel incorrecto', 10);
        RAISE EXCEPTION 'Se omitió el departamento';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.organizacion SET activa = false WHERE tenant_id = 101 AND nodo_id = 13;
        RAISE EXCEPTION 'Se dejaron hijos activos';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.organizacion SET padre_id = 12 WHERE tenant_id = 101 AND nodo_id = 13;
        RAISE EXCEPTION 'Se reescribió el vínculo';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
END $$;

-- Doble del vínculo que persistirá DB-04-01.
CREATE TABLE pacc.requerimiento_prueba (
    tenant_id bigint NOT NULL,
    unidad_id bigint NOT NULL,
    tipo text NOT NULL DEFAULT 'unidad' CHECK (tipo = 'unidad'),
    FOREIGN KEY (tenant_id, unidad_id, tipo) REFERENCES pacc.organizacion (tenant_id, nodo_id, tipo)
);
INSERT INTO pacc.requerimiento_prueba (tenant_id, unidad_id) VALUES (101, 13);

UPDATE pacc.organizacion SET activa = false WHERE tenant_id = 101 AND padre_id = 13;
UPDATE pacc.organizacion SET activa = false WHERE tenant_id = 101 AND nodo_id = 13;
INSERT INTO pacc.organizacion (tenant_id, nodo_id, tipo, codigo, nombre, padre_id)
VALUES (101, 16, 'unidad', 'U1', 'Unidad A trasladada', 12);
INSERT INTO pacc.organizacion (tenant_id, nodo_id, tipo, codigo, nombre, padre_id) VALUES
    (101, 17, 'centro_costo', 'C1', 'Centro A', 16),
    (101, 18, 'area', 'AR1', 'Área responsable A', 16);

DO $$
BEGIN
    BEGIN
        INSERT INTO pacc.organizacion (tenant_id, tipo, codigo, nombre, padre_id)
        VALUES (101, 'area', 'AR2', 'Unidad inactiva', 13);
        RAISE EXCEPTION 'Se usó una unidad cerrada';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.organizacion (tenant_id, tipo, codigo, nombre, padre_id)
        VALUES (101, 'unidad', 'U1', 'Repetición', 12);
        RAISE EXCEPTION 'Se duplicó la versión vigente';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    IF NOT EXISTS (
        SELECT FROM pacc.requerimiento_prueba r JOIN pacc.organizacion u
          ON (r.tenant_id, r.unidad_id) = (u.tenant_id, u.nodo_id)
        WHERE NOT u.activa AND u.padre_id = 11
    ) OR NOT EXISTS (
        SELECT FROM pacc.organizacion WHERE tenant_id = 101 AND nodo_id = 16 AND codigo = 'U1' AND activa AND padre_id = 12
    ) THEN RAISE EXCEPTION 'Vínculo histórico o actual incorrecto'; END IF;
    IF EXISTS (
        VALUES (14, 'centro_costo', 'C1', 13, false), (15, 'area', 'AR1', 13, false),
               (17, 'centro_costo', 'C1', 16, true),  (18, 'area', 'AR1', 16, true)
        EXCEPT
        SELECT nodo_id, tipo, codigo, padre_id, activa FROM pacc.organizacion WHERE tenant_id = 101
    ) THEN RAISE EXCEPTION 'Se perdió el historial o el traslado de C1 y AR1'; END IF;
    IF NOT EXISTS (
        SELECT FROM pacc.organizacion WHERE tenant_id = 202 AND nodo_id = 23 AND tipo = 'unidad'
            AND codigo = 'U1' AND padre_id = 22 AND activa
    ) THEN RAISE EXCEPTION 'Cambió la unidad de B'; END IF;
END $$;
SELECT u.tenant_id, u.nodo_id, u.codigo, d.codigo AS departamento, u.activa
FROM pacc.organizacion u JOIN pacc.organizacion d
  ON (d.tenant_id, d.nodo_id) = (u.tenant_id, u.padre_id)
WHERE u.tipo = 'unidad' ORDER BY u.tenant_id, u.nodo_id;
ROLLBACK;

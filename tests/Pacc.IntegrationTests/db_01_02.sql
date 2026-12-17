\set ON_ERROR_STOP on
BEGIN;
\ir ../Fixtures/instituciones.sql
\ir ../Fixtures/organizacion.sql

-- Doble del vínculo que persistirá DB-04-01.
CREATE TABLE pacc.requerimiento_prueba (
    tenant_id bigint NOT NULL,
    unidad_id bigint NOT NULL,
    tipo text NOT NULL DEFAULT 'unidad' CHECK (tipo = 'unidad'),
    FOREIGN KEY (tenant_id, unidad_id, tipo) REFERENCES pacc.organizacion (tenant_id, nodo_id, tipo)
);
INSERT INTO pacc.requerimiento_prueba (tenant_id, unidad_id) VALUES (101, 13);

DO $$
BEGIN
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

UPDATE pacc.organizacion SET activa = false WHERE tenant_id = 101 AND padre_id = 13;
UPDATE pacc.organizacion SET activa = false WHERE tenant_id = 101 AND nodo_id = 13;
INSERT INTO pacc.organizacion (tenant_id, nodo_id, tipo, codigo, nombre, padre_id)
VALUES (101, 16, 'unidad', 'U1', 'Unidad A trasladada', 12);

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
        SELECT FROM pacc.organizacion WHERE tenant_id = 101 AND codigo = 'U1' AND activa AND padre_id = 12
    ) THEN RAISE EXCEPTION 'Vínculo histórico o actual incorrecto'; END IF;
END $$;
SELECT u.tenant_id, u.nodo_id, u.codigo, d.codigo AS departamento, u.activa
FROM pacc.organizacion u JOIN pacc.organizacion d
  ON (d.tenant_id, d.nodo_id) = (u.tenant_id, u.padre_id)
WHERE u.tipo = 'unidad' ORDER BY u.tenant_id, u.nodo_id;
ROLLBACK;

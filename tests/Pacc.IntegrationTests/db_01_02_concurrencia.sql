-- Base desechable y vacía con 001 y 002. Las dos sesiones usan el mismo entorno PG*.
\set ON_ERROR_STOP on
BEGIN;
\ir ../Fixtures/instituciones.sql
INSERT INTO pacc.organizacion (tenant_id, nodo_id, tipo, codigo, nombre)
VALUES (101, 10, 'direccion', 'DIR', 'Dirección A');
COMMIT;

-- A fija la instantánea antes de que B confirme un hijo.
BEGIN ISOLATION LEVEL REPEATABLE READ;
SELECT activa FROM pacc.organizacion WHERE tenant_id = 101 AND nodo_id = 10;
\! psql -X -U pacc_migration -v ON_ERROR_STOP=1 -c "INSERT INTO pacc.organizacion (tenant_id,nodo_id,tipo,codigo,nombre,padre_id) VALUES (101,11,'departamento','D1','Departamento A',10)"
DO $$
BEGIN
    BEGIN
        UPDATE pacc.organizacion SET activa = false WHERE tenant_id = 101 AND nodo_id = 10;
        RAISE EXCEPTION 'Se permitió cerrar el padre desde una instantánea anterior';
    EXCEPTION WHEN feature_not_supported THEN NULL;
    END;
END $$;
COMMIT;

-- Una instantánea nueva verifica también que la segunda conexión escribió realmente.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM pacc.organizacion p JOIN pacc.organizacion h
          ON (h.tenant_id, h.padre_id) = (p.tenant_id, p.nodo_id)
        WHERE p.tenant_id = 101 AND p.nodo_id = 10 AND h.nodo_id = 11 AND p.activa AND h.activa
    ) THEN RAISE EXCEPTION 'Falta el padre o el hijo vigente'; END IF;
    BEGIN
        UPDATE pacc.organizacion SET activa = false WHERE tenant_id = 101 AND nodo_id = 10;
        RAISE EXCEPTION 'Se permitió cerrar un padre con hijos vigentes';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
END $$;

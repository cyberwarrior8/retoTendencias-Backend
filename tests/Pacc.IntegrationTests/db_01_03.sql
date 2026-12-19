\set ON_ERROR_STOP on
-- Una conexión física real, sin SET ROLE ni privilegios de migración.
DO $$
BEGIN
    IF current_user <> 'pacc_app' OR EXISTS (SELECT FROM pacc.contexto)
       OR EXISTS (SELECT FROM pacc.organizacion) THEN
        RAISE EXCEPTION 'La sesión sin contexto debe estar vacía';
    END IF;
    BEGIN
        INSERT INTO pacc.organizacion (tenant_id, tipo, codigo, nombre)
        VALUES (101, 'direccion', 'X', 'Sin contexto');
        RAISE EXCEPTION 'Se permitió escribir sin contexto';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
END $$;

BEGIN;
SELECT pacc.fijar_contexto(101);
SELECT tenant_id, count(*) FROM pacc.organizacion GROUP BY tenant_id;
DO $$
BEGIN
    IF (SELECT count(*) FROM pacc.organizacion) <> 6
        OR EXISTS (SELECT FROM pacc.organizacion WHERE nodo_id = 23)
        OR (SELECT count(*) FROM pacc.organizacion WHERE codigo = 'U1') <> 1
        OR (SELECT count(*) FROM pacc.contexto) <> 1
        OR EXISTS (SELECT FROM pacc.ejercicio WHERE ejercicio_id = 2001)
        OR EXISTS (SELECT FROM pacc.configuracion WHERE tenant_id = 202) THEN
        RAISE EXCEPTION 'Lectura fuera de ámbito';
    END IF;
    IF to_regclass('pacc.revision_organizacion') IS NULL THEN
        UPDATE pacc.organizacion SET activa = false WHERE tenant_id = 202;
        IF FOUND THEN RAISE EXCEPTION 'Se modificó B desde A'; END IF;
    ELSE
        IF has_any_column_privilege('pacc.organizacion','INSERT, UPDATE') THEN
            RAISE EXCEPTION 'La cuenta funcional conserva acceso directo a la organización';
        END IF;
        BEGIN
            UPDATE pacc.organizacion SET activa = false WHERE tenant_id = 101;
            RAISE EXCEPTION 'Se permitió un cierre directo tras 012';
        EXCEPTION WHEN insufficient_privilege THEN NULL;
        END;
        BEGIN
            PERFORM pacc.gestionar_nodo(202,'ensayo',23,1,NULL,NULL,NULL,NULL,NULL,true);
            RAISE EXCEPTION 'Se modificó B desde A';
        EXCEPTION WHEN insufficient_privilege THEN NULL;
        END;
    END IF;
    BEGIN
        PERFORM pacc.fijar_contexto(202);
        RAISE EXCEPTION 'Cambio de ámbito en la misma transacción';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.organizacion (tenant_id, tipo, codigo, nombre)
        VALUES (202, 'direccion', 'X', 'Ajena');
        RAISE EXCEPTION 'Alta en B desde A';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        IF to_regclass('pacc.revision_organizacion') IS NULL THEN
            INSERT INTO pacc.organizacion (tenant_id, tipo, codigo, nombre, padre_id)
            VALUES (101, 'unidad', 'X', 'Padre ajeno', 22);
        ELSE
            PERFORM pacc.gestionar_nodo(101,'ensayo',NULL,NULL,'unidad','X','Padre ajeno',22,NULL,false);
        END IF;
        RAISE EXCEPTION 'Se vinculó A con B';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.configuracion SET vigente = false WHERE tenant_id = 101;
        INSERT INTO pacc.configuracion (tenant_id, revision, ejercicio_id) VALUES (101, 2, 2001);
        RAISE EXCEPTION 'Se permitió usar un ejercicio ajeno';
    EXCEPTION
        WHEN foreign_key_violation THEN NULL;
        WHEN insufficient_privilege THEN
            IF to_regclass('pacc.evento_auditoria') IS NULL THEN RAISE; END IF;
    END;
    IF NOT EXISTS (SELECT FROM pacc.contexto WHERE tenant_id = 101 AND revision = 1)
        THEN RAISE EXCEPTION 'Se perdió la revisión de A'; END IF;
END $$;
COMMIT;

DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.institucion) THEN RAISE EXCEPTION 'Quedó contexto tras COMMIT'; END IF;
END $$;
BEGIN;
SELECT pacc.fijar_contexto(202);
SELECT tenant_id, count(*) FROM pacc.organizacion GROUP BY tenant_id;
DO $$
BEGIN
    IF (SELECT count(*) FROM pacc.organizacion) <> 3
        OR (SELECT count(*) FROM pacc.organizacion WHERE tenant_id = 202 AND activa) <> 3
        OR NOT EXISTS (SELECT FROM pacc.contexto WHERE tenant_id = 202 AND revision = 1)
        OR EXISTS (SELECT FROM pacc.organizacion WHERE tenant_id = 101)
        THEN RAISE EXCEPTION 'B cambió o pudo leer A'; END IF;
END $$;
DO $$
BEGIN
    IF to_regclass('pacc.revision_organizacion') IS NULL THEN
        INSERT INTO pacc.organizacion (tenant_id, tipo, codigo, nombre, padre_id)
        VALUES (202, 'unidad', 'U2', 'Propia', 22);
    ELSE
        PERFORM set_config('pacc.ip','127.0.0.1',true),set_config('pacc.correlacion','ensayo',true);
        PERFORM pacc.gestionar_nodo(202,'ensayo',NULL,NULL,'unidad','U2','Propia',22,NULL,false);
    END IF;
END $$;
ROLLBACK;

DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.organizacion) THEN RAISE EXCEPTION 'Quedó contexto tras ROLLBACK'; END IF;
    BEGIN
        PERFORM pacc.fijar_contexto(303);
        RAISE EXCEPTION 'Se aceptó institución inactiva';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        PERFORM pacc.fijar_contexto(999);
        RAISE EXCEPTION 'Se aceptó institución inexistente';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
END $$;
BEGIN;
SELECT pacc.fijar_contexto(202);
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.organizacion WHERE codigo = 'U2') THEN
        RAISE EXCEPTION 'Persistió el alta revertida';
    END IF;
END $$;
COMMIT;

-- Desde 010 las revisiones solo se sustituyen por la función con auditoría.
BEGIN;
SELECT pacc.fijar_contexto(101);
SELECT to_regclass('pacc.evento_auditoria') IS NOT NULL AS con_auditoria \gset
\if :con_auditoria
DO $$
BEGIN
    IF has_any_column_privilege('pacc.configuracion','INSERT, UPDATE') THEN
        RAISE EXCEPTION 'La cuenta funcional conserva acceso directo a la configuración';
    END IF;
    PERFORM set_config('pacc.ip','127.0.0.1',true), set_config('pacc.correlacion','db-01-03',true);
    PERFORM pacc.gestionar_institucion('edicion',101,'ensayo',1,
        '{"codigo":"A","dominio":"a.example.invalid","nombre":"Institución A","anio":2026,
          "moneda":"DOP","parametros":{"modo":"nuevo"}}',NULL);
END $$;
\else
UPDATE pacc.configuracion SET vigente = false WHERE tenant_id = 101 AND revision = 1;
INSERT INTO pacc.configuracion (tenant_id, revision, ejercicio_id, parametros)
VALUES (101, 2, 1001, '{"modo":"nuevo"}');
\endif
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pacc.contexto WHERE tenant_id = 101 AND revision = 2)
        OR NOT EXISTS (SELECT FROM pacc.configuracion WHERE tenant_id = 101 AND revision = 1
                       AND NOT vigente AND parametros = '{}' AND moneda_ejercicio = 'DOP') THEN
        RAISE EXCEPTION 'No se conservó la configuración anterior';
    END IF;
    BEGIN
        UPDATE pacc.configuracion SET vigente = false WHERE tenant_id = 101 AND revision = 2;
        UPDATE pacc.configuracion SET vigente = true WHERE tenant_id = 101 AND revision = 1;
        RAISE EXCEPTION 'Se reabrió una revisión histórica';
    EXCEPTION
        WHEN check_violation THEN NULL;
        WHEN insufficient_privilege THEN
            IF to_regclass('pacc.evento_auditoria') IS NULL THEN RAISE; END IF;
    END;
END $$;
ROLLBACK;

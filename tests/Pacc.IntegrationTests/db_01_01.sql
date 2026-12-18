\set ON_ERROR_STOP on
BEGIN;
\ir ../Fixtures/instituciones.sql

DO $$
BEGIN
    IF (SELECT count(*) FROM pacc.contexto WHERE anio = 2026) <> 2 THEN
        RAISE EXCEPTION 'Se esperaban dos instituciones en 2026';
    END IF;
    BEGIN
        UPDATE pacc.institucion SET dominio = 'a.example.invalid' WHERE tenant_id = 202;
        RAISE EXCEPTION 'Dominio duplicado aceptado';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.institucion SET dominio = 'http://A' WHERE tenant_id = 202;
        RAISE EXCEPTION 'Dominio no canónico aceptado';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.configuracion SET vigente = false WHERE tenant_id = 101;
        INSERT INTO pacc.configuracion (tenant_id, revision, ejercicio_id) VALUES (101, 2, 2001);
        RAISE EXCEPTION 'Configuración cruzada aceptada';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.ejercicio (tenant_id, anio, moneda) VALUES (101, 2026, 'USD');
        RAISE EXCEPTION 'Año duplicado en A';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.configuracion (tenant_id, revision, ejercicio_id) VALUES (101, 2, 1001);
        RAISE EXCEPTION 'Dos configuraciones vigentes';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
END $$;

INSERT INTO pacc.ejercicio (tenant_id, ejercicio_id, anio, moneda) VALUES (101, 1002, 2027, 'USD');
DO $$
BEGIN
    BEGIN
        UPDATE pacc.configuracion SET vigente = false, logo_ref = 'otro'
        WHERE tenant_id = 101 AND revision = 1;
        RAISE EXCEPTION 'Se editó la configuración durante el cierre';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
END $$;

UPDATE pacc.configuracion SET vigente = false WHERE tenant_id = 101 AND revision = 1;
INSERT INTO pacc.configuracion (tenant_id, revision, ejercicio_id, parametros, logo_ref)
VALUES (101, 2, 1002, '{"modo":"nuevo"}', 'logo-2');
UPDATE pacc.institucion SET activa = false WHERE tenant_id = 202;

-- Regresión de la revisión del PR #3. Se intenta reescribir la revisión 1 y su ejercicio.
DO $$
BEGIN
    BEGIN
        UPDATE pacc.configuracion SET parametros = '{"modo":"alterado"}'
        WHERE tenant_id = 101 AND revision = 1;
        RAISE EXCEPTION 'Se modificaron parámetros históricos';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.configuracion SET ejercicio_id = 1002 WHERE tenant_id = 101 AND revision = 1;
        RAISE EXCEPTION 'Se reasignó una revisión histórica';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        DELETE FROM pacc.configuracion WHERE tenant_id = 101 AND revision = 1;
        RAISE EXCEPTION 'Se eliminó una revisión histórica';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.configuracion SET vigente = false WHERE tenant_id = 101 AND revision = 2;
        UPDATE pacc.configuracion SET vigente = true WHERE tenant_id = 101 AND revision = 1;
        RAISE EXCEPTION 'Se reabrió la revisión 1';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.ejercicio SET moneda = 'USD' WHERE tenant_id = 101 AND ejercicio_id = 1001;
        RAISE EXCEPTION 'Se modificó la moneda histórica';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.ejercicio SET anio = 2025 WHERE tenant_id = 101 AND ejercicio_id = 1001;
        RAISE EXCEPTION 'Se modificó el año histórico';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;

    IF (SELECT count(*) FROM pacc.contexto) <> 1
        OR NOT EXISTS (SELECT FROM pacc.contexto WHERE tenant_id = 101 AND revision = 2 AND anio = 2027 AND moneda = 'USD')
        OR EXISTS (SELECT FROM pacc.contexto WHERE dominio = 'b.example.invalid')
        OR NOT EXISTS (
            SELECT FROM pacc.configuracion JOIN pacc.ejercicio USING (tenant_id, ejercicio_id)
            WHERE tenant_id = 101 AND revision = 1 AND NOT vigente AND ejercicio_id = 1001
              AND parametros = '{}' AND logo_ref IS NULL AND anio = 2026 AND moneda = 'DOP'
              AND anio_ejercicio = anio AND moneda_ejercicio = moneda
        ) THEN RAISE EXCEPTION 'Contexto o historial incorrecto'; END IF;
END $$;
TABLE pacc.contexto;
ROLLBACK;

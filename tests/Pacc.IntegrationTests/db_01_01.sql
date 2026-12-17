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
        UPDATE pacc.configuracion SET ejercicio_id = 2001 WHERE tenant_id = 101;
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
UPDATE pacc.configuracion SET vigente = false WHERE tenant_id = 101;
INSERT INTO pacc.configuracion (tenant_id, revision, ejercicio_id) VALUES (101, 2, 1002);
UPDATE pacc.institucion SET activa = false WHERE tenant_id = 202;

DO $$
BEGIN
    IF (SELECT count(*) FROM pacc.contexto) <> 1
        OR NOT EXISTS (SELECT FROM pacc.contexto WHERE tenant_id = 101 AND anio = 2027 AND moneda = 'USD')
        OR EXISTS (SELECT FROM pacc.contexto WHERE dominio = 'b.example.invalid')
        OR NOT EXISTS (
            SELECT FROM pacc.configuracion JOIN pacc.ejercicio USING (tenant_id, ejercicio_id)
            WHERE tenant_id = 101 AND revision = 1 AND NOT vigente AND anio = 2026 AND moneda = 'DOP'
        ) THEN RAISE EXCEPTION 'Contexto o historial incorrecto'; END IF;
END $$;
TABLE pacc.contexto;
ROLLBACK;

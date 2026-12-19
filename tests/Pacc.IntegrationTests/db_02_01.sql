\set ON_ERROR_STOP on
BEGIN;
\ir ../Fixtures/catalogo.sql
INSERT INTO pacc.insumo VALUES
(101,'INS-0001',2,'Resma de papel',NULL,'14111507','211101','RES',13.10,'INACTIVO','2027-03-01');
DO $$
BEGIN
    BEGIN
        INSERT INTO pacc.insumo VALUES
        (101,'INS-0002',1,E'\t\t\t',NULL,'14111507','211101','RES',1,'ACTIVO','2027-01-01');
        RAISE EXCEPTION 'Nombre en blanco';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.insumo VALUES
        (101,'INS-0002',1,'Otro',NULL,'14111507','211101','UND',1,'ACTIVO','2027-01-01');
        RAISE EXCEPTION 'Unidad de B aceptada en A';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.insumo VALUES
        (101,'INS-0002',1,'Otro',NULL,NULL,'211101','RES',1,'ACTIVO','2027-01-01');
        RAISE EXCEPTION 'Falta UNSPSC';
    EXCEPTION WHEN not_null_violation THEN NULL;
    END;
END $$;
SET LOCAL ROLE pacc_app;
SELECT pacc.fijar_contexto(101);
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.catalogo_en('2026-12-31'))
        OR (SELECT count(*) FROM pacc.catalogo_en('2027-02-01')) <> 1
        OR NOT EXISTS (SELECT FROM pacc.catalogo_en('2027-02-01') WHERE tenant_id=101
            AND codigo_unidad='RES' AND codigo_auxiliar='211101' AND codigo_unspsc='14111507')
        OR EXISTS (SELECT FROM pacc.catalogo_en('2027-03-01')) THEN
        RAISE EXCEPTION 'Vigencia o ámbito incorrectos';
    END IF;
    IF NOT EXISTS (SELECT FROM pacc.insumo WHERE codigo_insumo='INS-0001'
        AND revision=1 AND precio_referencia=12.50) THEN
        RAISE EXCEPTION 'Se perdió la versión histórica';
    END IF;
END $$;
ROLLBACK;

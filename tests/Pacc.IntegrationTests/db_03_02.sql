\set ON_ERROR_STOP on
BEGIN;
\ir ../Fixtures/clasificadores.sql
\ir ../Fixtures/techos.sql

-- Simular el saldo de un departamento agotado. La aplicación no puede editarlo.
UPDATE pacc.techo SET reservado=300.00 WHERE tenant_id=202 AND departamento_id=22;
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pacc.techos_aplicables(202,2001,'DOP',22)
                   WHERE condicion='AGOTADO' AND monto=300 AND disponible=0) THEN
        RAISE EXCEPTION 'No se distingue un techo agotado';
    END IF;
    BEGIN
        UPDATE pacc.techo SET monto=299.99,revision=2 WHERE tenant_id=202 AND departamento_id=22;
        RAISE EXCEPTION 'Se permitió bajar del saldo reservado';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        DELETE FROM pacc.revision_techo;
        RAISE EXCEPTION 'Se eliminó el historial';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
END $$;

SET LOCAL ROLE pacc_app;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.techo) OR EXISTS (SELECT FROM pacc.revision_techo)
        OR EXISTS (SELECT FROM pacc.techos_aplicables(101,1001,'DOP',11)) THEN
        RAISE EXCEPTION 'Lectura sin institución';
    END IF;
END $$;
SELECT pacc.fijar_contexto(101);
SET LOCAL pacc.ip='127.0.0.1';
SET LOCAL pacc.correlacion='db-03-02';
SET LOCAL pacc.sujeto='presupuesto-a';
SELECT proyecto_id AS proyecto FROM pacc.proyecto WHERE ejercicio_id=1001 AND codigo='PR-01' \gset
SELECT * FROM pacc.techos_aplicables(101,1001,'DOP',11,:proyecto);

DO $$
DECLARE
    proyecto bigint := (SELECT proyecto_id FROM pacc.proyecto WHERE ejercicio_id=1001 AND codigo='PR-01');
    fuente bigint := (SELECT fuente_id FROM pacc.fuente WHERE ejercicio_id=1001 AND codigo='FR-01');
    otro bigint := (SELECT proyecto_id FROM pacc.proyecto WHERE ejercicio_id=1002 AND codigo='PR-01');
    dep bigint;
BEGIN
    IF EXISTS (SELECT FROM pacc.techos_aplicables(202,2001,'DOP',22))
        OR EXISTS (SELECT FROM pacc.techo WHERE tenant_id=202)
        OR EXISTS (SELECT FROM pacc.revision_techo WHERE tenant_id=202)
        OR EXISTS (SELECT FROM pacc.techos_aplicables(101,1001,'USD',11))
        OR EXISTS (SELECT FROM pacc.techos_aplicables(101,1001,'DOP',22))
        OR EXISTS (SELECT FROM pacc.techos_aplicables(101,1001,'DOP',11,otro)) THEN
        RAISE EXCEPTION 'Contexto incorrecto';
    END IF;

    IF (SELECT count(*) FROM pacc.techos_aplicables(101,1001,'DOP',11,proyecto)) <> 3
       OR (SELECT count(*) FROM pacc.techos_aplicables(101,1001,'DOP',11,proyecto)
           WHERE 75 > disponible) <> 1
       OR NOT EXISTS (SELECT FROM pacc.techos_aplicables(101,1001,'DOP',11,proyecto)
                      WHERE nivel='PROYECTO' AND disponible=60)
       OR EXISTS (SELECT FROM pacc.techo WHERE reservado<>0) THEN
        RAISE EXCEPTION 'ESC-018: nivel restrictivo incorrecto';
    END IF;
    IF NOT EXISTS (SELECT FROM pacc.techos_aplicables(101,1001,'DOP',12)
                   WHERE condicion='CERO' AND monto=0 AND disponible=0)
       OR (SELECT count(*) FROM pacc.techos_aplicables(101,1002,'DOP',11)
           WHERE condicion='TECHO_NO_CONFIGURADO' AND monto IS NULL AND disponible IS NULL) <> 2
       OR NOT EXISTS (SELECT FROM pacc.techos_aplicables(101,1001,'DOP',11,proyecto,fuente)
                      WHERE nivel='PROYECTO' AND condicion='TECHO_NO_CONFIGURADO') THEN
        RAISE EXCEPTION 'ESC-019: techo ausente o de importe cero confundido';
    END IF;

    INSERT INTO pacc.techo (tenant_id,ejercicio_id,moneda,nivel,proyecto_id,fuente_id,monto,sujeto)
    VALUES (101,1001,'DOP','PROYECTO',proyecto,fuente,120,'presupuesto-a');
    IF (SELECT count(*) FROM pacc.techos_aplicables(101,1001,'DOP',11,proyecto,fuente)) <> 4
       OR (SELECT min(disponible) FROM pacc.techos_aplicables(101,1001,'DOP',11,proyecto,fuente)) <> 60
       THEN RAISE EXCEPTION 'Se omitió el límite del proyecto'; END IF;

    BEGIN
        INSERT INTO pacc.techo (tenant_id,ejercicio_id,moneda,nivel,monto,sujeto)
        VALUES (101,1001,'DOP','INSTITUCIONAL',1,'duplicado');
        RAISE EXCEPTION 'Se duplicó el techo institucional';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.techo (tenant_id,ejercicio_id,moneda,nivel,proyecto_id,monto,sujeto)
        VALUES (101,1001,'DOP','PROYECTO',otro,1,'otro ejercicio');
        RAISE EXCEPTION 'Se usó otro ejercicio';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    FOREACH dep IN ARRAY ARRAY[13,22] LOOP
        BEGIN
            INSERT INTO pacc.techo (tenant_id,ejercicio_id,moneda,nivel,departamento_id,monto,sujeto)
            VALUES (101,1001,'DOP','DEPARTAMENTAL',dep,1,'departamento incorrecto');
            RAISE EXCEPTION 'Se usó una unidad o un departamento ajeno';
        EXCEPTION WHEN foreign_key_violation THEN NULL;
        END;
    END LOOP;
    BEGIN
        INSERT INTO pacc.techo (tenant_id,ejercicio_id,moneda,nivel,monto,sujeto)
        VALUES (101,1001,'USD','INSTITUCIONAL',1,'otra moneda');
        RAISE EXCEPTION 'Se mezclaron monedas';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.techo (tenant_id,ejercicio_id,moneda,nivel,monto,sujeto)
        VALUES (101,1002,'DOP','INSTITUCIONAL',10.005,'exceso');
        RAISE EXCEPTION 'Se redondeó una entrada fuera de escala';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.techo SET reservado=10 WHERE departamento_id=11;
        RAISE EXCEPTION 'La aplicación pudo alterar el saldo directamente';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;

    UPDATE pacc.techo SET monto=210.25, revision=2, sujeto='responsable-a' WHERE departamento_id=11;
    BEGIN
        UPDATE pacc.techo SET monto=220,revision=2 WHERE departamento_id=11;
        RAISE EXCEPTION 'Se aceptó la revisión duplicada';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    IF (SELECT count(*) FROM pacc.revision_techo r JOIN pacc.techo t USING (tenant_id,ejercicio_id,techo_id)
        WHERE t.departamento_id=11 AND (r.revision,r.monto,r.sujeto) IN
              ((1,200,'presupuesto-a'),(2,210.25,'responsable-a'))) <> 2 THEN
        RAISE EXCEPTION 'Se perdió la revisión anterior';
    END IF;
END $$;
ROLLBACK;

\set ON_ERROR_STOP on
-- Base desechable con 001–005 y aislamiento.sql. El DBA carga la muestra y cambia de rol.
BEGIN;
\ir ../Fixtures/clasificadores.sql
SELECT set_config('prueba.proyecto_b', proyecto_id::text, true)
FROM pacc.proyecto WHERE tenant_id=202 AND ejercicio_id=2001;
SET LOCAL ROLE pacc_app;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.proyecto) OR EXISTS (SELECT FROM pacc.detalle_clasificacion)
        OR EXISTS (SELECT FROM pacc.correspondencia_ccp) THEN
        RAISE EXCEPTION 'Lectura sin contexto';
    END IF;
END $$;
SELECT pacc.fijar_contexto(101);
SET LOCAL pacc.ip='127.0.0.1';
SET LOCAL pacc.correlacion='db-03-01';
SET LOCAL pacc.sujeto='presupuesto-a';

DO $$
DECLARE
    c pacc.clasificacion_presupuestaria;
    ajeno bigint;
BEGIN
    IF (SELECT count(*) FROM pacc.detalle_clasificacion) <> 2
       OR EXISTS (SELECT FROM pacc.detalle_clasificacion WHERE tenant_id <> 101)
       OR NOT EXISTS (
           SELECT FROM pacc.detalle_clasificacion WHERE tenant_id=101 AND ejercicio_id=1001
           AND partida='P.01' AND codigo_auxiliar='211101' AND programa='01'
           AND subprograma='02' AND actividad='03' AND proyecto='PR-01' AND fondo='F-01'
           AND fuente='FR-01' AND financiador='FI-01' AND vigente
       ) THEN RAISE EXCEPTION 'Combinación incompleta o de otra institución'; END IF;

    IF (SELECT count(*) FROM pacc.correspondencia_ccp) <> 4
       OR (SELECT count(*) FROM pacc.correspondencia_ccp
           WHERE ejercicio_id=1001 AND codigo_ccp='2.1.1.1.01' AND descripcion_ccp='Ejemplo CCP'
           AND (cuenta_contable,descripcion_contable) IN (('01-01','Cuenta uno'),('01-02','Cuenta dos'))) <> 2
       OR EXISTS (SELECT FROM pacc.correspondencia_ccp JOIN pacc.detalle_clasificacion
           USING (tenant_id,ejercicio_id) WHERE codigo_ccp=codigo_auxiliar)
       THEN RAISE EXCEPTION 'Pares CCP alterados o auxiliar inferido'; END IF;

    BEGIN
        INSERT INTO pacc.correspondencia_ccp
            (tenant_id,ejercicio_id,codigo_ccp,descripcion_ccp,cuenta_contable,descripcion_contable)
        VALUES (101,1001,'2.1.1.1.01','Otro','01-02','Otro');
        RAISE EXCEPTION 'Se duplicó el par CCP';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.fuente (tenant_id,ejercicio_id,codigo,nombre)
        VALUES (202,2001,'OTRA','Ajena');
        RAISE EXCEPTION 'Escritura fuera de la institución';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;

    SELECT * INTO STRICT c FROM pacc.clasificacion_presupuestaria WHERE ejercicio_id=1001;
    FOR ajeno IN SELECT proyecto_id FROM pacc.proyecto WHERE ejercicio_id=1002
                 UNION ALL SELECT current_setting('prueba.proyecto_b')::bigint LOOP
        BEGIN
            INSERT INTO pacc.clasificacion_presupuestaria
                (tenant_id,ejercicio_id,partida_id,codigo_auxiliar,actividad_id,proyecto_id,
                 fondo_id,fuente_id,financiador_id)
            VALUES (101,1001,c.partida_id,'211101',c.actividad_id,ajeno,
                    c.fondo_id,c.fuente_id,c.financiador_id);
            RAISE EXCEPTION 'Se aceptó un proyecto de otro ejercicio o institución';
        EXCEPTION WHEN foreign_key_violation THEN NULL;
        END;
    END LOOP;
    BEGIN
        INSERT INTO pacc.clasificacion_presupuestaria
            (tenant_id,ejercicio_id,partida_id,codigo_auxiliar,actividad_id,fondo_id,fuente_id,financiador_id)
        VALUES (101,1001,c.partida_id,'EXCLUSIVO-B',c.actividad_id,c.fondo_id,c.fuente_id,c.financiador_id);
        RAISE EXCEPTION 'Se aceptó un auxiliar de otra institución';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;

    INSERT INTO pacc.clasificacion_presupuestaria
        (tenant_id,ejercicio_id,partida_id,codigo_auxiliar,actividad_id,fondo_id,fuente_id,financiador_id)
    VALUES (101,1001,c.partida_id,'211101',c.actividad_id,c.fondo_id,c.fuente_id,c.financiador_id);
    UPDATE pacc.proyecto SET activo=false WHERE ejercicio_id=1001 AND proyecto_id=c.proyecto_id;
    BEGIN
        UPDATE pacc.proyecto SET activo=true WHERE ejercicio_id=1001 AND proyecto_id=c.proyecto_id;
        RAISE EXCEPTION 'Se reabrió un proyecto cerrado';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    INSERT INTO pacc.proyecto (tenant_id,ejercicio_id,codigo,nombre)
    VALUES (101,1001,'PR-01','Nueva versión');
    IF NOT EXISTS (SELECT FROM pacc.detalle_clasificacion WHERE clasificacion_id=c.clasificacion_id
                   AND proyecto='PR-01' AND NOT vigente)
       OR NOT EXISTS (SELECT FROM pacc.detalle_clasificacion WHERE ejercicio_id=1001
                      AND proyecto IS NULL AND vigente)
       OR NOT EXISTS (SELECT FROM pacc.proyecto WHERE proyecto_id=c.proyecto_id
                      AND nombre='Laboratorio' AND NOT activo)
       THEN RAISE EXCEPTION 'Se alteró el historial o la clasificación sin proyecto'; END IF;
    UPDATE pacc.clasificacion_presupuestaria SET activo=false WHERE clasificacion_id=c.clasificacion_id;
    BEGIN
        INSERT INTO pacc.clasificacion_presupuestaria
            (tenant_id,ejercicio_id,partida_id,codigo_auxiliar,actividad_id,proyecto_id,
             fondo_id,fuente_id,financiador_id)
        VALUES (101,1001,c.partida_id,'211101',c.actividad_id,c.proyecto_id,
                c.fondo_id,c.fuente_id,c.financiador_id);
        RAISE EXCEPTION 'Se reutilizó el proyecto cerrado';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
END $$;
SELECT * FROM pacc.detalle_clasificacion ORDER BY ejercicio_id,clasificacion_id;
RESET ROLE;
DO $$
BEGIN
    IF (SELECT count(*) FROM pacc.detalle_clasificacion WHERE tenant_id=202 AND vigente) <> 1
       OR (SELECT count(*) FROM pacc.fuente WHERE tenant_id=202) <> 1
       THEN RAISE EXCEPTION 'Se alteró B'; END IF;
END $$;
ROLLBACK;

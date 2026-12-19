-- 001–006, 008, 009 y aislamiento.sql en una base desechable.
\set ON_ERROR_STOP on
BEGIN;
\ir ../Fixtures/clasificadores.sql
\ir ../Fixtures/techos.sql
\ir ../Fixtures/reservas_requerimientos.sql
-- Tras 025 la reserva es privada. El propietario prueba 009 y la aplicación comprueba RLS.
SET LOCAL ROLE pacc_migration;
DO $$
BEGIN
    BEGIN
        PERFORM pacc.reservar_presupuesto(101,1001,'DOP',11,NULL,NULL,'REQ-1',2,60,'op-1','a');
        RAISE EXCEPTION 'Se reservó sin contexto';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
END $$;
SET LOCAL ROLE pacc_app;
SELECT pacc.fijar_contexto(101);
SET LOCAL ROLE pacc_migration;
SET LOCAL pacc.ip='127.0.0.1';
SET LOCAL pacc.correlacion='db-03-03';
SET LOCAL pacc.sujeto='presupuesto-a';
DO $$
DECLARE
    proyecto bigint;
    fuente bigint;
    cargo uuid;
    nivel_fallido text;
    valor numeric;
BEGIN
    SELECT proyecto_id INTO STRICT proyecto FROM pacc.proyecto WHERE ejercicio_id=1001;
    SELECT fuente_id INTO STRICT fuente FROM pacc.fuente WHERE ejercicio_id=1001;
    BEGIN
        PERFORM pacc.reservar_presupuesto(202,2001,'DOP',22,NULL,NULL,'REQ-1',2,60,'op-1','b');
        RAISE EXCEPTION 'Se reservó en otra institución';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        PERFORM pacc.reservar_presupuesto(101,1001,'USD',11,NULL,NULL,'REQ-1',2,60,'op-1','a');
        RAISE EXCEPTION 'Se mezclaron monedas';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    FOREACH valor IN ARRAY ARRAY[NULL,0,-1,0.001,10000000000000000,'NaN'::numeric,'Infinity'] LOOP
        BEGIN
            PERFORM pacc.reservar_presupuesto(101,1001,'DOP',11,NULL,NULL,'REQ-1',2,valor,'op-1','a');
            RAISE EXCEPTION 'Se aceptó un importe inválido';
        EXCEPTION WHEN numeric_value_out_of_range THEN NULL;
        END;
    END LOOP;
    BEGIN
        PERFORM pacc.reservar_presupuesto(101,1002,'DOP',11,NULL,NULL,'REQ-3',2,60,'op-1','a');
        RAISE EXCEPTION 'Se omitió un techo obligatorio';
    EXCEPTION WHEN SQLSTATE 'P9002' THEN NULL;
    END;
    BEGIN
        PERFORM pacc.reservar_presupuesto(101,1001,'DOP',11,proyecto,fuente,'REQ-1',2,60,'op-1','a');
        RAISE EXCEPTION 'Se omitió el techo específico por fuente';
    EXCEPTION WHEN SQLSTATE 'P9002' THEN NULL;
    END;
    BEGIN
        PERFORM pacc.reservar_presupuesto(101,1001,'DOP',12,NULL,NULL,'REQ-1',2,1,'op-1','a');
        RAISE EXCEPTION 'Se aceptó un techo cero';
    EXCEPTION WHEN SQLSTATE 'P9001' THEN NULL;
    END;
    BEGIN
        PERFORM pacc.reservar_presupuesto(101,1001,'DOP',11,proyecto,NULL,'REQ-1',2,75,'op-1','a');
        RAISE EXCEPTION 'Se omitió el techo restrictivo';
    EXCEPTION WHEN SQLSTATE 'P9001' THEN
        GET STACKED DIAGNOSTICS nivel_fallido = PG_EXCEPTION_DETAIL;
        IF nivel_fallido IS DISTINCT FROM 'PROYECTO' THEN RAISE; END IF;
    END;
    BEGIN
        PERFORM pacc.reservar_presupuesto(101,1001,'DOP',11,proyecto,NULL,'REQ-1',2,60,'op-1','a');
        IF (SELECT count(*) FROM pacc.movimiento_presupuestario WHERE importe=-60) <> 3
            OR (SELECT count(*) FROM pacc.techo WHERE reservado=60) <> 3 THEN
            RAISE EXCEPTION 'No se aplicaron los tres cargos antes del fallo';
        END IF;
        RAISE EXCEPTION 'Fallo controlado antes de confirmar' USING ERRCODE='P9099';
    EXCEPTION WHEN SQLSTATE 'P9099' THEN NULL;
    END;
    IF EXISTS (SELECT FROM pacc.operacion_presupuestaria)
        OR EXISTS (SELECT FROM pacc.movimiento_presupuestario)
        OR EXISTS (SELECT FROM pacc.techo WHERE reservado <> 0) THEN
        RAISE EXCEPTION 'Persistieron cambios tras un rechazo o una reversión';
    END IF;
    RAISE NOTICE 'Fallo controlado tras tres cargos de -60.00. Reversión completa, 0 reservas y 0 movimientos.';

    INSERT INTO pacc.techo (tenant_id,ejercicio_id,moneda,nivel,proyecto_id,fuente_id,monto,sujeto)
    VALUES (101,1001,'DOP','PROYECTO',proyecto,fuente,80,'a');
    cargo := pacc.reservar_presupuesto(101,1001,'DOP',11,proyecto,fuente,'REQ-1',2,60,'op-1','a');
    IF pacc.reservar_presupuesto(101,1001,'DOP',11,proyecto,fuente,'REQ-1',2,60.00,'op-1','a')
        IS DISTINCT FROM cargo THEN
        RAISE EXCEPTION 'El reintento cambió el resultado';
    END IF;
    BEGIN
        PERFORM pacc.reservar_presupuesto(101,1001,'DOP',11,proyecto,fuente,'REQ-1',2,61,'op-1','a');
        RAISE EXCEPTION 'Referencia usada con distinto contenido';
    EXCEPTION WHEN SQLSTATE 'P9003' THEN NULL;
    END;
    BEGIN
        PERFORM pacc.reservar_presupuesto(101,1001,'DOP',11,proyecto,fuente,'REQ-1',3,60,'op-2','a');
        RAISE EXCEPTION 'Segunda reserva del mismo requerimiento';
    EXCEPTION WHEN SQLSTATE 'P9004' THEN NULL;
    END;
    IF (SELECT count(*) FROM pacc.operacion_presupuestaria) <> 1
        OR (SELECT count(*) FROM pacc.movimiento_presupuestario) <> 4
        OR (SELECT count(*) FROM pacc.movimiento_presupuestario m
            JOIN pacc.operacion_presupuestaria o USING (tenant_id,ejercicio_id,operacion_id)
            JOIN pacc.techo t USING (tenant_id,ejercicio_id,techo_id)
            WHERE o.operacion_id=cargo AND o.requerimiento_id='REQ-1' AND o.revision_requerimiento=2
                AND t.reservado=60 AND m.tipo='RESERVA' AND m.importe=-60
                AND m.revision_techo=t.revision AND m.saldo_resultante=t.disponible) <> 4
        OR NOT EXISTS (SELECT FROM pacc.techo WHERE proyecto_id=proyecto AND fuente_id IS NULL AND disponible=0)
        OR NOT EXISTS (SELECT FROM pacc.techo WHERE proyecto_id=proyecto AND fuente_id=fuente AND disponible=20) THEN
        RAISE EXCEPTION 'Saldos, revisión o movimientos incorrectos';
    END IF;
END $$;
SET LOCAL ROLE pacc_app;
DO $$
BEGIN
    BEGIN
        UPDATE pacc.movimiento_presupuestario SET importe=10;
        RAISE EXCEPTION 'La aplicación alteró el movimiento';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    BEGIN
        DELETE FROM pacc.operacion_presupuestaria;
        RAISE EXCEPTION 'La aplicación eliminó la operación';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
END $$;

-- La segunda institución utiliza la misma referencia sin ver las filas de la primera.
RESET ROLE;
SELECT set_config('pacc.tenant_id','',true);
SET LOCAL ROLE pacc_app;
SELECT pacc.fijar_contexto(202);
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.operacion_presupuestaria)
        OR EXISTS (SELECT FROM pacc.movimiento_presupuestario)
        OR EXISTS (SELECT FROM pacc.techo WHERE reservado <> 0) THEN
        RAISE EXCEPTION 'B vio datos de A';
    END IF;
END $$;
SET LOCAL ROLE pacc_migration;
SELECT pacc.reservar_presupuesto(202,2001,'DOP',22,NULL,NULL,'REQ-1',2,0.01,'op-1','b');
SET LOCAL ROLE pacc_app;
DO $$
BEGIN
    IF (SELECT count(*) FROM pacc.movimiento_presupuestario WHERE importe=-0.01) <> 2 THEN
        RAISE EXCEPTION 'Reserva de B incorrecta';
    END IF;
END $$;
ROLLBACK;

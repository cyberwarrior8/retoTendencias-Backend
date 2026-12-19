-- Base desechable con la preparación de infra/migrate.py. Iniciar como pacc_migration dentro del contenedor.
\set ON_ERROR_STOP on
BEGIN;
INSERT INTO pacc.unspsc(tenant_id,codigo_unspsc,nombre) VALUES (101,'14111507','Papel')
    ON CONFLICT DO NOTHING;
INSERT INTO pacc.auxiliares_presupuestarios(tenant_id,codigo_auxiliar,nombre) VALUES (101,'211101','Útiles')
    ON CONFLICT DO NOTHING;
INSERT INTO pacc.unidades_medida(tenant_id,codigo_unidad,nombre) VALUES (101,'RES','Resma')
    ON CONFLICT DO NOTHING;
INSERT INTO pacc.insumo VALUES
    (101,'PAPEL-A',1,'Resma de papel',NULL,'14111507','211101','RES',12.50,'ACTIVO','2026-01-01'),
    (101,'PAPEL-B',1,'Papel reciclado',NULL,'14111507','211101','RES',10.00,'ACTIVO','2026-01-01');
INSERT INTO pacc.periodo(tenant_id,ejercicio_id,desde,hasta,estado)
    VALUES (101,1001,'2026-01-01','2026-12-31','abierto');
INSERT INTO pacc.requerimiento(tenant_id,ejercicio_id,requerimiento_id,periodo_id,departamento_id,creador)
    SELECT 101,1001,'PRUEBA',periodo_id,11,'tecnico-a' FROM pacc.periodo WHERE tenant_id=101 AND ejercicio_id=1001;
INSERT INTO pacc.revision_requerimiento
    (tenant_id,ejercicio_id,requerimiento_id,revision,numero_lineas,area_id,responsable_id,sujeto)
    SELECT 101,1001,'PRUEBA',1,2,15,usuario_id,'tecnico-a' FROM pacc.usuario WHERE cuenta='planificador-a';

CREATE FUNCTION pg_temp.agregar(precio numeric,cantidad numeric,cuenta text DEFAULT 'PRUEBA',
    t bigint DEFAULT 101,e bigint DEFAULT 1001,codigo text DEFAULT 'PAPEL-B',version bigint DEFAULT 1)
RETURNS void LANGUAGE sql AS $$
    INSERT INTO pacc.linea_requerimiento
        (tenant_id,ejercicio_id,requerimiento_id,revision,codigo_insumo,revision_insumo,precio_unitario,
         cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4)
    VALUES (t,e,cuenta,version,codigo,1,precio,cantidad,0,0,0);
$$;
DO $$
DECLARE
    valor numeric;
BEGIN
    FOREACH valor IN ARRAY ARRAY[-1,0.00001,100000000000000,'NaN'::numeric,'Infinity'::numeric] LOOP
        BEGIN
            PERFORM pg_temp.agregar(10,valor);
            RAISE EXCEPTION 'Cantidad no válida';
        EXCEPTION WHEN check_violation THEN NULL;
        END;
    END LOOP;
    BEGIN
        PERFORM pg_temp.agregar(1,NULL);
        RAISE EXCEPTION 'Cantidad nula';
    EXCEPTION WHEN not_null_violation THEN NULL;
    END;
    BEGIN
        PERFORM pg_temp.agregar(1.001,1);
        RAISE EXCEPTION 'Precio redondeado sin autorización';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        PERFORM pg_temp.agregar(100000000.00,100000000.0000);
        RAISE EXCEPTION 'Se desbordó el importe';
    EXCEPTION WHEN numeric_value_out_of_range THEN NULL;
    END;
    BEGIN
        PERFORM pg_temp.agregar(9999999999999999.99,1);
        PERFORM pg_temp.agregar(0.01,1);
        RAISE EXCEPTION 'Se desbordó el total';
    EXCEPTION WHEN numeric_value_out_of_range THEN NULL;
    END;
    BEGIN
        PERFORM pg_temp.agregar(12.50,2,'HUERFANA');
        RAISE EXCEPTION 'Sin cabecera';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        PERFORM pg_temp.agregar(12.50,2,'PRUEBA',101,2001);
        RAISE EXCEPTION 'Ejercicio ajeno';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        PERFORM pg_temp.agregar(12.50,2,'PRUEBA',202,2001);
        RAISE EXCEPTION 'Institución ajena';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    BEGIN
        PERFORM pg_temp.agregar(12.50,2,'PRUEBA',101,1001,'SIN-REFERENCIA');
        RAISE EXCEPTION 'Insumo sin versión';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    IF EXISTS (SELECT FROM pacc.linea_requerimiento) THEN RAISE EXCEPTION 'Escritura parcial'; END IF;
END $$;
INSERT INTO pacc.linea_requerimiento
    (tenant_id,ejercicio_id,requerimiento_id,revision,codigo_insumo,revision_insumo,precio_unitario,
     cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4)
VALUES
    (101,1001,'PRUEBA',1,'PAPEL-A',1,12.50,2,0,3,1),
    (101,1001,'PRUEBA',1,'PAPEL-B',1,10.00,1.0005,1.0005,0,0);
COMMIT;

DO $$
BEGIN
    BEGIN
        PERFORM pg_temp.agregar(1,1);
        RAISE EXCEPTION 'Se agregó una línea a la revisión anterior';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,numero_lineas,sujeto)
            VALUES(101,1001,'PRUEBA',2,1,'tecnico-a');
        SET CONSTRAINTS ALL IMMEDIATE;
        RAISE EXCEPTION 'Se confirmó una revisión incompleta';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.linea_requerimiento SET cantidad_t1=0;
        RAISE EXCEPTION 'Se alteró una revisión anterior';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    -- La función de reserva de 009 es privada a partir de 025.
    PERFORM set_config('pacc.tenant_id','101',true);
    BEGIN
        PERFORM pacc.reservar_presupuesto(101,1001,'DOP',11,NULL,NULL,'PRUEBA',99,60,'op-invalida','a');
        RAISE EXCEPTION 'Reserva sin revisión';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
END $$;

\connect pacc pacc_app
BEGIN;
SELECT pacc.fijar_contexto(101);
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pacc.detalle_requerimiento WHERE codigo_insumo='PAPEL-A'
        AND (importe_t1,importe_t2,importe_t3,importe_t4,importe_anual)=(25,0,37.50,12.50,75)
        AND (codigo_unspsc,codigo_auxiliar,codigo_unidad)=('14111507','211101','RES')) OR
       NOT EXISTS (SELECT FROM pacc.detalle_requerimiento WHERE codigo_insumo='PAPEL-B'
        AND (importe_t1,importe_t2,importe_anual)=(10.01,10.01,20.02)) OR
       (SELECT sum(importe_anual) FROM pacc.detalle_requerimiento)<>95.02 THEN
        RAISE EXCEPTION 'Error de conciliación trimestral';
    END IF;
END $$;
SELECT codigo_insumo,importe_t1,importe_t2,importe_t3,importe_t4,importe_anual
FROM pacc.detalle_requerimiento ORDER BY codigo_insumo;
COMMIT;
BEGIN;
SELECT pacc.fijar_contexto(202);
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.detalle_requerimiento) OR EXISTS (SELECT FROM pacc.requerimiento) THEN
        RAISE EXCEPTION 'Lectura ajena';
    END IF;
END $$;
COMMIT;

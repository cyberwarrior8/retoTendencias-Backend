-- Aplicar sobre una base sintética nueva, como pacc_migration.
\set ON_ERROR_STOP on
INSERT INTO pacc.unspsc(tenant_id,codigo_unspsc,nombre) VALUES (101,'14111507','Papel') ON CONFLICT DO NOTHING;
INSERT INTO pacc.auxiliares_presupuestarios(tenant_id,codigo_auxiliar,nombre)
    VALUES (101,'211101','Útiles') ON CONFLICT DO NOTHING;
INSERT INTO pacc.unidades_medida(tenant_id,codigo_unidad,nombre)
    VALUES (101,'RES','Resma') ON CONFLICT DO NOTHING;
INSERT INTO pacc.insumo VALUES (101,'HOJA',1,'Hojas blancas',NULL,'14111507','211101','RES',10,'ACTIVO','2026-01-01');
INSERT INTO pacc.periodo(tenant_id,ejercicio_id,desde,hasta,estado) VALUES (101,1001,'2026-01-01','2026-12-31','abierto')
    RETURNING periodo_id AS periodo \gset
INSERT INTO pacc.requerimiento(tenant_id,ejercicio_id,requerimiento_id,periodo_id,departamento_id,creador)
    SELECT 101,1001,id,:periodo,11,'tecnico' FROM unnest(ARRAY['A','B','C','D']) id;
CREATE FUNCTION pg_temp.cargar(id text, rev int, cantidad numeric,rubro text,estado text,precio numeric DEFAULT 10) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO pacc.revision_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,numero_lineas,estado,sujeto)
        VALUES (101,1001,id,rev,1,estado,'tecnico');
    INSERT INTO pacc.linea_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision,linea_id,
        codigo_insumo,revision_insumo,rubro,precio_unitario,cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4)
    VALUES (101,1001,id,rev,'00000000-0000-0000-0000-000000000001','HOJA',1,rubro,precio,cantidad,
        CASE WHEN id='A' THEN 0.0005 ELSE 0 END,0,0);
END $$;
SELECT pg_temp.cargar('A',1,2,'R1','aprobado_presupuesto');
SELECT pg_temp.cargar('B',1,3,'R1','aprobado_presupuesto');
SELECT pg_temp.cargar('C',1,3,'R1','borrador');
SELECT pg_temp.cargar('D',1,1,'R2','aprobado_presupuesto');
SELECT pacc.crear_version(101,1001,:periodo,'00000000-0000-0000-0000-000000000001','admin') AS v1 \gset

BEGIN ISOLATION LEVEL REPEATABLE READ;
DO $$
BEGIN
    PERFORM pacc.crear_version(101,1001,(SELECT periodo_id FROM pacc.periodo WHERE tenant_id=101),
        gen_random_uuid(),'admin');
    RAISE EXCEPTION 'Se admitió una instantánea anterior al bloqueo';
EXCEPTION WHEN feature_not_supported THEN NULL;
END $$;
ROLLBACK;

-- Representa la FK estable que consumirá el expediente de compras.
CREATE TABLE pacc.compra_prueba (
    tenant_id bigint, version_id bigint, grupo_id bigint,
    FOREIGN KEY (tenant_id,version_id,grupo_id) REFERENCES pacc.grupo_plan
);
INSERT INTO pacc.compra_prueba SELECT tenant_id,version_id,grupo_id FROM pacc.grupo_plan
    WHERE tenant_id=101 AND version_id=:v1 AND rubro='R1' AND trimestre=1;
SELECT pg_temp.cargar('B',2,4,'R1','observado');
SELECT pg_temp.cargar('C',2,3,'R1','aprobado_presupuesto');
SELECT pg_temp.cargar('D',2,2,'R2','aprobado_presupuesto');
SELECT pacc.crear_version(101,1001,:periodo,gen_random_uuid(),'admin') AS v2 \gset
SELECT pacc.crear_version(101,1001,:periodo,'00000000-0000-0000-0000-000000000003','admin',:v1,'Prueba') AS v3 \gset
SELECT pg_temp.cargar('A',2,99,'R3','aprobado_presupuesto');

DO $$
DECLARE
    p bigint := (SELECT periodo_id FROM pacc.periodo WHERE tenant_id=101);
    ids bigint[] := (SELECT array_agg(version_id ORDER BY version_id) FROM pacc.version_plan);
BEGIN
    IF cardinality(ids)<>3 OR
        pacc.crear_version(101,1001,p,'00000000-0000-0000-0000-000000000001','admin')<>ids[1] OR
        pacc.crear_version(101,1001,p,'00000000-0000-0000-0000-000000000003','admin',ids[1],'Prueba')<>ids[3]
        OR (SELECT array_agg(total ORDER BY version_id) FROM pacc.version_plan)<>ARRAY[60.01,70.01,60.01]
        OR (SELECT count(*) FROM pacc.compra_prueba JOIN pacc.origen_plan USING (tenant_id,version_id,grupo_id)
            WHERE version_id=ids[1] AND revision=1 AND requerimiento_id IN ('A','B'))<>2
        OR NOT EXISTS (SELECT FROM pacc.version_plan WHERE version_id=ids[2]
            AND exclusiones @> '[{"requerimiento":"B","revision":2,"estado":"observado"}]')
        OR NOT EXISTS (SELECT FROM pacc.version_plan WHERE version_id=ids[3] AND recuperada_de=ids[1])
    THEN RAISE EXCEPTION 'Historial alterado'; END IF;
    IF (SELECT count(*) FROM pacc.comparacion_plan WHERE rubro='R1' AND trimestre=1 AND importe=50)<>3
       OR (SELECT count(DISTINCT origenes) FROM pacc.comparacion_plan WHERE rubro='R1' AND trimestre=1)<>2
       OR (SELECT count(*) FROM pacc.procedencia_plan WHERE requerimiento_id='A' AND revision=1)<>6
    THEN RAISE EXCEPTION 'No concilian los aportes'; END IF;
    BEGIN
        PERFORM pacc.crear_version(101,1001,p,'00000000-0000-0000-0000-000000000001','otro');
        RAISE EXCEPTION 'Se reutilizó una operación ajena';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.version_plan(tenant_id,ejercicio_id,periodo_id,operacion,sujeto,corte,criterios,exclusiones,total)
            VALUES (101,1001,p,gen_random_uuid(),'admin',clock_timestamp(),'prueba','[]',1);
        SET CONSTRAINTS ALL IMMEDIATE;
        RAISE EXCEPTION 'Se aceptó una versión incompleta';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        UPDATE pacc.grupo_plan SET importe=0;
        RAISE EXCEPTION 'Historial editable';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO pacc.grupo_plan SELECT tenant_id,ejercicio_id,periodo_id,version_id,99,departamento_id,
            codigo_unspsc,'TARDIO',trimestre,codigo_unidad,codigo_auxiliar,moneda,importe FROM pacc.grupo_plan LIMIT 1;
        RAISE EXCEPTION 'Grupo agregado después del corte';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        PERFORM pacc.crear_version(202,2001,p,gen_random_uuid(),'admin',ids[1],'Ajena');
        RAISE EXCEPTION 'Corte de otra institución';
    EXCEPTION WHEN no_data_found THEN NULL;
    END;
END $$;
DROP TABLE pacc.compra_prueba;

-- Las dos líneas caben por separado. Probar tanto un solo grupo como dos grupos distintos.
DO $$
DECLARE
    p bigint := (SELECT periodo_id FROM pacc.periodo WHERE tenant_id=101);
    segundo text;
BEGIN
    PERFORM pg_temp.cargar('A',3,1,'R1','observado');
    PERFORM pg_temp.cargar('C',3,1,'R1','aprobado_presupuesto',6000000000000000.00);
    FOREACH segundo IN ARRAY ARRAY['R1','R2'] LOOP
        BEGIN
            PERFORM pg_temp.cargar('D',3,1,segundo,'aprobado_presupuesto',5000000000000000.00);
            PERFORM pacc.crear_version(101,1001,p,gen_random_uuid(),'admin');
            RAISE EXCEPTION 'Se aceptó el total fuera de rango';
        EXCEPTION WHEN numeric_value_out_of_range THEN NULL;
        END;
    END LOOP;
    IF (SELECT count(*) FROM pacc.version_plan)<>3 OR (SELECT count(*) FROM pacc.grupo_plan)<>9
        OR (SELECT count(*) FROM pacc.origen_plan)<>12 THEN
        RAISE EXCEPTION 'Quedaron aportes parciales';
    END IF;
END $$;

\connect pacc pacc_app
BEGIN;
SELECT pacc.fijar_contexto(101);
SELECT version_id,grupo_id,trimestre,rubro,importe,origenes
FROM pacc.comparacion_plan ORDER BY version_id,grupo_id;
DO $$
BEGIN
    IF (SELECT count(*) FROM pacc.comparacion_plan)<>9 THEN RAISE EXCEPTION 'Faltan grupos'; END IF;
    BEGIN
        PERFORM pacc.crear_version(101,1001,1,gen_random_uuid(),'admin');
        RAISE EXCEPTION 'Escritura directa';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
END $$;
COMMIT;
BEGIN;
SELECT pacc.fijar_contexto(202);
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.version_plan) OR EXISTS (SELECT FROM pacc.comparacion_plan)
        OR EXISTS (SELECT FROM pacc.procedencia_plan) THEN RAISE EXCEPTION 'Lectura ajena'; END IF;
END $$;
COMMIT;

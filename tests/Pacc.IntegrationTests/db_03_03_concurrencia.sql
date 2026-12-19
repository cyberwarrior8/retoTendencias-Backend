-- Ejecutar una vez en una base desechable con aislamiento.sql y socket local.
-- dblink es exclusivo de la prueba. Las dos conexiones de aprobación usan pacc_app.
\set ON_ERROR_STOP on
BEGIN;
\ir ../Fixtures/clasificadores.sql
\ir ../Fixtures/techos.sql
UPDATE pacc.techo SET monto=100, revision=revision+1
WHERE tenant_id=101 AND ejercicio_id=1001 AND nivel='PROYECTO';
COMMIT;

BEGIN;
CREATE EXTENSION dblink;
DO $$
DECLARE
    conexion text := 'dbname=' || current_database() || ' user=pacc_app';
    contexto text := 'BEGIN ISOLATION LEVEL READ COMMITTED; SET LOCAL statement_timeout=''15s'';
        DO $ctx$ BEGIN PERFORM pacc.fijar_contexto(101); END $ctx$';
    consulta text := $sql$
        SELECT pacc.reservar_presupuesto(101,1001,'DOP',11,proyecto_id,NULL,%L,2,60,%L,'presupuesto-a')
        FROM pacc.proyecto WHERE ejercicio_id=1001 AND codigo='PR-01'
    $sql$;
    primera text := format(consulta,'REQ-1','op-1');
    ganador uuid;
    repeticion uuid;
    pid_a integer;
    pid_b integer;
    fin timestamptz;
    nivel_fallido text;
BEGIN
    PERFORM dblink_connect('a',conexion);
    PERFORM dblink_connect('b',conexion);
    SELECT pid INTO pid_a FROM dblink('a','SELECT pg_backend_pid()') AS p(pid integer);
    SELECT pid INTO pid_b FROM dblink('b','SELECT pg_backend_pid()') AS p(pid integer);
    PERFORM dblink_exec('a',contexto);
    PERFORM dblink_exec('b',contexto);
    SELECT op INTO STRICT ganador FROM dblink('a',primera) AS a(op uuid);

    -- A retiene los bloqueos hasta que B intente reservar sobre las mismas filas.
    IF dblink_send_query('b',format(consulta,'REQ-2','op-2')) <> 1 THEN
        RAISE EXCEPTION 'No se lanzó la segunda aprobación';
    END IF;
    fin := clock_timestamp() + interval '5 seconds';
    WHILE NOT (pid_a = ANY(pg_blocking_pids(pid_b))) LOOP
        IF clock_timestamp() > fin OR dblink_is_busy('b') = 0 THEN
            RAISE EXCEPTION 'B no esperó a A';
        END IF;
        PERFORM pg_sleep(0.01);
    END LOOP;
    PERFORM dblink_exec('a','COMMIT');
    BEGIN
        PERFORM FROM dblink_get_result('b') AS b(op uuid);
        RAISE EXCEPTION 'La segunda operación debió fallar';
    EXCEPTION WHEN SQLSTATE 'P9001' THEN
        GET STACKED DIAGNOSTICS nivel_fallido = PG_EXCEPTION_DETAIL;
        IF SQLERRM <> 'PRESUPUESTO_INSUFICIENTE' OR nivel_fallido IS DISTINCT FROM 'PROYECTO' THEN
            RAISE;
        END IF;
    END;
    PERFORM FROM dblink_get_result('b') AS b(op uuid);
    PERFORM dblink_exec('b','ROLLBACK');
    PERFORM dblink_disconnect('b');

    -- Repetir desde una transacción posterior con solo 40 disponibles.
    PERFORM dblink_exec('a',contexto);
    SELECT op INTO STRICT repeticion FROM dblink('a',primera) AS a(op uuid);
    PERFORM dblink_exec('a','COMMIT');
    PERFORM dblink_disconnect('a');
    IF ganador IS NULL OR repeticion IS DISTINCT FROM ganador THEN
        RAISE EXCEPTION 'Se perdió el identificador de la operación confirmada';
    END IF;
    RAISE NOTICE 'REQ-1 confirmada, reintento con el mismo ID. REQ-2 esperó y recibió PRESUPUESTO_INSUFICIENTE en PROYECTO.';
END $$;
-- Retirar la extensión de prueba. Los COMMIT de las sesiones independientes persisten.
ROLLBACK;

DO $$
BEGIN
    IF (SELECT count(*) FROM pacc.operacion_presupuestaria) <> 1
        OR NOT EXISTS (SELECT FROM pacc.operacion_presupuestaria
            WHERE tenant_id=101 AND ejercicio_id=1001 AND requerimiento_id='REQ-1'
            AND revision_requerimiento=2 AND referencia_operacion='op-1' AND monto=60)
        OR (SELECT count(*) FROM pacc.movimiento_presupuestario) <> 3
        OR (SELECT count(*) FROM pacc.movimiento_presupuestario m
            JOIN pacc.techo t USING (tenant_id,ejercicio_id,techo_id)
            WHERE m.importe=-60 AND m.revision_techo=t.revision
                AND m.saldo_resultante=t.disponible AND t.reservado=60) <> 3
        OR NOT EXISTS (SELECT FROM pacc.techo WHERE tenant_id=101 AND nivel='PROYECTO' AND disponible=40) THEN
        RAISE EXCEPTION 'Saldos o movimientos inesperados tras las dos aprobaciones y el reintento';
    END IF;
END $$;
SELECT o.requerimiento_id, t.nivel, t.monto, m.importe, m.saldo_resultante
FROM pacc.movimiento_presupuestario m
JOIN pacc.operacion_presupuestaria o USING (tenant_id,ejercicio_id,operacion_id)
JOIN pacc.techo t USING (tenant_id,ejercicio_id,techo_id)
ORDER BY t.techo_id;

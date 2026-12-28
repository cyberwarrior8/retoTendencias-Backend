-- ESC-014. Solo para el contenedor efímero de test_periodos.py.
BEGIN;
CREATE EXTENSION dblink;
DO $$
DECLARE
    conexion text := 'dbname=' || current_database() || ' user=pacc_app';
    inicio text := $ini$
        BEGIN ISOLATION LEVEL READ COMMITTED;
        SET LOCAL statement_timeout='15s';
        SET LOCAL pacc.ip='127.0.0.1';
        SET LOCAL pacc.correlacion='concurrencia-periodos';
        DO $ctx$ BEGIN PERFORM pacc.fijar_contexto(101); END $ctx$;
    $ini$;
    actual pacc.periodo;
    pid_a integer;
    pid_b integer;
    fin timestamptz;
BEGIN
    SELECT * INTO STRICT actual FROM pacc.periodo WHERE tenant_id=101 AND estado='abierto';
    PERFORM dblink_connect('a',conexion);
    PERFORM dblink_connect('b',conexion);
    SELECT pid INTO STRICT pid_a FROM dblink('a','SELECT pg_backend_pid()') AS p(pid integer);
    SELECT pid INTO STRICT pid_b FROM dblink('b','SELECT pg_backend_pid()') AS p(pid integer);
    PERFORM dblink_exec('a',inicio);
    PERFORM dblink_exec('b',inicio);
    PERFORM FROM dblink('a',format($suspender$
        SELECT pacc.gestionar_periodo(101,'administrador','suspender',%s,%s,NULL,NULL,NULL,'Revisión institucional')
    $suspender$,actual.periodo_id,actual.revision)) AS a(id bigint);
    IF dblink_send_query('b',format('SELECT pacc.exigir_periodo_abierto(101,%s,%s)',
                                    actual.ejercicio_id,actual.periodo_id)) <> 1 THEN
        RAISE EXCEPTION 'No se inició la captura';
    END IF;
    fin := clock_timestamp()+interval '5 seconds';
    WHILE NOT (pid_a=ANY(pg_blocking_pids(pid_b))) LOOP
        IF clock_timestamp()>fin OR dblink_is_busy('b')=0 THEN
            RAISE EXCEPTION 'La captura no esperó a la suspensión pendiente';
        END IF;
        PERFORM pg_sleep(0.01);
    END LOOP;
    PERFORM dblink_exec('a','COMMIT');
    BEGIN
        PERFORM FROM dblink_get_result('b') AS b(resultado text);
        RAISE EXCEPTION 'La captura ignoró la suspensión';
    EXCEPTION WHEN SQLSTATE 'PP003' THEN NULL;
    END;
    PERFORM FROM dblink_get_result('b') AS b(resultado text);
    PERFORM dblink_exec('b','ROLLBACK');
    -- Solo se comparte el último día. La lectura de B debe detectar la confirmación de A.
    PERFORM dblink_exec('a',inicio);
    PERFORM dblink_exec('b',inicio);
    PERFORM FROM dblink('a',format($alta$
        SELECT pacc.gestionar_periodo(101,'administrador','crear',NULL,NULL,%s,%L,%L,NULL)
    $alta$,actual.ejercicio_id,actual.desde-30,actual.desde-15)) AS a(id bigint);
    IF dblink_send_query('b',format($alta$
        SELECT pacc.gestionar_periodo(101,'administrador','crear',NULL,NULL,%s,%L,%L,NULL)
    $alta$,actual.ejercicio_id,actual.desde-15,actual.desde-1)) <> 1 THEN
        RAISE EXCEPTION 'No se inició el alta';
    END IF;
    fin := clock_timestamp()+interval '5 seconds';
    WHILE NOT (pid_a=ANY(pg_blocking_pids(pid_b))) LOOP
        IF clock_timestamp()>fin OR dblink_is_busy('b')=0 THEN
            RAISE EXCEPTION 'La segunda alta no esperó la confirmación';
        END IF;
        PERFORM pg_sleep(0.01);
    END LOOP;
    PERFORM dblink_exec('a','COMMIT');
    BEGIN
        PERFORM FROM dblink_get_result('b') AS b(id bigint);
        RAISE EXCEPTION 'Se guardaron dos periodos incompatibles';
    EXCEPTION WHEN SQLSTATE 'PP005' THEN NULL;
    END;
    PERFORM FROM dblink_get_result('b') AS b(id bigint);
    PERFORM dblink_exec('b','ROLLBACK');
    IF (SELECT count(*) FROM pacc.periodo WHERE tenant_id=101 AND ejercicio_id=actual.ejercicio_id
        AND desde<=actual.desde-15 AND hasta>=actual.desde-15) <> 1 THEN
        RAISE EXCEPTION 'El día en disputa debe pertenecer a un único periodo';
    END IF;
    PERFORM dblink_disconnect('a');
    PERFORM dblink_disconnect('b');
END $$;
ROLLBACK;

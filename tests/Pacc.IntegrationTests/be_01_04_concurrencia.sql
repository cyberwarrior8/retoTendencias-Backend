-- BE-01-04. Solo una base desechable recién preparada con los usuarios de ensayo.
-- Ejecutar como postgres. Las dos sesiones de aplicación se conectan por el socket local.
\set ON_ERROR_STOP on
BEGIN;
CREATE EXTENSION dblink;
DO $$
DECLARE
    conexion text := 'dbname=' || current_database() || ' user=pacc_app';
    inicio text := $ini$
        BEGIN ISOLATION LEVEL READ COMMITTED;
        SET LOCAL statement_timeout='15s';
        SET LOCAL pacc.ip='127.0.0.1';
        SET LOCAL pacc.correlacion='concurrencia-roles';
        DO $ctx$ BEGIN PERFORM pacc.fijar_contexto(101); END $ctx$;
    $ini$;
    objetivo bigint;
    previa bigint;
    pid_a integer;
    pid_b integer;
    fin timestamptz;
BEGIN
    SELECT usuario_id, revision INTO STRICT objetivo, previa FROM pacc.usuario
     WHERE tenant_id=101 AND cuenta='planificador-a' AND rol='planificador';
    PERFORM dblink_connect('a',conexion);
    PERFORM dblink_connect('b',conexion);
    SELECT pid INTO STRICT pid_a FROM dblink('a','SELECT pg_backend_pid()') AS p(pid integer);
    SELECT pid INTO STRICT pid_b FROM dblink('b','SELECT pg_backend_pid()') AS p(pid integer);
    PERFORM dblink_exec('a',inicio);
    PERFORM dblink_exec('b',inicio);
    PERFORM FROM dblink('a',format($asignar$
        SELECT pacc.asignar_permisos(101,%s,'administrador-a',%s,'consultor',ARRAY['usuarios.consultar'])
    $asignar$,objetivo,previa)) AS a(resultado text);
    IF dblink_send_query('b',format($asignar$
        SELECT pacc.asignar_permisos(101,%s,'administrador-b',%s,'director',
               ARRAY['usuarios.consultar','aprobaciones.consultar','aprobaciones.aprobar_area'])
    $asignar$,objetivo,previa)) <> 1 THEN
        RAISE EXCEPTION 'No se inició la segunda asignación';
    END IF;
    fin := clock_timestamp() + interval '5 seconds';
    WHILE NOT (pid_a = ANY(pg_blocking_pids(pid_b))) LOOP
        IF clock_timestamp() > fin OR dblink_is_busy('b')=0 THEN
            RAISE EXCEPTION 'La segunda asignación no esperó a la primera';
        END IF;
        PERFORM pg_sleep(0.01);
    END LOOP;
    PERFORM dblink_exec('a','COMMIT');
    BEGIN
        PERFORM FROM dblink_get_result('b') AS b(resultado text);
        RAISE EXCEPTION 'Se aceptó una asignación obsoleta';
    EXCEPTION WHEN SQLSTATE 'PR001' THEN NULL;
    END;
    PERFORM FROM dblink_get_result('b') AS b(resultado text);
    PERFORM dblink_exec('b','ROLLBACK');
    PERFORM dblink_disconnect('a');
    PERFORM dblink_disconnect('b');
    IF NOT EXISTS (SELECT FROM pacc.usuario WHERE tenant_id=101 AND usuario_id=objetivo
        AND rol='consultor' AND permisos=ARRAY['usuarios.consultar'] AND revision=previa+1)
        OR (SELECT count(*) FROM pacc.evento_auditoria WHERE tenant_id=101 AND entidad='permisos'
            AND clave=objetivo::text AND revision>previa) <> 1
        OR NOT EXISTS (SELECT FROM pacc.evento_auditoria WHERE tenant_id=101 AND entidad='permisos'
            AND clave=objetivo::text AND revision=previa+1 AND sujeto='administrador-a'
            AND anterior->>'rol'='planificador' AND posterior->>'rol'='consultor') THEN
        RAISE EXCEPTION 'Se perdió la revisión confirmada o su evento';
    END IF;
    RAISE NOTICE 'B esperó a A y recibió PR001. Quedó una revisión de consultor y un único evento de permisos.';
END $$;
ROLLBACK;

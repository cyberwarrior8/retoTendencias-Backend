-- Base desechable con 001–005 y aislamiento.sql. Se confirman únicamente datos sintéticos.
\set ON_ERROR_STOP on
BEGIN;
\ir ../Fixtures/clasificadores.sql
INSERT INTO pacc.proyecto (tenant_id,ejercicio_id,codigo,nombre)
VALUES (101,1001,'PR-CONC','Proyecto concurrente');
COMMIT;

-- A fija su instantánea antes de que B confirme el cierre del proyecto.
BEGIN ISOLATION LEVEL REPEATABLE READ;
SET LOCAL ROLE pacc_app;
SELECT pacc.fijar_contexto(101);
SET LOCAL pacc.ip='127.0.0.1';
SET LOCAL pacc.correlacion='db-03-01_concurrencia';
SET LOCAL pacc.sujeto='presupuesto-a';
SELECT proyecto_id FROM pacc.proyecto WHERE codigo='PR-CONC' AND activo;
\setenv PGDATABASE :DBNAME
\! psql -X -U pacc_app -v ON_ERROR_STOP=1 -c "BEGIN; SELECT pacc.fijar_contexto(101); SET LOCAL pacc.ip='127.0.0.1'; SET LOCAL pacc.sujeto='presupuesto-a'; SET LOCAL pacc.correlacion='cierre'; UPDATE pacc.proyecto SET activo=false WHERE codigo='PR-CONC'; COMMIT;"
DO $$
BEGIN
    BEGIN
        INSERT INTO pacc.clasificacion_presupuestaria
            (tenant_id,ejercicio_id,partida_id,codigo_auxiliar,actividad_id,proyecto_id,
             fondo_id,fuente_id,financiador_id)
        SELECT c.tenant_id,c.ejercicio_id,c.partida_id,c.codigo_auxiliar,c.actividad_id,y.proyecto_id,
               c.fondo_id,c.fuente_id,c.financiador_id
        FROM pacc.clasificacion_presupuestaria c JOIN pacc.proyecto y USING (tenant_id,ejercicio_id)
        WHERE y.codigo='PR-CONC' AND y.activo;
        RAISE EXCEPTION 'Se aceptó el proyecto desde una instantánea obsoleta';
    EXCEPTION WHEN serialization_failure THEN NULL;
    END;
END $$;
ROLLBACK;

-- Otra instantánea confirma el cierre en B y que A no alteró la combinación previa.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pacc.proyecto WHERE tenant_id=101 AND codigo='PR-CONC' AND NOT activo)
        OR (SELECT count(*) FROM pacc.detalle_clasificacion WHERE vigente) <> 3
        OR EXISTS (SELECT FROM pacc.detalle_clasificacion WHERE proyecto='PR-CONC') THEN
        RAISE EXCEPTION 'Resultado concurrente incorrecto';
    END IF;
END $$;

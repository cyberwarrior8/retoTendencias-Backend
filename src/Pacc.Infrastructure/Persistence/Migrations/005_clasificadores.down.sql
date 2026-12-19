-- Solo para una instalación vacía. Ejecutar con psql -1.
LOCK TABLE pacc.clasificacion_presupuestaria, pacc.correspondencia_ccp, pacc.actividad,
    pacc.subprograma, pacc.programa, pacc.partida, pacc.proyecto, pacc.fondo,
    pacc.fuente, pacc.financiador IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.clasificacion_presupuestaria)
       OR EXISTS (SELECT FROM pacc.correspondencia_ccp)
       OR EXISTS (SELECT FROM pacc.actividad)
       OR EXISTS (SELECT FROM pacc.subprograma)
       OR EXISTS (SELECT FROM pacc.programa)
       OR EXISTS (SELECT FROM pacc.partida)
       OR EXISTS (SELECT FROM pacc.proyecto)
       OR EXISTS (SELECT FROM pacc.fondo)
       OR EXISTS (SELECT FROM pacc.fuente)
       OR EXISTS (SELECT FROM pacc.financiador) THEN
        RAISE EXCEPTION 'Existen clasificadores. Restaure el respaldo en otra base.';
    END IF;
END $$;
DROP VIEW pacc.detalle_clasificacion;
DROP TABLE pacc.clasificacion_presupuestaria, pacc.correspondencia_ccp,
    pacc.actividad, pacc.subprograma, pacc.programa, pacc.partida,
    pacc.proyecto, pacc.fondo, pacc.fuente, pacc.financiador;
DROP FUNCTION pacc.validar_clasificador();
DROP FUNCTION pacc.proteger_clasificador();

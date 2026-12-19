LOCK TABLE pacc.usuario IN SHARE ROW EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.usuario WHERE 'reportes.consultar'=ANY(permisos)) THEN
        RAISE EXCEPTION 'Revocar la consulta de reportes antes del descenso.';
    END IF;
END $$;
DROP FUNCTION pacc.exigir_reportes(bigint,text,text,bigint,bigint);
UPDATE pacc.rol_delegable SET permisos=array_remove(permisos,'reportes.consultar')
    WHERE rol IN ('autoridad','auditor','consultor');

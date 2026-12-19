LOCK TABLE pacc.usuario, pacc.historial_usuario IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.usuario) OR EXISTS (SELECT FROM pacc.historial_usuario) THEN
        RAISE EXCEPTION 'Conserve las cuentas y el historial. Restaure en una copia separada.';
    END IF;
END $$;
DROP TRIGGER departamento_usuario ON pacc.organizacion;
DROP FUNCTION pacc.institucion_usuario(text,text);
DROP TABLE pacc.historial_usuario, pacc.usuario;
DROP FUNCTION pacc.registrar_usuario(), pacc.validar_usuario(), pacc.validar_departamento_usuario();

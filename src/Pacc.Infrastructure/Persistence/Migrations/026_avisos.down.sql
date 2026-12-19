LOCK TABLE pacc.transicion_requerimiento, pacc.aviso IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.evento_aviso) THEN
        RAISE EXCEPTION 'Conserve avisos e intentos. Restaure el respaldo en una base independiente.';
    END IF;
END $$;
DROP TRIGGER notificar ON pacc.transicion_requerimiento;
DROP FUNCTION pacc.publicar_aviso(bigint,bigint,text,bigint),pacc.notificar_transicion(),
    pacc.aviso_vigente(pacc.aviso),pacc.siguiente_correo(bigint),pacc.finalizar_correo(bigint,bigint,integer,text);
DROP TABLE pacc.intento_correo,pacc.aviso,pacc.evento_aviso;

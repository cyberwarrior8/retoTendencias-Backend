LOCK TABLE pacc.administrador_inicial IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.administrador_inicial) THEN
        RAISE EXCEPTION 'Conserve las altas y las reservas del primer administrador antes de revertir';
    END IF;
END $$;
DROP FUNCTION pacc.estado_administradores(),pacc.iniciar_administrador(bigint,bigint,boolean),
    pacc.confirmar_administrador(bigint,bigint,text,text,text,text,text),
    pacc.registrar_emision_administrador(bigint,bigint,text),
    pacc.institucion_administrador(text,text),pacc.administrador_activo(bigint,text,text),
    pacc.activar_administrador(bigint,text,text);
DROP TABLE pacc.administrador_inicial;

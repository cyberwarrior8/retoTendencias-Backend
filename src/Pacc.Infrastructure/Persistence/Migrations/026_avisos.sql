-- BE-08-01. El evento fija los destinatarios en la transacción del requerimiento.
-- El simulador SMTP solo recibe trabajo confirmado en otra transacción.
CREATE TABLE pacc.evento_aviso (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    requerimiento_id text NOT NULL,
    revision bigint NOT NULL,
    PRIMARY KEY (tenant_id,ejercicio_id,requerimiento_id,revision),
    FOREIGN KEY (tenant_id,ejercicio_id,requerimiento_id,revision)
        REFERENCES pacc.transicion_requerimiento(tenant_id,ejercicio_id,requerimiento_id,revision)
);
CREATE TABLE pacc.aviso (
    tenant_id bigint NOT NULL,
    aviso_id bigint GENERATED ALWAYS AS IDENTITY,
    ejercicio_id bigint NOT NULL,
    requerimiento_id text NOT NULL,
    revision bigint NOT NULL,
    usuario_id bigint NOT NULL,
    perfil text NOT NULL CHECK (perfil IN ('director','presupuesto','planificador')),
    creado timestamptz NOT NULL DEFAULT clock_timestamp(),
    leido timestamptz,
    estado_correo text NOT NULL DEFAULT 'pendiente' CHECK (estado_correo IN
        ('pendiente','enviando','fallido','enviado','agotado','incierto','cancelado')),
    intentos integer NOT NULL DEFAULT 0 CHECK (intentos BETWEEN 0 AND 3),
    proximo timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,aviso_id),
    UNIQUE (tenant_id,ejercicio_id,requerimiento_id,revision,usuario_id),
    FOREIGN KEY (tenant_id,ejercicio_id,requerimiento_id,revision) REFERENCES pacc.evento_aviso,
    FOREIGN KEY (tenant_id,usuario_id) REFERENCES pacc.usuario
);
CREATE INDEX avisos_por_usuario ON pacc.aviso(tenant_id,usuario_id,aviso_id DESC);
CREATE INDEX correos_pendientes ON pacc.aviso(tenant_id,proximo,aviso_id)
    WHERE estado_correo IN ('pendiente','fallido','enviando');
CREATE TABLE pacc.intento_correo (
    tenant_id bigint NOT NULL,
    aviso_id bigint NOT NULL,
    numero integer NOT NULL CHECK (numero BETWEEN 1 AND 3),
    inicio timestamptz NOT NULL DEFAULT clock_timestamp(),
    fin timestamptz,
    resultado text NOT NULL CHECK (resultado IN ('enviando','enviado','fallido','agotado','incierto')),
    causa text CHECK (causa IN ('SMTP_NO_DISPONIBLE','SMTP_RECHAZADO','ENTREGA_INCIERTA')),
    PRIMARY KEY (tenant_id,aviso_id,numero),
    FOREIGN KEY (tenant_id,aviso_id) REFERENCES pacc.aviso
);

ALTER TABLE pacc.evento_aviso ENABLE ROW LEVEL SECURITY;
ALTER TABLE pacc.aviso ENABLE ROW LEVEL SECURITY;
ALTER TABLE pacc.intento_correo ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.aviso TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion))
    WITH CHECK (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT,UPDATE (leido) ON pacc.aviso TO pacc_app;

-- Volver a procesar un evento no recalcula destinatarios tras un cambio de plantilla.
CREATE FUNCTION pacc.publicar_aviso(institucion bigint,ejercicio bigint,objetivo text,version bigint)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    accion_evento text;
    perfil_destino text;
    solicitante text;
BEGIN
    SELECT t.accion INTO STRICT accion_evento FROM pacc.transicion_requerimiento t
    WHERE t.tenant_id=institucion AND t.ejercicio_id=ejercicio AND t.requerimiento_id=objetivo AND t.revision=version;
    perfil_destino := CASE WHEN accion_evento='EnviarRevision' THEN 'director'
        WHEN accion_evento='AprobarArea' THEN 'presupuesto'
        WHEN accion_evento IN ('Observar','Rechazar','AprobarPresupuesto') THEN 'planificador' END;
    IF perfil_destino IS NULL THEN RETURN; END IF;
    INSERT INTO pacc.evento_aviso VALUES (institucion,ejercicio,objetivo,version) ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN RETURN; END IF;
    IF perfil_destino='planificador' THEN
        SELECT t.sujeto INTO solicitante FROM pacc.transicion_requerimiento t
        WHERE t.tenant_id=institucion AND t.ejercicio_id=ejercicio AND t.requerimiento_id=objetivo
            AND t.accion='EnviarRevision' AND t.revision<version ORDER BY t.revision DESC LIMIT 1;
    END IF;
    INSERT INTO pacc.aviso(tenant_id,ejercicio_id,requerimiento_id,revision,usuario_id,perfil)
    SELECT institucion,ejercicio,objetivo,version,u.usuario_id,perfil_destino
    FROM pacc.usuario u JOIN pacc.requerimiento r ON r.tenant_id=u.tenant_id
    JOIN pacc.revision_requerimiento v ON (v.tenant_id,v.ejercicio_id,v.requerimiento_id)
                                        =(r.tenant_id,r.ejercicio_id,r.requerimiento_id)
    WHERE u.tenant_id=institucion AND u.rol=perfil_destino AND u.estado='activo' AND u.pendiente IS NULL
      AND r.ejercicio_id=ejercicio AND r.requerimiento_id=objetivo AND v.revision=version
      AND 'requerimientos.consultar'=ANY(u.permisos) AND pacc.sujeto_unico(institucion,u.sujeto)
      AND CASE perfil_destino
        WHEN 'planificador' THEN u.sujeto=solicitante AND u.departamento_id=r.departamento_id
        WHEN 'director' THEN pacc.dirige_area(institucion,r.departamento_id,v.area_id,u.sujeto)
        WHEN 'presupuesto' THEN 'aprobaciones.consultar'=ANY(u.permisos)
        ELSE false END;
END $$;
CREATE FUNCTION pacc.notificar_transicion() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    PERFORM pacc.publicar_aviso(NEW.tenant_id,NEW.ejercicio_id,NEW.requerimiento_id,NEW.revision);
    RETURN NEW;
END $$;
CREATE TRIGGER notificar AFTER INSERT ON pacc.transicion_requerimiento
    FOR EACH ROW EXECUTE FUNCTION pacc.notificar_transicion();

-- La asignación se comprueba de nuevo en cada lectura, marcado e intento de correo.
CREATE FUNCTION pacc.aviso_vigente(a pacc.aviso)
RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    SELECT EXISTS (
        SELECT FROM pacc.usuario u JOIN pacc.requerimiento_actual r ON r.tenant_id=u.tenant_id
        WHERE u.tenant_id=a.tenant_id AND u.usuario_id=a.usuario_id AND u.rol=a.perfil
            AND u.estado='activo' AND u.pendiente IS NULL AND 'requerimientos.consultar'=ANY(u.permisos)
            AND (u.rol='planificador' OR 'aprobaciones.consultar'=ANY(u.permisos))
            AND (u.rol='presupuesto' OR r.departamento_id=u.departamento_id)
            AND r.ejercicio_id=a.ejercicio_id AND r.requerimiento_id=a.requerimiento_id
            AND pacc.puede_consultar_revision(u.tenant_id,r.departamento_id,r.area_id,r.requerimiento_id,u.rol,u.sujeto)
    )
$$;

-- Un solo trabajador adquiere un aviso. Reservar el intento antes de contactar con SMTP.
-- Si el proceso cae durante el envío, no repetir un correo de resultado desconocido.
CREATE FUNCTION pacc.siguiente_correo(institucion bigint)
RETURNS TABLE(id bigint,numero integer,destino text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    a pacc.aviso;
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text
        OR NOT EXISTS (SELECT FROM pacc.institucion i WHERE i.tenant_id=institucion AND i.activa) THEN
        RAISE insufficient_privilege;
    END IF;
    SELECT * INTO a FROM pacc.aviso n WHERE n.tenant_id=institucion
        AND n.estado_correo IN ('pendiente','fallido','enviando') AND n.proximo<=clock_timestamp()
        ORDER BY n.proximo,n.aviso_id LIMIT 1 FOR UPDATE SKIP LOCKED;
    IF NOT FOUND THEN RETURN; END IF;
    IF a.estado_correo='enviando' THEN
        UPDATE pacc.intento_correo i SET fin=clock_timestamp(),resultado='incierto',causa='ENTREGA_INCIERTA'
        WHERE i.tenant_id=institucion AND i.aviso_id=a.aviso_id AND i.numero=a.intentos;
        UPDATE pacc.aviso n SET estado_correo='incierto' WHERE n.tenant_id=institucion AND n.aviso_id=a.aviso_id;
        RETURN;
    END IF;
    SELECT u.correo INTO destino FROM pacc.usuario u WHERE u.tenant_id=institucion
        AND u.usuario_id=a.usuario_id AND pacc.aviso_vigente(a);
    IF NOT FOUND THEN
        UPDATE pacc.aviso n SET estado_correo='cancelado' WHERE n.tenant_id=institucion AND n.aviso_id=a.aviso_id;
        RETURN;
    END IF;
    id := a.aviso_id;
    numero := a.intentos+1;
    UPDATE pacc.aviso n SET estado_correo='enviando',intentos=a.intentos+1,
        proximo=clock_timestamp()+interval '1 minute' WHERE n.tenant_id=institucion AND n.aviso_id=a.aviso_id;
    INSERT INTO pacc.intento_correo(tenant_id,aviso_id,numero,resultado)
        VALUES (institucion,a.aviso_id,a.intentos+1,'enviando');
    RETURN NEXT;
END $$;

CREATE FUNCTION pacc.finalizar_correo(institucion bigint,id bigint,intento integer,error_smtp text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    nuevo text;
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    nuevo := CASE WHEN error_smtp IS NULL THEN 'enviado'
        WHEN error_smtp='ENTREGA_INCIERTA' THEN 'incierto'
        WHEN intento=3 THEN 'agotado' ELSE 'fallido' END;
    UPDATE pacc.aviso n SET estado_correo=nuevo,
        proximo=clock_timestamp()+CASE intento WHEN 1 THEN interval '2 seconds' ELSE interval '5 seconds' END
    WHERE n.tenant_id=institucion AND n.aviso_id=id AND n.intentos=intento AND n.estado_correo='enviando';
    IF NOT FOUND THEN RETURN; END IF;
    UPDATE pacc.intento_correo i SET fin=clock_timestamp(),resultado=nuevo,causa=error_smtp
        WHERE i.tenant_id=institucion AND i.aviso_id=id AND i.numero=intento;
END $$;

REVOKE ALL ON FUNCTION pacc.publicar_aviso(bigint,bigint,text,bigint),pacc.notificar_transicion(),
    pacc.aviso_vigente(pacc.aviso),pacc.siguiente_correo(bigint),pacc.finalizar_correo(bigint,bigint,integer,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.aviso_vigente(pacc.aviso),pacc.siguiente_correo(bigint),
    pacc.finalizar_correo(bigint,bigint,integer,text) TO pacc_app;

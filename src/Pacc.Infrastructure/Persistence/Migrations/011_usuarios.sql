-- BE-01-03 · Ejecutar como pacc_migration. Los identificadores del IdP solo se usan en el servidor.
CREATE TABLE pacc.usuario (
    tenant_id bigint NOT NULL REFERENCES pacc.institucion,
    usuario_id bigint GENERATED ALWAYS AS IDENTITY,
    nombre text NOT NULL CHECK (btrim(nombre) <> ''),
    correo text NOT NULL CHECK (correo = lower(correo)),
    departamento_id bigint NOT NULL,
    tipo_departamento text GENERATED ALWAYS AS ('departamento'::text) STORED,
    emisor text NOT NULL CHECK (emisor <> ''),
    cuenta text NOT NULL UNIQUE DEFAULT ('pacc-' || gen_random_uuid()),
    sujeto text,
    estado text NOT NULL CHECK (estado IN ('invitado','activo','bloqueado','desactivado')),
    pendiente text CHECK (pendiente IN ('invitar','recuperar','bloquear','desbloquear','desactivar')),
    resultado text NOT NULL,
    revocado_hasta bigint NOT NULL DEFAULT 0,
    revision bigint NOT NULL DEFAULT 1,
    actor text NOT NULL CHECK (btrim(actor) <> ''),
    PRIMARY KEY (tenant_id, usuario_id),
    UNIQUE (emisor, sujeto),
    UNIQUE (tenant_id, correo),
    FOREIGN KEY (tenant_id, departamento_id, tipo_departamento)
        REFERENCES pacc.organizacion (tenant_id, nodo_id, tipo),
    CHECK (sujeto IS NOT NULL OR estado IN ('invitado','desactivado'))
);
CREATE INDEX usuarios_por_departamento ON pacc.usuario (tenant_id, departamento_id)
    WHERE estado <> 'desactivado';
ALTER TABLE pacc.usuario ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.usuario TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion))
    WITH CHECK (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT, INSERT (tenant_id,nombre,correo,departamento_id,emisor,estado,pendiente,resultado,actor),
    UPDATE (nombre,departamento_id,sujeto,estado,pendiente,resultado,revocado_hasta,revision,actor)
    ON pacc.usuario TO pacc_app;

-- Antes de fijar contexto solo se resuelve la pareja emisor y sujeto del JWT validado.
CREATE FUNCTION pacc.institucion_usuario(iss text, sub text) RETURNS bigint
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT tenant_id FROM pacc.usuario WHERE emisor=iss AND sujeto=sub
$$;
REVOKE ALL ON FUNCTION pacc.institucion_usuario(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.institucion_usuario(text,text) TO pacc_app;

CREATE FUNCTION pacc.validar_usuario() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'La asignación requiere READ COMMITTED' USING ERRCODE = '0A000';
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.revision <> OLD.revision + 1 OR
        OLD.estado = 'desactivado' AND NEW.estado <> 'desactivado' OR
        OLD.sujeto IS NOT NULL AND OLD.sujeto IS DISTINCT FROM NEW.sujeto OR
        NEW.revocado_hasta < OLD.revocado_hasta) THEN
        RAISE EXCEPTION 'Cambio de usuario incompatible' USING ERRCODE='23514';
    END IF;
    IF NEW.estado <> 'desactivado' THEN
        PERFORM FROM pacc.organizacion WHERE tenant_id=NEW.tenant_id
            AND nodo_id=NEW.departamento_id AND tipo='departamento' AND activa FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Departamento no disponible' USING ERRCODE='23503';
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER validar_usuario BEFORE INSERT OR UPDATE ON pacc.usuario
    FOR EACH ROW EXECUTE FUNCTION pacc.validar_usuario();

CREATE FUNCTION pacc.validar_departamento_usuario() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF OLD.tipo='departamento' AND NOT NEW.activa AND EXISTS (
        SELECT FROM pacc.usuario WHERE tenant_id=OLD.tenant_id
            AND departamento_id=OLD.nodo_id AND estado <> 'desactivado') THEN
        RAISE EXCEPTION 'El departamento tiene usuarios' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER departamento_usuario BEFORE UPDATE OF activa ON pacc.organizacion
    FOR EACH ROW EXECUTE FUNCTION pacc.validar_departamento_usuario();

-- Eventos del ciclo de vida sin nombres, correos, contraseñas, enlaces ni respuestas del IdP.
CREATE TABLE pacc.historial_usuario (
    tenant_id bigint NOT NULL,
    usuario_id bigint NOT NULL,
    revision bigint NOT NULL,
    instante timestamptz NOT NULL DEFAULT clock_timestamp(),
    actor text NOT NULL,
    departamento_id bigint NOT NULL,
    estado text NOT NULL,
    pendiente text,
    resultado text NOT NULL,
    PRIMARY KEY (tenant_id, usuario_id, revision),
    FOREIGN KEY (tenant_id, usuario_id) REFERENCES pacc.usuario
);
CREATE FUNCTION pacc.registrar_usuario() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    INSERT INTO pacc.historial_usuario (tenant_id,usuario_id,revision,actor,departamento_id,estado,pendiente,resultado)
    VALUES (NEW.tenant_id,NEW.usuario_id,NEW.revision,NEW.actor,NEW.departamento_id,
            NEW.estado,NEW.pendiente,NEW.resultado);
    PERFORM pacc.auditar(NEW.tenant_id,NEW.actor,NEW.resultado,'usuario',NEW.usuario_id::text,
        NEW.revision,
        CASE WHEN TG_OP='UPDATE' THEN jsonb_build_object('estado',OLD.estado,
            'departamentoId',OLD.departamento_id,'pendiente',OLD.pendiente) END,
        jsonb_build_object('estado',NEW.estado,'departamentoId',NEW.departamento_id,
            'pendiente',NEW.pendiente));
    RETURN NEW;
END $$;
CREATE TRIGGER historial_usuario AFTER INSERT OR UPDATE ON pacc.usuario
    FOR EACH ROW EXECUTE FUNCTION pacc.registrar_usuario();
REVOKE ALL ON FUNCTION pacc.registrar_usuario(), pacc.validar_usuario(), pacc.validar_departamento_usuario() FROM PUBLIC;

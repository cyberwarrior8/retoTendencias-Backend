-- RF-002 / RF-003. La selección se guarda con la invitación en la partición del usuario.
-- Solo se admite al crear la cuenta. Los cambios de permisos activos siguen pasando por asignar_permisos.
ALTER TABLE pacc.usuario
    ADD COLUMN rol_inicial text,
    ADD COLUMN ambito_inicial text,
    ADD COLUMN permisos_iniciales text[],
    ADD CONSTRAINT acceso_inicial_pendiente CHECK (
        (rol_inicial IS NULL AND permisos_iniciales IS NULL AND ambito_inicial IS NULL) OR
        (estado='invitado' AND rol='sin_rol' AND cardinality(permisos)=0
         AND rol_inicial IS NOT NULL AND permisos_iniciales IS NOT NULL AND ambito_inicial IS NOT NULL)
    );
GRANT INSERT (rol_inicial,permisos_iniciales) ON pacc.usuario TO pacc_app;

CREATE FUNCTION pacc.aplicar_acceso_inicial() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    seleccion jsonb;
    ambito_vigente text;
    evento text;
BEGIN
    IF current_setting('pacc.tenant_id',true) IS DISTINCT FROM NEW.tenant_id::text THEN
        RAISE insufficient_privilege;
    END IF;
    -- La confirmación del proveedor, los reintentos y los reenvíos conservan la selección.
    IF TG_OP='UPDATE' AND NEW.estado='invitado' THEN RETURN NEW; END IF;
    IF NEW.estado <> 'desactivado' THEN
        -- Misma matriz y dependencias de lectura que en asignar_permisos, también al activar.
        SELECT r.ambito INTO ambito_vigente FROM pacc.rol_delegable r
            WHERE r.rol=NEW.rol_inicial AND r.rol <> 'sin_rol'
              AND cardinality(NEW.permisos_iniciales) BETWEEN 1 AND 64
              AND NEW.permisos_iniciales <@ r.permisos
              AND cardinality(NEW.permisos_iniciales) =
                  (SELECT count(DISTINCT p) FROM unnest(NEW.permisos_iniciales) p)
              AND NOT EXISTS (SELECT FROM unnest(NEW.permisos_iniciales) p
                  WHERE NOT (split_part(p,'.',1) || '.consultar') = ANY(NEW.permisos_iniciales))
            FOR SHARE;
    END IF;
    -- El alcance procede de la matriz bloqueada, nunca de la petición ni de un reenvío.
    IF TG_OP='INSERT' THEN NEW.ambito_inicial := ambito_vigente; END IF;
    seleccion := jsonb_build_object('rol',NEW.rol_inicial,'permisos',NEW.permisos_iniciales,
                                     'ambito',NEW.ambito_inicial,'departamentoId',NEW.departamento_id);
    IF TG_OP='INSERT' THEN
        IF NEW.estado <> 'invitado' OR NEW.pendiente IS DISTINCT FROM 'invitar' OR ambito_vigente IS NULL THEN
            RAISE EXCEPTION 'Acceso inicial no delegable' USING ERRCODE='PR003';
        END IF;
        PERFORM pacc.auditar(NEW.tenant_id,NEW.actor,'ACCESO_PREVISTO','permisos',NEW.usuario_id::text,
            NEW.revision,NULL,seleccion);
        RETURN NEW;
    END IF;

    IF NEW.estado='desactivado' THEN
        evento := 'ACCESO_CANCELADO';
    ELSIF OLD.estado='invitado' AND NEW.estado='activo' AND OLD.pendiente IS NULL AND NEW.pendiente IS NULL
          AND OLD.sujeto IS NOT NULL AND NEW.actor=OLD.sujeto AND NEW.resultado='ACCESO_ACTIVADO' THEN
        IF ambito_vigente = OLD.ambito_inicial THEN
            NEW.rol := NEW.rol_inicial;
            NEW.permisos := NEW.permisos_iniciales;
            evento := 'PERMISOS_ASIGNADOS';
        ELSE
            -- Una matriz modificada nunca habilita una selección parcial ni bloquea la cuenta.
            NEW.resultado := 'ACCESO_SIN_ASIGNACION';
            evento := NEW.resultado;
        END IF;
    ELSE
        RAISE EXCEPTION 'Activación incompatible' USING ERRCODE='23514';
    END IF;
    NEW.rol_inicial := NULL;
    NEW.ambito_inicial := NULL;
    NEW.permisos_iniciales := NULL;
    PERFORM pacc.auditar(NEW.tenant_id,NEW.actor,evento,'permisos',NEW.usuario_id::text,NEW.revision,
        jsonb_build_object('accesoInicial',seleccion),
        jsonb_build_object('rol',NEW.rol,'permisos',NEW.permisos,'departamentoId',NEW.departamento_id));
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION pacc.aplicar_acceso_inicial() FROM PUBLIC;
CREATE TRIGGER acceso_inicial BEFORE INSERT OR UPDATE OF estado ON pacc.usuario
    FOR EACH ROW WHEN (NEW.rol_inicial IS NOT NULL OR NEW.permisos_iniciales IS NOT NULL)
    EXECUTE FUNCTION pacc.aplicar_acceso_inicial();

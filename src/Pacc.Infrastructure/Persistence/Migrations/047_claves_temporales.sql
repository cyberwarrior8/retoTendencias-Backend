-- Canal de alta inmutable. Las invitaciones ya emitidas conservan sus enlaces originales.
ALTER TABLE pacc.usuario ADD COLUMN alta_temporal boolean NOT NULL DEFAULT false;
GRANT INSERT (alta_temporal) ON pacc.usuario TO pacc_app;
ALTER TABLE pacc.usuario DROP CONSTRAINT usuario_pendiente_check;
ALTER TABLE pacc.usuario ADD CONSTRAINT usuario_pendiente_check
    CHECK (pendiente IN ('invitar','temporal','recuperar','bloquear','desbloquear','desactivar'));
ALTER TABLE pacc.usuario ADD CONSTRAINT canal_de_alta
    CHECK (pendiente NOT IN ('invitar','temporal')
        OR (estado='invitado' AND alta_temporal=(pendiente='temporal')));

CREATE OR REPLACE FUNCTION pacc.aplicar_acceso_inicial() RETURNS trigger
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
        IF NEW.estado <> 'invitado' OR NEW.pendiente IS DISTINCT FROM
            (CASE WHEN NEW.alta_temporal THEN 'temporal' ELSE 'invitar' END) OR ambito_vigente IS NULL THEN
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

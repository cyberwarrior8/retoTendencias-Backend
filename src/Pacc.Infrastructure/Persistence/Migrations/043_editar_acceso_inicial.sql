-- RF-002 y RF-003. Una edición de la invitación nunca modifica los permisos efectivos.
CREATE FUNCTION pacc.editar_acceso_inicial(
    institucion bigint, objetivo bigint, operador text, esperada bigint, perfil text, acciones text[], ambito_esperado text
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    anterior pacc.usuario;
    alcance text;
    evento text;
    previo jsonb;
    nuevo jsonb;
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.institucion i WHERE i.tenant_id=institucion AND i.activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;

    -- La primera sesión y el administrador se serializan en la misma fila.
    SELECT * INTO anterior FROM pacc.usuario
        WHERE tenant_id=institucion AND usuario_id=objetivo FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    IF anterior.revision IS DISTINCT FROM esperada THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PR001';
    END IF;
    IF anterior.estado <> 'invitado' OR anterior.pendiente IS NOT NULL OR anterior.sujeto IS NULL
        OR anterior.sujeto = operador THEN
        RAISE EXCEPTION 'Invitación no disponible' USING ERRCODE='PR002';
    END IF;

    IF anterior.rol_inicial IS NOT NULL THEN
        previo := jsonb_build_object('rol',anterior.rol_inicial,'permisos',anterior.permisos_iniciales,
            'ambito',anterior.ambito_inicial,'departamentoId',anterior.departamento_id);
    END IF;
    IF perfil='sin_rol' AND ambito_esperado IS NULL AND acciones IS NOT DISTINCT FROM ARRAY[]::text[] THEN
        IF previo IS NULL THEN
            RAISE EXCEPTION 'No hay acceso previsto' USING ERRCODE='PR002';
        END IF;
        evento := 'ACCESO_RETIRADO';
    ELSE
        -- Igual que en 042, el ámbito se obtiene de la matriz y se comprueba otra vez al activar.
        SELECT r.ambito INTO alcance FROM pacc.rol_delegable r
        WHERE r.rol=perfil AND r.rol <> 'sin_rol'
          AND cardinality(acciones) BETWEEN 1 AND 64 AND acciones <@ r.permisos
          AND cardinality(acciones)=(SELECT count(DISTINCT p) FROM unnest(acciones) p)
          AND NOT EXISTS (SELECT FROM unnest(acciones) p
              WHERE NOT (split_part(p,'.',1) || '.consultar') = ANY(acciones))
        FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Acceso inicial no delegable' USING ERRCODE='PR003';
        END IF;
        IF alcance IS DISTINCT FROM ambito_esperado THEN
            RAISE EXCEPTION 'El alcance del rol cambió' USING ERRCODE='PR001';
        END IF;
        evento := CASE WHEN previo IS NULL THEN 'ACCESO_PREVISTO' ELSE 'ACCESO_ACTUALIZADO' END;
        nuevo := jsonb_build_object('rol',perfil,'permisos',acciones,'ambito',alcance,
            'departamentoId',anterior.departamento_id);
    END IF;

    UPDATE pacc.usuario SET
        rol_inicial=CASE WHEN nuevo IS NOT NULL THEN perfil END,
        permisos_iniciales=CASE WHEN nuevo IS NOT NULL THEN acciones END,
        ambito_inicial=alcance, actor=operador, revision=revision+1, resultado=evento
    WHERE tenant_id=institucion AND usuario_id=objetivo;
    PERFORM pacc.auditar(institucion,operador,evento,'permisos',objetivo::text,esperada+1,previo,nuevo);
END $$;
REVOKE ALL ON FUNCTION pacc.editar_acceso_inicial(bigint,bigint,text,bigint,text,text[],text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.editar_acceso_inicial(bigint,bigint,text,bigint,text,text[],text) TO pacc_app;

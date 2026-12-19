-- BE-01-04. Tras la migración 011. Solo los roles de esta matriz se pueden delegar.
CREATE TABLE pacc.rol_delegable (
    rol text PRIMARY KEY,
    ambito text NOT NULL CHECK (ambito IN ('departamento','institucion')),
    permisos text[] NOT NULL
);
INSERT INTO pacc.rol_delegable (rol,ambito,permisos) VALUES
('sin_rol','departamento',ARRAY[]::text[]),
('planificador','departamento',ARRAY[
    'requerimientos.consultar','requerimientos.editar','requerimientos.enviar',
    'catalogo.consultar','techos.consultar','periodos.consultar']),
('director','departamento',ARRAY[
    'requerimientos.consultar','aprobaciones.consultar','aprobaciones.observar',
    'aprobaciones.rechazar','aprobaciones.aprobar_area','techos.consultar','periodos.consultar','usuarios.consultar']),
('presupuesto','institucion',ARRAY[
    'requerimientos.consultar','aprobaciones.consultar','aprobaciones.observar',
    'aprobaciones.rechazar','aprobaciones.aprobar_presupuesto','techos.consultar',
    'techos.administrar','periodos.consultar']),
('autoridad','institucion',ARRAY['planes.consultar','planes.aprobar','planes.publicar']),
('consultor','departamento',ARRAY[
    'usuarios.consultar','requerimientos.consultar','aprobaciones.consultar','catalogo.consultar',
    'techos.consultar','periodos.consultar']),
('auditor','institucion',ARRAY['auditoria.consultar','planes.consultar','requerimientos.consultar']);
GRANT SELECT ON pacc.rol_delegable TO pacc_app;
ALTER TABLE pacc.usuario
    ADD COLUMN rol text NOT NULL DEFAULT 'sin_rol' REFERENCES pacc.rol_delegable,
    ADD COLUMN permisos text[] NOT NULL DEFAULT ARRAY[]::text[];

-- El rol de aplicación no recibe UPDATE de las dos columnas nuevas. La API autoriza al
-- administrador antes de esta llamada. El servicio vuelve a comprobar ámbito, revisión y matriz.
CREATE FUNCTION pacc.asignar_permisos(
    institucion bigint, objetivo bigint, operador text, esperada bigint, perfil text, acciones text[]
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    anterior pacc.usuario;
    disponibles text[];
    codigo_resultado text;
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.institucion i WHERE i.tenant_id=institucion AND i.activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    SELECT * INTO anterior FROM pacc.usuario WHERE tenant_id=institucion AND usuario_id=objetivo FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    IF anterior.sujeto = operador THEN RAISE insufficient_privilege; END IF;
    IF anterior.revision IS DISTINCT FROM esperada THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PR001';
    END IF;
    -- Retirar todo el acceso funcional no requiere habilitar la cuenta ni esperar al IdP.
    -- Se conservan estado, pendiente y el corte de los tokens revocados.
    IF (anterior.estado <> 'activo' OR anterior.pendiente IS NOT NULL) AND NOT (
        perfil IS NOT DISTINCT FROM 'sin_rol' AND acciones IS NOT DISTINCT FROM ARRAY[]::text[]
        AND (anterior.estado='bloqueado' OR anterior.estado='activo' AND anterior.pendiente='recuperar')
    ) THEN
        RAISE EXCEPTION 'Cuenta no disponible' USING ERRCODE='PR002';
    END IF;
    SELECT permisos INTO disponibles FROM pacc.rol_delegable WHERE rol=perfil;
    IF NOT FOUND OR acciones IS NULL OR NOT acciones <@ disponibles OR
        cardinality(acciones) <> (SELECT count(DISTINCT p) FROM unnest(acciones) AS p) OR
        (perfil <> 'sin_rol' AND cardinality(acciones)=0) OR EXISTS (
            SELECT FROM unnest(acciones) AS p
            WHERE NOT (split_part(p,'.',1) || '.consultar') = ANY(acciones)
        ) THEN
        RAISE EXCEPTION 'Permisos no delegables' USING ERRCODE='PR003';
    END IF;

    codigo_resultado := CASE WHEN perfil='sin_rol' THEN 'ROL_REVOCADO' ELSE 'PERMISOS_ASIGNADOS' END;
    UPDATE pacc.usuario SET rol=perfil,permisos=acciones,actor=operador,revision=revision+1,resultado=codigo_resultado
    WHERE tenant_id=institucion AND usuario_id=objetivo;
    PERFORM pacc.auditar(institucion,operador,codigo_resultado,'permisos',objetivo::text,esperada+1,
        jsonb_build_object('rol',anterior.rol,'permisos',anterior.permisos,'departamentoId',anterior.departamento_id),
        jsonb_build_object('rol',perfil,'permisos',acciones,'departamentoId',anterior.departamento_id));
END $$;
REVOKE ALL ON FUNCTION pacc.asignar_permisos(bigint,bigint,text,bigint,text,text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.asignar_permisos(bigint,bigint,text,bigint,text,text[]) TO pacc_app;

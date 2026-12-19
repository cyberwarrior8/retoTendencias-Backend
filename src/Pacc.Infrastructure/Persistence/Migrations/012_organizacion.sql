-- BE-01-05 · Aplicar en una transacción como pacc_migration tras 010 y 011.
-- Cada versión estructural conserva su propio nodo_id. La asignación puede
-- cambiar sin invalidar las referencias a ese nodo.
CREATE TABLE pacc.revision_organizacion (
    tenant_id bigint NOT NULL,
    nodo_id bigint NOT NULL,
    revision bigint NOT NULL CHECK (revision > 0),
    responsable_id bigint,
    PRIMARY KEY (tenant_id,nodo_id,revision),
    FOREIGN KEY (tenant_id,nodo_id) REFERENCES pacc.organizacion,
    FOREIGN KEY (tenant_id,responsable_id) REFERENCES pacc.usuario
);
ALTER TABLE pacc.revision_organizacion ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.revision_organizacion FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
CREATE VIEW pacc.organigrama WITH (security_invoker = true) AS
SELECT n.tenant_id,n.nodo_id,n.tipo,n.codigo,n.nombre,n.padre_id,n.activa,
       r.responsable_id,coalesce(r.revision,1) AS revision
FROM pacc.organizacion n
LEFT JOIN LATERAL (
    SELECT revision,responsable_id FROM pacc.revision_organizacion
    WHERE tenant_id=n.tenant_id AND nodo_id=n.nodo_id ORDER BY revision DESC LIMIT 1
) r ON true;
GRANT SELECT ON pacc.revision_organizacion, pacc.organigrama TO pacc_app;
REVOKE INSERT (tenant_id,tipo,codigo,nombre,padre_id), UPDATE (activa)
    ON pacc.organizacion FROM pacc_app;

-- Bloquear una cuenta por seguridad sigue siendo posible. Para trasladarla
-- o desactivarla hay que escoger antes otro responsable o retirar el vínculo.
CREATE FUNCTION pacc.proteger_responsable() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF (NEW.departamento_id IS DISTINCT FROM OLD.departamento_id OR NEW.estado='desactivado'
        OR NEW.pendiente='desactivar') AND EXISTS (
        SELECT FROM pacc.organigrama n WHERE n.tenant_id=OLD.tenant_id
            AND n.responsable_id=OLD.usuario_id AND n.activa
    ) THEN
        RAISE EXCEPTION 'Responsable asignado' USING ERRCODE='PO003';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER proteger_responsable BEFORE UPDATE ON pacc.usuario
    FOR EACH ROW EXECUTE FUNCTION pacc.proteger_responsable();

-- Ayudante privado. Solo el propietario de gestionar_nodo registra revisiones.
CREATE FUNCTION pacc.registrar_nodo(
    institucion bigint, id bigint, responsable bigint, sujeto text, accion text, anterior pacc.organigrama
) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    nodo pacc.organigrama;
    departamento bigint;
BEGIN
    SELECT * INTO STRICT nodo FROM pacc.organigrama WHERE tenant_id=institucion AND nodo_id=id;
    IF nodo.activa AND responsable IS NOT NULL THEN
        -- La fila del usuario queda protegida hasta confirmar el cambio.
        SELECT u.departamento_id INTO departamento FROM pacc.usuario u
        WHERE u.tenant_id=institucion AND u.usuario_id=responsable
            AND u.estado='activo' AND u.pendiente IS NULL FOR SHARE;
        IF NOT FOUND OR NOT EXISTS (
            SELECT FROM pacc.organizacion d
            WHERE d.tenant_id=institucion AND d.nodo_id=departamento AND d.tipo='departamento' AND d.activa
                AND CASE nodo.tipo
                    WHEN 'direccion' THEN d.padre_id=nodo.nodo_id
                    WHEN 'departamento' THEN d.nodo_id=nodo.nodo_id
                    WHEN 'unidad' THEN d.nodo_id=nodo.padre_id
                    ELSE EXISTS (SELECT FROM pacc.organizacion u WHERE u.tenant_id=institucion
                        AND u.nodo_id=nodo.padre_id AND u.activa AND u.padre_id=d.nodo_id)
                END
        ) THEN
            RAISE EXCEPTION 'Responsable no disponible' USING ERRCODE='PO002';
        END IF;
    END IF;
    nodo.responsable_id := responsable;
    IF anterior.nodo_id=id THEN
        nodo.revision := anterior.revision+1;
    END IF;
    INSERT INTO pacc.revision_organizacion VALUES (institucion,id,nodo.revision,responsable);
    PERFORM pacc.auditar(institucion,sujeto,accion,'organizacion',id::text,
                         nodo.revision,CASE WHEN anterior.nodo_id IS NOT NULL THEN to_jsonb(anterior) END,
                         to_jsonb(nodo));
END $$;

CREATE FUNCTION pacc.gestionar_nodo(
    institucion bigint, sujeto text, objetivo bigint, esperada bigint, clase text,
    clave text, etiqueta text, padre bigint, responsable bigint, cerrar boolean
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    anterior pacc.organigrama;
    hijos pacc.organigrama[];
    hijo pacc.organigrama;
    nuevo bigint;
    nuevo_hijo bigint;
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    -- Serializar las ediciones del mismo organigrama. Cada consulta posterior
    -- observa la versión confirmada por el editor precedente en READ COMMITTED.
    PERFORM FROM pacc.institucion i WHERE i.tenant_id=institucion AND i.activa FOR NO KEY UPDATE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;

    IF objetivo IS NOT NULL THEN
        PERFORM FROM pacc.organizacion WHERE tenant_id=institucion AND nodo_id=objetivo FOR UPDATE;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        SELECT * INTO STRICT anterior FROM pacc.organigrama WHERE tenant_id=institucion AND nodo_id=objetivo;
        IF NOT anterior.activa OR anterior.revision IS DISTINCT FROM esperada THEN
            RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PO001';
        END IF;
        IF NOT cerrar THEN
            IF (clase,clave) IS DISTINCT FROM (anterior.tipo,anterior.codigo) THEN
                RAISE EXCEPTION 'Tipo y código inmutables' USING ERRCODE='PO004';
            END IF;
            IF (etiqueta,padre) IS NOT DISTINCT FROM (anterior.nombre,anterior.padre_id) THEN
                IF responsable IS DISTINCT FROM anterior.responsable_id THEN
                    PERFORM pacc.registrar_nodo(institucion,objetivo,responsable,sujeto,'asignacion',anterior);
                END IF;
                RETURN objetivo;
            END IF;
        END IF;
        IF anterior.tipo='departamento' AND EXISTS (
            SELECT FROM pacc.techo WHERE tenant_id=institucion AND departamento_id=objetivo
        ) THEN
            RAISE EXCEPTION 'El departamento tiene techos' USING ERRCODE='23514';
        END IF;
        -- DB-01-02. Cerrar y recrear los centros y áreas al versionar su unidad.
        -- Una baja, en cambio, debe rechazarse si hay hijos vigentes.
        IF anterior.tipo='unidad' AND NOT cerrar THEN
            SELECT array_agg(n ORDER BY n.nodo_id) INTO hijos FROM pacc.organigrama n
            WHERE n.tenant_id=institucion AND n.padre_id=objetivo AND n.activa;
            IF hijos IS NOT NULL THEN
                FOREACH hijo IN ARRAY hijos LOOP
                    UPDATE pacc.organizacion SET activa=false WHERE tenant_id=institucion AND nodo_id=hijo.nodo_id;
                    PERFORM pacc.registrar_nodo(institucion,hijo.nodo_id,hijo.responsable_id,sujeto,'cierre',hijo);
                END LOOP;
            END IF;
        END IF;
        UPDATE pacc.organizacion SET activa=false WHERE tenant_id=institucion AND nodo_id=objetivo;
        PERFORM pacc.registrar_nodo(institucion,objetivo,anterior.responsable_id,sujeto,'cierre',anterior);
        IF cerrar THEN RETURN objetivo; END IF;
    ELSIF cerrar OR esperada IS NOT NULL THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PO001';
    END IF;

    INSERT INTO pacc.organizacion (tenant_id,tipo,codigo,nombre,padre_id)
    VALUES (institucion,clase,clave,etiqueta,padre) RETURNING nodo_id INTO nuevo;
    PERFORM pacc.registrar_nodo(institucion,nuevo,responsable,sujeto,
        CASE WHEN objetivo IS NULL THEN 'alta' ELSE 'edicion' END,anterior);
    IF hijos IS NOT NULL THEN
        FOREACH hijo IN ARRAY hijos LOOP
            INSERT INTO pacc.organizacion (tenant_id,tipo,codigo,nombre,padre_id)
            VALUES (institucion,hijo.tipo,hijo.codigo,hijo.nombre,nuevo) RETURNING nodo_id INTO nuevo_hijo;
            BEGIN
                PERFORM pacc.registrar_nodo(institucion,nuevo_hijo,hijo.responsable_id,sujeto,'edicion',hijo);
            EXCEPTION WHEN SQLSTATE 'PO002' THEN
                RAISE EXCEPTION 'Responsable incompatible en un nodo subordinado' USING ERRCODE='PO005';
            END;
        END LOOP;
    END IF;
    RETURN nuevo;
END $$;
REVOKE ALL ON FUNCTION pacc.proteger_responsable(),
    pacc.registrar_nodo(bigint,bigint,bigint,text,text,pacc.organigrama),
    pacc.gestionar_nodo(bigint,text,bigint,bigint,text,text,text,bigint,bigint,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.gestionar_nodo(bigint,text,bigint,bigint,text,text,text,bigint,bigint,boolean)
    TO pacc_app;

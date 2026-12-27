-- Alta institucional independiente de los perfiles delegables y del organigrama.
-- El identificador aleatorio precede a la llamada al proveedor. Permite reanudar
-- la misma alta si el proveedor respondió pero la transacción no pudo confirmarse.
LOCK TABLE pacc.institucion IN SHARE ROW EXCLUSIVE MODE;
CREATE TABLE pacc.administrador_inicial (
    tenant_id bigint PRIMARY KEY REFERENCES pacc.institucion,
    cuenta text NOT NULL DEFAULT ('pacc-admin-' || gen_random_uuid()),
    nombre text,
    correo text,
    emisor text,
    sujeto text,
    activo boolean NOT NULL DEFAULT false,
    revision bigint NOT NULL DEFAULT 0,
    CHECK (revision >= 0 AND ((revision=0 AND sujeto IS NULL AND NOT activo)
           OR (revision>0 AND sujeto IS NOT NULL AND nombre IS NOT NULL AND correo IS NOT NULL AND emisor IS NOT NULL)))
) PARTITION BY LIST (tenant_id);
CREATE INDEX administrador_identidad ON pacc.administrador_inicial(emisor,sujeto);
ALTER TABLE pacc.administrador_inicial ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON pacc.administrador_inicial FROM PUBLIC,pacc_app;
DO $$
DECLARE espacio text; id bigint;
BEGIN
    -- Para las altas futuras pacc.crear_espacio ya recorre todas las tablas particionadas.
    FOR id IN SELECT tenant_id FROM pacc.institucion LOOP
        espacio := 'institucion_' || id;
        EXECUTE format('CREATE TABLE %I.administrador_inicial PARTITION OF pacc.administrador_inicial
                        FOR VALUES IN (%L)',espacio,id);
        EXECUTE format('ALTER TABLE %I.administrador_inicial ENABLE ROW LEVEL SECURITY',espacio);
    END LOOP;
END $$;

-- El registro global nunca devuelve los datos personales del administrador.
CREATE FUNCTION pacc.estado_administradores() RETURNS TABLE(tenant_id bigint,activo boolean,revision bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT a.tenant_id,a.activo,a.revision FROM pacc.administrador_inicial a
    WHERE current_setting('pacc.tenant_id',true)='0' AND a.revision>0
$$;

CREATE FUNCTION pacc.iniciar_administrador(id bigint,esperada bigint,reservar boolean)
RETURNS TABLE(cuenta text,nombre text,correo text,emisor text,sujeto text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE actual pacc.administrador_inicial%ROWTYPE;
BEGIN
    IF current_setting('pacc.tenant_id',true) IS DISTINCT FROM '0' THEN RAISE insufficient_privilege; END IF;
    PERFORM FROM pacc.institucion i WHERE i.tenant_id=id AND i.activa FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    IF reservar THEN
        INSERT INTO pacc.administrador_inicial (tenant_id) VALUES (id) ON CONFLICT DO NOTHING;
    END IF;
    SELECT * INTO actual FROM pacc.administrador_inicial a WHERE a.tenant_id=id FOR UPDATE;
    IF actual.activo OR COALESCE(actual.revision,0) IS DISTINCT FROM esperada OR EXISTS (
        SELECT FROM pacc.usuario u WHERE u.tenant_id=id AND u.rol='administrador'
            AND u.estado IN ('activo','invitado')
    ) THEN
        RAISE EXCEPTION 'Revise el administrador actual' USING ERRCODE='PI001';
    END IF;
    RETURN QUERY SELECT actual.cuenta,actual.nombre,actual.correo,actual.emisor,actual.sujeto;
END $$;

CREATE FUNCTION pacc.confirmar_administrador(id bigint,esperada bigint,operador text,
    persona text,direccion text,iss text,sub text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF current_setting('pacc.tenant_id',true) IS DISTINCT FROM '0' THEN RAISE insufficient_privilege; END IF;
    IF EXISTS (SELECT FROM pacc.directorio_identidad WHERE emisor=iss AND sujeto=sub)
        OR EXISTS (SELECT FROM pacc.administrador_inicial WHERE emisor=iss AND sujeto=sub AND tenant_id<>id) THEN
        RAISE EXCEPTION 'Cuenta en uso' USING ERRCODE='PI001';
    END IF;
    UPDATE pacc.administrador_inicial a
        SET nombre=persona,correo=direccion,emisor=iss,sujeto=sub,revision=esperada+1
        WHERE a.tenant_id=id AND NOT a.activo AND a.revision=esperada AND
            (esperada=0 OR (a.correo=direccion AND a.emisor=iss AND a.sujeto=sub AND a.nombre=persona));
    IF NOT FOUND THEN RAISE EXCEPTION 'Revise el administrador actual' USING ERRCODE='PI001'; END IF;
    PERFORM pacc.auditar(id,operador,CASE WHEN esperada=0 THEN 'alta' ELSE 'restablecimiento_solicitado' END,
        'administrador_inicial',id::text,esperada+1,NULL,jsonb_build_object('estado','pendiente'));
END $$;

CREATE FUNCTION pacc.registrar_emision_administrador(id bigint,esperada bigint,operador text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF current_setting('pacc.tenant_id',true) IS DISTINCT FROM '0' OR NOT EXISTS (
        SELECT FROM pacc.administrador_inicial a WHERE a.tenant_id=id AND a.revision=esperada AND NOT a.activo
    ) THEN RAISE insufficient_privilege; END IF;
    PERFORM pacc.auditar(id,operador,'clave_emitida','administrador_inicial',id::text,esperada,
        NULL,jsonb_build_object('estado','pendiente'));
END $$;

CREATE FUNCTION pacc.institucion_administrador(iss text,sub text) RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT a.tenant_id FROM pacc.administrador_inicial a JOIN pacc.institucion i USING (tenant_id)
    WHERE a.emisor=iss AND a.sujeto=sub AND i.activa
$$;
-- Serializa la comprobación en el proveedor con los restablecimientos pendientes.
CREATE FUNCTION pacc.administrador_activo(id bigint,iss text,sub text) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT activo FROM pacc.administrador_inicial
    WHERE tenant_id=id AND emisor=iss AND sujeto=sub AND current_setting('pacc.tenant_id',true)=id::text
    FOR UPDATE
$$;
CREATE FUNCTION pacc.activar_administrador(id bigint,iss text,sub text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE siguiente bigint;
BEGIN
    IF current_setting('pacc.tenant_id',true) IS DISTINCT FROM id::text THEN RAISE insufficient_privilege; END IF;
    UPDATE pacc.administrador_inicial SET activo=true, revision=revision+1
        WHERE tenant_id=id AND emisor=iss AND sujeto=sub AND NOT activo RETURNING revision INTO siguiente;
    IF FOUND THEN
        PERFORM pacc.auditar(id,sub,'activacion','administrador_inicial',id::text,siguiente,
            jsonb_build_object('estado','pendiente'),jsonb_build_object('estado','activo'));
        RETURN true;
    END IF;
    RETURN EXISTS(SELECT FROM pacc.administrador_inicial WHERE tenant_id=id AND emisor=iss AND sujeto=sub AND activo);
END $$;
REVOKE ALL ON FUNCTION pacc.estado_administradores(),pacc.iniciar_administrador(bigint,bigint,boolean),
    pacc.confirmar_administrador(bigint,bigint,text,text,text,text,text),
    pacc.registrar_emision_administrador(bigint,bigint,text),
    pacc.institucion_administrador(text,text),pacc.administrador_activo(bigint,text,text),
    pacc.activar_administrador(bigint,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.estado_administradores(),pacc.iniciar_administrador(bigint,bigint,boolean),
    pacc.confirmar_administrador(bigint,bigint,text,text,text,text,text),
    pacc.registrar_emision_administrador(bigint,bigint,text),
    pacc.institucion_administrador(text,text),pacc.administrador_activo(bigint,text,text),
    pacc.activar_administrador(bigint,text,text) TO pacc_app;

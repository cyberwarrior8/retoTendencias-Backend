-- BE-07-04. Ampliar el catálogo de permisos no modifica las autorizaciones ya concedidas.
UPDATE pacc.rol_delegable SET permisos=array_append(permisos,'compras.adjuntar') WHERE rol='compras';
ALTER TABLE pacc.expediente ADD COLUMN carpeta_objetos uuid NOT NULL DEFAULT gen_random_uuid(),
    ADD UNIQUE (tenant_id,carpeta_objetos);

CREATE TABLE pacc.carga_documento (
    tenant_id bigint NOT NULL,
    expediente_id bigint NOT NULL,
    documento_id uuid NOT NULL CHECK (documento_id<>'00000000-0000-0000-0000-000000000000'),
    operacion uuid NOT NULL CHECK (operacion<>'00000000-0000-0000-0000-000000000000'),
    carga_id bigint GENERATED ALWAYS AS IDENTITY,
    sujeto text NOT NULL CHECK (btrim(sujeto)<>''),
    previa bigint NOT NULL CHECK (previa>=0),
    nombre text NOT NULL CHECK (length(nombre) BETWEEN 5 AND 120),
    longitud integer NOT NULL CHECK (longitud BETWEEN 1 AND 5000000),
    sha256 text NOT NULL CHECK (sha256 ~ '^[A-F0-9]{64}$'),
    desde date,
    hasta date CHECK (hasta>=desde),
    creada timestamptz NOT NULL DEFAULT clock_timestamp(),
    estado text NOT NULL DEFAULT 'pendiente',
    version_objeto text,
    confirmada timestamptz,
    PRIMARY KEY (tenant_id,operacion),
    UNIQUE (tenant_id,carga_id),
    FOREIGN KEY (tenant_id,expediente_id) REFERENCES pacc.expediente,
    CHECK (estado IN ('pendiente','transfiriendo','incompleta','por_confirmar','confirmada')),
    CHECK ((estado IN ('por_confirmar','confirmada')) = (version_objeto IS NOT NULL)),
    CHECK (version_objeto IS NULL OR (btrim(version_objeto)<>'' AND version_objeto<>'null')),
    CHECK ((estado='confirmada') = (confirmada IS NOT NULL))
);
CREATE INDEX cargas_expediente ON pacc.carga_documento(tenant_id,expediente_id,carga_id DESC);
CREATE UNIQUE INDEX una_version_confirmada ON pacc.carga_documento(tenant_id,expediente_id,documento_id,previa)
    WHERE estado='confirmada';
CREATE UNIQUE INDEX un_objeto_por_version ON pacc.carga_documento(tenant_id,expediente_id,documento_id,version_objeto)
    WHERE version_objeto IS NOT NULL;
ALTER TABLE pacc.carga_documento ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.carga_documento FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.carga_documento TO pacc_app;
CREATE TRIGGER conservar BEFORE DELETE OR TRUNCATE ON pacc.carga_documento
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento();
CREATE TRIGGER conservar_confirmada BEFORE UPDATE ON pacc.carga_documento
    FOR EACH ROW WHEN (OLD.estado='confirmada') EXECUTE FUNCTION pacc.conservar_requerimiento();

CREATE FUNCTION pacc.exigir_documentos(t bigint,e bigint,actor text,escritura boolean) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    PERFORM pacc.exigir_compras(t,actor,false);
    IF escritura AND NOT EXISTS (SELECT FROM pacc.usuario u WHERE u.tenant_id=t AND u.sujeto=exigir_documentos.actor
            AND 'compras.adjuntar'=ANY(u.permisos)) THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.expediente WHERE tenant_id=t AND expediente_id=e;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
END $$;

CREATE FUNCTION pacc.abrir_carga(t bigint,e bigint,actor text,doc uuid,op uuid,esperada bigint,
    archivo text,bytes integer,huella text,inicio date,fin date) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE anterior pacc.carga_documento;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('carga:'||t::text||':'||op::text,0));
    PERFORM pacc.exigir_documentos(t,e,actor,true);
    SELECT * INTO anterior FROM pacc.carga_documento WHERE tenant_id=t AND operacion=op;
    IF FOUND THEN
        IF (anterior.expediente_id,anterior.sujeto,anterior.documento_id,anterior.previa,anterior.nombre,
            anterior.longitud,anterior.sha256,anterior.desde,anterior.hasta) IS DISTINCT FROM
           (e,actor,doc,esperada,archivo,bytes,huella,inicio,fin) THEN
            RAISE EXCEPTION 'Otra intención' USING ERRCODE='PH001';
        END IF;
        RETURN;
    END IF;
    PERFORM FROM pacc.expediente WHERE tenant_id=t AND expediente_id=e FOR UPDATE;
    IF esperada IS DISTINCT FROM (SELECT coalesce(max(previa)+1,0) FROM pacc.carga_documento
            WHERE tenant_id=t AND expediente_id=e AND documento_id=doc AND estado='confirmada') THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PH003';
    END IF;
    INSERT INTO pacc.carga_documento(tenant_id,expediente_id,documento_id,operacion,sujeto,previa,
        nombre,longitud,sha256,desde,hasta) VALUES(t,e,doc,op,actor,esperada,archivo,bytes,huella,inicio,fin);
    PERFORM pacc.auditar(t,actor,'RegistrarCarga','carga_documento',op::text,1,NULL,
        jsonb_build_object('expedienteId',e,'documentoId',doc,'revision',esperada));
END $$;

-- Ninguna transacción permanece abierta durante una llamada a MinIO.
CREATE FUNCTION pacc.avanzar_carga(t bigint,e bigint,actor text,op uuid,paso text,almacen text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE carga pacc.carga_documento;
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    -- Solo el resultado técnico del PUT ya autorizado se conserva aunque entretanto se retire el permiso.
    -- No habilita lectura, publicación ni un nuevo PUT.
    IF paso='resultado' THEN
        UPDATE pacc.carga_documento SET estado=CASE WHEN almacen IS NULL THEN 'incompleta' ELSE 'por_confirmar' END,
            version_objeto=almacen
        WHERE tenant_id=t AND expediente_id=e AND operacion=op AND sujeto=actor AND estado='transfiriendo';
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        RETURN;
    END IF;
    PERFORM pacc.exigir_documentos(t,e,actor,true);
    PERFORM FROM pacc.expediente WHERE tenant_id=t AND expediente_id=e FOR UPDATE;
    SELECT * INTO STRICT carga FROM pacc.carga_documento
        WHERE tenant_id=t AND expediente_id=e AND operacion=op AND sujeto=actor FOR UPDATE;
    IF paso='confirmar' AND carga.estado='confirmada' THEN RETURN; END IF;
    IF carga.previa IS DISTINCT FROM (SELECT coalesce(max(previa)+1,0) FROM pacc.carga_documento
        WHERE tenant_id=t AND expediente_id=e AND documento_id=carga.documento_id AND estado='confirmada') THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PH003';
    END IF;
    IF paso='iniciar' AND carga.estado='pendiente' THEN
        UPDATE pacc.carga_documento SET estado='transfiriendo' WHERE tenant_id=t AND operacion=op;
    ELSIF paso='confirmar' AND carga.estado='por_confirmar' AND carga.version_objeto=almacen THEN
        UPDATE pacc.carga_documento SET estado='confirmada',confirmada=clock_timestamp()
        WHERE tenant_id=t AND operacion=op;
        PERFORM pacc.auditar(t,actor,'AdjuntarDocumento','documento',carga.documento_id::text,carga.previa+1,
            NULL,jsonb_build_object('expedienteId',e,'referenciaOperacion',op,'revision',carga.previa+1));
    ELSE
        RAISE EXCEPTION 'Estado incompatible' USING ERRCODE='PD401';
    END IF;
END $$;
REVOKE ALL ON FUNCTION pacc.exigir_documentos(bigint,bigint,text,boolean),
    pacc.abrir_carga(bigint,bigint,text,uuid,uuid,bigint,text,integer,text,date,date),
    pacc.avanzar_carga(bigint,bigint,text,uuid,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.exigir_documentos(bigint,bigint,text,boolean),
    pacc.abrir_carga(bigint,bigint,text,uuid,uuid,bigint,text,integer,text,date,date),
    pacc.avanzar_carga(bigint,bigint,text,uuid,text,text) TO pacc_app;

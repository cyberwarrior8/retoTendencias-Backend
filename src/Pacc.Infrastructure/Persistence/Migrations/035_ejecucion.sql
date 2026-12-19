-- BE-07-01. Los límites se aplican a cada vínculo. La orden consume la solicitud,
-- el contrato consume la orden. Nunca se suman ambos como gasto independiente.
CREATE TABLE pacc.vinculo_ejecucion (
    tipo text NOT NULL,
    origen text NOT NULL,
    con_cantidad boolean NOT NULL,
    PRIMARY KEY (tipo,origen)
);
INSERT INTO pacc.vinculo_ejecucion VALUES ('orden','solicitud',true),('contrato','orden',true);
CREATE TABLE pacc.registro_ejecucion (
    tenant_id bigint NOT NULL,
    registro_id bigint GENERATED ALWAYS AS IDENTITY,
    solicitud_id bigint NOT NULL,
    expediente_id bigint NOT NULL,
    tipo text NOT NULL,
    numero text NOT NULL CHECK (numero COLLATE "C" ~ '^[A-Z0-9][A-Z0-9._/-]{0,49}$'),
    clase_origen text NOT NULL,
    origen_id bigint,
    moneda text NOT NULL CHECK (moneda COLLATE "C" ~ '^[A-Z]{3}$'),
    importe numeric(18,2) NOT NULL CHECK (importe>0 AND importe<>'NaN'::numeric),
    cantidad numeric(30,4) CHECK (cantidad>0 AND cantidad<>'NaN'::numeric),
    fecha date NOT NULL,
    operacion uuid NOT NULL CHECK (operacion<>'00000000-0000-0000-0000-000000000000'),
    usuario_id bigint NOT NULL,
    sujeto text NOT NULL,
    creado timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,registro_id),
    UNIQUE (tenant_id,tipo,numero),
    UNIQUE (tenant_id,operacion),
    UNIQUE (tenant_id,solicitud_id,expediente_id,tipo,registro_id),
    CHECK ((origen_id IS NULL)=(clase_origen='solicitud')),
    FOREIGN KEY (tipo,clase_origen) REFERENCES pacc.vinculo_ejecucion,
    FOREIGN KEY (tenant_id,usuario_id) REFERENCES pacc.usuario,
    FOREIGN KEY (tenant_id,solicitud_id,expediente_id)
        REFERENCES pacc.solicitud_compra(tenant_id,solicitud_id,expediente_id),
    FOREIGN KEY (tenant_id,solicitud_id,expediente_id,clase_origen,origen_id)
        REFERENCES pacc.registro_ejecucion(tenant_id,solicitud_id,expediente_id,tipo,registro_id)
);
CREATE INDEX registros_origen ON pacc.registro_ejecucion(tenant_id,solicitud_id,origen_id);
ALTER TABLE pacc.registro_ejecucion ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.registro_ejecucion FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.registro_ejecucion
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_requerimiento();

CREATE VIEW pacc.cabecera_ejecucion WITH (security_invoker=true) AS
    SELECT s.tenant_id,s.solicitud_id,s.expediente_id,p.proceso_id,p.version_id,p.grupo_id,
        p.ejercicio_id,e.anio,g.codigo_unidad,g.moneda,g.importe,
        (SELECT sum(CASE o.trimestre WHEN 1 THEN d.cantidad_t1 WHEN 2 THEN d.cantidad_t2
                        WHEN 3 THEN d.cantidad_t3 WHEN 4 THEN d.cantidad_t4 END)
            FROM pacc.origen_plan o JOIN pacc.linea_requerimiento d
                USING (tenant_id,ejercicio_id,requerimiento_id,revision,linea_id)
            WHERE (o.tenant_id,o.version_id,o.grupo_id)=(p.tenant_id,p.version_id,p.grupo_id))::numeric(30,4) AS cantidad
    FROM pacc.solicitud_compra s JOIN pacc.proceso_compra p USING (tenant_id,proceso_id)
    JOIN pacc.grupo_plan g USING (tenant_id,ejercicio_id,periodo_id,version_id,grupo_id)
    JOIN pacc.ejercicio e USING (tenant_id,ejercicio_id)
    WHERE p.estado='iniciado';
GRANT SELECT ON pacc.registro_ejecucion,pacc.cabecera_ejecucion TO pacc_app;

CREATE FUNCTION pacc.registrar_ejecucion(t bigint,actor text,sol bigint,carpeta bigint,clase text,
    nro text,padre bigint,divisa text,monto numeric,unidades numeric,dia date,op uuid)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    cab pacc.cabecera_ejecucion;
    anterior pacc.registro_ejecucion;
    origen pacc.registro_ejecucion;
    tipo_padre text := 'solicitud';
    requiere_cantidad boolean;
    limite numeric;
    maximo numeric;
    utilizado numeric;
    entregado numeric;
    persona bigint;
    id bigint;
BEGIN
    IF t IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM t::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('ejecucion:'||t::text||':'||op::text,0));
    PERFORM FROM pacc.solicitud_compra WHERE tenant_id=t AND solicitud_id=sol AND expediente_id=carpeta FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    PERFORM pacc.exigir_compras(t,actor,true);
    SELECT usuario_id INTO STRICT persona FROM pacc.usuario u WHERE u.tenant_id=t AND u.sujeto=registrar_ejecucion.actor;
    SELECT * INTO anterior FROM pacc.registro_ejecucion WHERE tenant_id=t AND operacion=op;
    IF FOUND THEN
        IF (anterior.sujeto,anterior.solicitud_id,anterior.tipo,anterior.numero,anterior.origen_id,
            anterior.moneda,anterior.importe,anterior.cantidad,anterior.fecha) IS DISTINCT FROM
            (actor,sol,clase,nro,padre,divisa,monto,unidades,dia)
        THEN RAISE EXCEPTION 'Referencia reutilizada' USING ERRCODE='PH001'; END IF;
        RETURN anterior.registro_id;
    END IF;
    SELECT * INTO cab FROM pacc.cabecera_ejecucion WHERE tenant_id=t AND solicitud_id=sol;
    IF NOT FOUND OR cab.cantidad IS NULL THEN RAISE EXCEPTION 'Sin origen' USING ERRCODE='PC607'; END IF;
    IF divisa IS DISTINCT FROM cab.moneda THEN RAISE EXCEPTION 'Moneda incompatible' USING ERRCODE='PE701'; END IF;
    limite:=cab.importe;
    maximo:=cab.cantidad;
    IF padre IS NOT NULL THEN
        SELECT * INTO origen FROM pacc.registro_ejecucion
            WHERE tenant_id=t AND solicitud_id=sol AND expediente_id=carpeta AND registro_id=padre;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        tipo_padre:=origen.tipo;
        limite:=origen.importe;
        maximo:=origen.cantidad;
    END IF;
    SELECT con_cantidad INTO requiere_cantidad FROM pacc.vinculo_ejecucion v
        WHERE v.tipo=clase AND v.origen=tipo_padre;
    IF NOT FOUND OR EXISTS (SELECT FROM pacc.registro_ejecucion r WHERE r.tenant_id=t AND r.solicitud_id=sol
            AND r.origen_id IS NOT DISTINCT FROM padre AND r.tipo<>clase)
    THEN RAISE EXCEPTION 'Origen incompatible' USING ERRCODE='PE702'; END IF;
    IF dia IS NULL OR extract(year FROM dia)<>cab.anio OR dia<origen.fecha THEN
        RAISE EXCEPTION 'Fecha incompatible' USING ERRCODE='PE703';
    END IF;
    SELECT coalesce(sum(importe),0),coalesce(sum(cantidad),0) INTO utilizado,entregado
        FROM pacc.registro_ejecucion WHERE tenant_id=t AND solicitud_id=sol AND origen_id IS NOT DISTINCT FROM padre;
    IF EXISTS (SELECT FROM pacc.registro_ejecucion WHERE tenant_id=t AND tipo=clase AND numero=nro)
    THEN RAISE EXCEPTION 'Número repetido' USING ERRCODE='PE704'; END IF;
    IF monto IS NULL OR monto<=0 OR scale(monto)>2 OR monto+utilizado>limite THEN
        RAISE EXCEPTION 'Importe fuera de límite' USING ERRCODE='PE705';
    END IF;
    IF requiere_cantidad IS DISTINCT FROM (unidades IS NOT NULL)
        OR (requiere_cantidad AND (maximo IS NULL OR unidades<=0 OR scale(unidades)>4 OR unidades+entregado>maximo))
    THEN RAISE EXCEPTION 'Cantidad fuera de límite' USING ERRCODE='PE706'; END IF;
    BEGIN
        INSERT INTO pacc.registro_ejecucion(tenant_id,solicitud_id,expediente_id,tipo,numero,clase_origen,
            origen_id,moneda,importe,cantidad,fecha,operacion,usuario_id,sujeto)
        VALUES(t,sol,carpeta,clase,nro,tipo_padre,padre,divisa,monto,unidades,dia,op,persona,actor)
        RETURNING registro_id INTO STRICT id;
    EXCEPTION WHEN unique_violation THEN
        RAISE EXCEPTION 'Número repetido' USING ERRCODE='PE704';
    END;
    PERFORM pacc.auditar(t,actor,'Registrar'||initcap(clase),'registro_ejecucion',id::text,1,NULL,
        jsonb_build_object('estado','creado','revision',1,'ejercicioId',cab.ejercicio_id,'solicitudId',sol,
            'expedienteId',carpeta,'origenId',padre,'referenciaOperacion',op,'monto',monto,'moneda',divisa));
    RETURN id;
END $$;
REVOKE ALL ON FUNCTION pacc.registrar_ejecucion(bigint,text,bigint,bigint,text,text,bigint,text,numeric,numeric,date,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.registrar_ejecucion(bigint,text,bigint,bigint,text,text,bigint,text,numeric,numeric,date,uuid) TO pacc_app;

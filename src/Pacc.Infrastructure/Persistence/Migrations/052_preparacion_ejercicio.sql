-- RF-001 y RN-001. La preparación crea un ejercicio, sin cambiar la configuración vigente.
ALTER FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea)
    RENAME TO gestionar_institucion_051;
REVOKE EXECUTE ON FUNCTION pacc.gestionar_institucion_051(text,bigint,text,bigint,jsonb,bytea) FROM pacc_app;

CREATE FUNCTION pacc.gestionar_institucion(
    accion text, objetivo bigint, sujeto text, esperada bigint, datos jsonb, logo bytea
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    inst pacc.institucion;
    actual pacc.configuracion;
    siguiente pacc.ejercicio;
    nueva pacc.configuracion;
BEGIN
    IF accion IN ('alta','estado') THEN
        RETURN pacc.gestionar_institucion_051(accion,objetivo,sujeto,esperada,datos,logo);
    END IF;
    IF objetivo IS NULL OR coalesce(current_setting('pacc.tenant_id',true),'') NOT IN ('0',objetivo::text) THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('catalogo:' || objetivo::text,0));
    SELECT * INTO inst FROM pacc.institucion WHERE tenant_id=objetivo FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    IF NOT inst.activa THEN RAISE insufficient_privilege; END IF;
    SELECT * INTO actual FROM pacc.configuracion WHERE tenant_id=objetivo AND vigente FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    IF actual.revision IS DISTINCT FROM esperada THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PI001';
    END IF;
    IF accion='edicion' THEN
        IF (datos->>'anio')::int IS DISTINCT FROM actual.anio_ejercicio THEN
            RAISE EXCEPTION 'Cambie el ejercicio en su operación específica' USING ERRCODE='PI007';
        END IF;
        RETURN pacc.gestionar_institucion_051(accion,objetivo,sujeto,esperada,datos,logo);
    ELSIF accion='preparar' THEN
        IF (datos->>'anio')::int IS DISTINCT FROM actual.anio_ejercicio+1
           OR actual.anio_ejercicio=9999 THEN
            RAISE EXCEPTION 'Solo se prepara el ejercicio siguiente' USING ERRCODE='PI007';
        END IF;
        IF coalesce(datos->>'moneda','') NOT IN ('DOP','USD') THEN
            RAISE EXCEPTION 'Moneda no admitida' USING ERRCODE='PI006';
        END IF;
        IF EXISTS (SELECT FROM pacc.ejercicio WHERE tenant_id=objetivo AND anio=actual.anio_ejercicio+1) THEN
            RAISE EXCEPTION 'Ejercicio ya preparado' USING ERRCODE='PI008';
        END IF;
        IF datos->>'moneda'<>actual.moneda_ejercicio AND EXISTS (SELECT FROM pacc.insumo WHERE tenant_id=objetivo) THEN
            RAISE EXCEPTION 'Moneda incompatible con el catálogo' USING ERRCODE='PI005';
        END IF;
        INSERT INTO pacc.ejercicio(tenant_id,anio,moneda)
        VALUES (objetivo,actual.anio_ejercicio+1,datos->>'moneda') RETURNING * INTO siguiente;
        PERFORM pacc.auditar(objetivo,sujeto,'preparar','ejercicio',siguiente.ejercicio_id::text,1,
            NULL,jsonb_build_object('anio',siguiente.anio,'moneda',siguiente.moneda,'vigente',false));
    ELSIF accion='establecer_vigente' THEN
        SELECT * INTO siguiente FROM pacc.ejercicio
            WHERE tenant_id=objetivo AND ejercicio_id=(datos->>'ejercicioId')::bigint FOR SHARE;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        IF siguiente.anio<>actual.anio_ejercicio+1 THEN
            RAISE EXCEPTION 'El ejercicio no es el siguiente' USING ERRCODE='PI007';
        END IF;
        IF siguiente.moneda<>actual.moneda_ejercicio AND EXISTS (SELECT FROM pacc.insumo WHERE tenant_id=objetivo) THEN
            RAISE EXCEPTION 'Moneda incompatible con el catálogo' USING ERRCODE='PI005';
        END IF;
        -- Copiar las referencias, sin volver a serializar parámetros ni duplicar el logo.
        UPDATE pacc.configuracion SET vigente=false WHERE tenant_id=objetivo AND vigente;
        INSERT INTO pacc.configuracion(tenant_id,revision,ejercicio_id,parametros,logo_ref)
        VALUES (objetivo,actual.revision+1,siguiente.ejercicio_id,actual.parametros,actual.logo_ref)
        RETURNING * INTO nueva;
        INSERT INTO pacc.historial_institucion(tenant_id,revision,sujeto,accion,anterior,posterior)
        VALUES (objetivo,nueva.revision,sujeto,'edicion',to_jsonb(inst)||to_jsonb(actual),to_jsonb(inst)||to_jsonb(nueva));
        PERFORM pacc.auditar(objetivo,sujeto,accion,'ejercicio',siguiente.ejercicio_id::text,2,
            jsonb_build_object('anio',actual.anio_ejercicio,'moneda',actual.moneda_ejercicio),
            jsonb_build_object('anio',siguiente.anio,'moneda',siguiente.moneda,'vigente',true));
    ELSE
        RAISE insufficient_privilege;
    END IF;
    RETURN objetivo;
END $$;
REVOKE ALL ON FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea) TO pacc_app;

-- El año del presupuesto es el del ejercicio elegido, independientemente de la fecha de captura.
CREATE OR REPLACE FUNCTION pacc.gestionar_periodo(institucion bigint, sujeto text, accion text, objetivo bigint,
    esperada bigint, ejercicio bigint, inicio date, fin date, motivo text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    previa pacc.periodo;
    guardada pacc.periodo;
    fiscal smallint;
    momento timestamptz;
    vigente text;
BEGIN
    IF institucion IS NULL OR current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    PERFORM FROM pacc.institucion i WHERE i.tenant_id=institucion AND i.activa FOR SHARE;
    IF NOT FOUND THEN RAISE insufficient_privilege; END IF;
    IF accion='crear' AND objetivo IS NULL AND esperada IS NULL THEN
        SELECT e.anio INTO fiscal FROM pacc.ejercicio e
        WHERE e.tenant_id=institucion AND e.ejercicio_id=ejercicio FOR SHARE;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        IF inicio IS NULL OR fin IS NULL OR inicio>fin OR
           extract(year FROM inicio)<greatest(1,fiscal-1) OR extract(year FROM fin)>fiscal THEN
            RAISE EXCEPTION 'Fechas fuera del ejercicio' USING ERRCODE='PP004';
        END IF;
        INSERT INTO pacc.periodo(tenant_id,ejercicio_id,desde,hasta)
            VALUES (institucion,ejercicio,inicio,fin) RETURNING * INTO guardada;
    ELSE
        SELECT * INTO previa FROM pacc.periodo WHERE tenant_id=institucion AND periodo_id=objetivo FOR UPDATE;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        IF previa.revision IS DISTINCT FROM esperada THEN
            RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PP001';
        END IF;
        momento := clock_timestamp();
        vigente := pacc.estado_periodo(previa.estado,previa.desde,previa.hasta,momento);
        IF accion IS NULL OR NOT accion=ANY(pacc.acciones_periodo(vigente))
           OR NOT pacc.en_plazo(previa.desde,previa.hasta,momento)
           OR motivo IS NULL OR motivo !~ '[^[:space:]]' OR length(motivo)>500 THEN
            RAISE EXCEPTION 'Cambio de estado no permitido' USING ERRCODE='PP002';
        END IF;
        UPDATE pacc.periodo SET revision=revision+1,
            estado=CASE accion WHEN 'suspender' THEN 'suspendido' ELSE 'abierto' END
        WHERE tenant_id=institucion AND periodo_id=objetivo RETURNING * INTO guardada;
    END IF;
    momento := coalesce(momento,clock_timestamp());
    PERFORM pacc.auditar(institucion,sujeto,accion,'periodo',guardada.periodo_id::text,guardada.revision,
        CASE WHEN previa.periodo_id IS NOT NULL THEN to_jsonb(previa) || jsonb_build_object('estado',vigente) END,
        to_jsonb(guardada) || jsonb_build_object('estado',
            pacc.estado_periodo(guardada.estado,guardada.desde,guardada.hasta,momento))
            || CASE WHEN previa.periodo_id IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('motivo',btrim(motivo)) END);
    RETURN guardada.periodo_id;
END $$;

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
        -- Serializar solo las altas del mismo ejercicio. La consulta posterior al bloqueo
        -- ve el alta que acaba de confirmar la otra sesión en READ COMMITTED.
        SELECT e.anio INTO fiscal FROM pacc.ejercicio e
        WHERE e.tenant_id=institucion AND e.ejercicio_id=ejercicio FOR NO KEY UPDATE;
        IF NOT FOUND THEN RAISE no_data_found; END IF;
        IF inicio IS NULL OR fin IS NULL OR inicio>fin OR
           extract(year FROM inicio)<greatest(1,fiscal-1) OR extract(year FROM fin)>fiscal THEN
            RAISE EXCEPTION 'Fechas fuera del ejercicio' USING ERRCODE='PP004';
        END IF;
        SELECT * INTO previa FROM pacc.periodo
        WHERE tenant_id=institucion AND ejercicio_id=ejercicio AND desde<=fin AND hasta>=inicio
        ORDER BY (desde=inicio AND hasta=fin) DESC,desde,periodo_id LIMIT 1;
        IF FOUND THEN
            RAISE EXCEPTION USING ERRCODE='PP005',
                MESSAGE=to_char(previa.desde,'YYYY-MM-DD') || '/' || to_char(previa.hasta,'YYYY-MM-DD');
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

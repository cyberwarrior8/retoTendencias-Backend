-- DB-03-04 · RF-006, RF-010. Ejecutar con pacc_migration en una transacción.
-- La API consulta la jerarquía vigente con el ámbito RLS del solicitante.
CREATE VIEW pacc.clasificadores WITH (security_invoker=true) AS
SELECT tenant_id,ejercicio_id,'partida' AS tipo,partida_id AS id,codigo,nombre,NULL::bigint AS padre_id
    FROM pacc.partida WHERE activo
UNION ALL SELECT tenant_id,ejercicio_id,'programa',programa_id,codigo,nombre,NULL
    FROM pacc.programa WHERE activo
UNION ALL SELECT tenant_id,ejercicio_id,'subprograma',subprograma_id,s.codigo,s.nombre,programa_id
    FROM pacc.subprograma s JOIN pacc.programa p USING (tenant_id,ejercicio_id,programa_id)
    WHERE s.activo AND p.activo
UNION ALL SELECT tenant_id,ejercicio_id,'actividad',actividad_id,a.codigo,a.nombre,subprograma_id
    FROM pacc.actividad a JOIN pacc.subprograma s USING (tenant_id,ejercicio_id,subprograma_id)
    JOIN pacc.programa p USING (tenant_id,ejercicio_id,programa_id)
    WHERE a.activo AND s.activo AND p.activo
UNION ALL SELECT tenant_id,ejercicio_id,'proyecto',proyecto_id,codigo,nombre,NULL FROM pacc.proyecto WHERE activo
UNION ALL SELECT tenant_id,ejercicio_id,'fondo',fondo_id,codigo,nombre,NULL FROM pacc.fondo WHERE activo
UNION ALL SELECT tenant_id,ejercicio_id,'fuente',fuente_id,codigo,nombre,NULL FROM pacc.fuente WHERE activo
UNION ALL SELECT tenant_id,ejercicio_id,'financiador',financiador_id,codigo,nombre,NULL FROM pacc.financiador WHERE activo;
GRANT SELECT ON pacc.clasificadores TO pacc_app;

-- La identidad de cada versión se conserva. Los bloqueos de 005 y 008 sobre
-- la fila vigente impiden altas de dependientes durante la sustitución.
CREATE FUNCTION pacc.guardar_clasificador(institucion bigint, ejercicio bigint, tipo text, anterior bigint,
    clave text, etiqueta text, padre bigint) RETURNS bigint
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    id_col text := tipo || '_id';
    superior text := CASE tipo WHEN 'actividad' THEN 'subprograma_id' WHEN 'subprograma' THEN 'programa_id' END;
    dependencia text;
    vinculado boolean;
    id bigint;
    vigente boolean;
BEGIN
    IF tipo IS NULL OR tipo NOT IN ('partida','programa','subprograma','actividad',
        'proyecto','fondo','fuente','financiador') OR (superior IS NULL) <> (padre IS NULL) THEN
        RAISE EXCEPTION 'Tipo o relación inválida' USING ERRCODE='23503';
    END IF;
    IF anterior IS NOT NULL THEN
        EXECUTE format('SELECT activo FROM pacc.%I WHERE tenant_id=$1 AND ejercicio_id=$2
            AND %I=$3 FOR UPDATE',tipo,id_col) INTO vigente USING institucion,ejercicio,anterior;
        IF vigente IS NULL THEN
            RAISE no_data_found;
        ELSIF NOT vigente THEN
            RAISE EXCEPTION 'Versión cerrada' USING ERRCODE='PB001';
        END IF;
        dependencia := CASE tipo WHEN 'programa' THEN 'subprograma' WHEN 'subprograma' THEN 'actividad'
                                 ELSE 'clasificacion_presupuestaria' END;
        EXECUTE format('SELECT EXISTS(SELECT FROM pacc.%I WHERE tenant_id=$1 AND ejercicio_id=$2
            AND %I=$3 AND activo)',dependencia,id_col) INTO vinculado USING institucion,ejercicio,anterior;
        IF NOT vinculado AND tipo IN ('proyecto','fuente') THEN
            EXECUTE format('SELECT EXISTS(SELECT FROM pacc.techo WHERE tenant_id=$1 AND ejercicio_id=$2
                AND %I=$3)',id_col) INTO vinculado USING institucion,ejercicio,anterior;
        END IF;
        IF vinculado THEN
            RAISE EXCEPTION 'Clasificador en uso' USING ERRCODE='PB002';
        END IF;
        EXECUTE format('UPDATE pacc.%I SET activo=false WHERE tenant_id=$1 AND ejercicio_id=$2 AND %I=$3',
                       tipo,id_col) USING institucion,ejercicio,anterior;
    END IF;
    EXECUTE format('INSERT INTO pacc.%I(tenant_id,ejercicio_id,codigo,nombre%s)
        VALUES ($1,$2,$3,$4%s) RETURNING %I',tipo,
        CASE WHEN superior IS NULL THEN '' ELSE format(',%I',superior) END,
        CASE WHEN superior IS NULL THEN '' ELSE ',$5' END,id_col)
    INTO id USING institucion,ejercicio,clave,etiqueta,padre;
    RETURN id;
END $$;
REVOKE ALL ON FUNCTION pacc.guardar_clasificador(bigint,bigint,text,bigint,text,text,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.guardar_clasificador(bigint,bigint,text,bigint,text,text,bigint) TO pacc_app;

-- El sujeto de la sesión viene del servidor. Registrar únicamente las columnas
-- del presupuesto. Una reserva de 009 solo modifica reservado, sin nueva revisión.
CREATE FUNCTION pacc.auditar_presupuesto() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    datos jsonb := to_jsonb(NEW);
    previo jsonb := to_jsonb(OLD);
    columna text := CASE TG_TABLE_NAME WHEN 'clasificacion_presupuestaria' THEN 'clasificacion_id'
                                       ELSE TG_TABLE_NAME || '_id' END;
    campos text[] := ARRAY['ejercicio_id','activo','codigo','nombre','programa_id','subprograma_id',
        'partida_id','codigo_auxiliar','actividad_id','proyecto_id','fondo_id','fuente_id','financiador_id',
        'departamento_id','nivel','moneda','monto','revision'];
BEGIN
    PERFORM pacc.auditar(NEW.tenant_id,current_setting('pacc.sujeto',true),
        CASE WHEN TG_OP='INSERT' THEN 'alta' WHEN TG_TABLE_NAME='techo' THEN 'edicion' ELSE 'cierre' END,
        TG_TABLE_NAME, NEW.ejercicio_id::text || '/' || (datos->>columna),
        coalesce((datos->>'revision')::bigint, CASE WHEN TG_OP='INSERT' THEN 1 ELSE 2 END),
        (SELECT jsonb_object_agg(key,value) FROM jsonb_each(previo) WHERE key=ANY(campos)),
        (SELECT jsonb_object_agg(key,value) FROM jsonb_each(datos) WHERE key=ANY(campos)));
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION pacc.auditar_presupuesto() FROM PUBLIC;
DO $$
DECLARE tabla text;
BEGIN
    FOREACH tabla IN ARRAY ARRAY['partida','programa','subprograma','actividad','proyecto','fondo',
                                 'fuente','financiador','clasificacion_presupuestaria'] LOOP
        EXECUTE format('CREATE TRIGGER registrar_presupuesto AFTER INSERT OR UPDATE ON pacc.%I
            FOR EACH ROW WHEN (current_user=''pacc_app'') EXECUTE FUNCTION pacc.auditar_presupuesto()',tabla);
    END LOOP;
END $$;
CREATE TRIGGER registrar_presupuesto AFTER INSERT OR UPDATE OF monto,revision,sujeto ON pacc.techo
    FOR EACH ROW WHEN (current_user='pacc_app') EXECUTE FUNCTION pacc.auditar_presupuesto();

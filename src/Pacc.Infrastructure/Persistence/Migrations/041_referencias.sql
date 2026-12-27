-- GAP-03. El código es estable. Las bajas conservan los vínculos de los insumos.
ALTER TABLE pacc.unspsc ADD COLUMN revision bigint NOT NULL DEFAULT 1;
ALTER TABLE pacc.auxiliares_presupuestarios ADD COLUMN revision bigint NOT NULL DEFAULT 1;
ALTER TABLE pacc.unidades_medida ADD COLUMN revision bigint NOT NULL DEFAULT 1;

CREATE FUNCTION pacc.guardar_referencia(institucion bigint, actor text, clase text, codigo text,
    etiqueta text, habilitada boolean, esperada bigint) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    tabla text;
    columna text;
    previa jsonb;
    actual bigint;
    siguiente bigint;
BEGIN
    IF institucion IS NULL OR institucion <= 0 OR
       current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    CASE clase
        WHEN 'unspsc' THEN tabla := 'unspsc'; columna := 'codigo_unspsc';
        WHEN 'auxiliares' THEN tabla := 'auxiliares_presupuestarios'; columna := 'codigo_auxiliar';
        WHEN 'unidades' THEN tabla := 'unidades_medida'; columna := 'codigo_unidad';
        ELSE RAISE invalid_parameter_value;
    END CASE;
    IF esperada = 0 AND habilitada THEN
        EXECUTE format('INSERT INTO pacc.%I (tenant_id,%I,nombre) VALUES ($1,$2,$3)
            ON CONFLICT (tenant_id,%I) DO NOTHING RETURNING revision',tabla,columna,columna)
            INTO siguiente USING institucion,codigo,etiqueta;
    ELSIF esperada > 0 THEN
        EXECUTE format('SELECT revision,jsonb_build_object(''nombre'',nombre,''activo'',activo)
            FROM pacc.%I WHERE tenant_id=$1 AND %I=$2 FOR UPDATE',tabla,columna)
            INTO actual,previa USING institucion,codigo;
        IF actual = esperada THEN
            EXECUTE format('UPDATE pacc.%I SET nombre=$3,activo=$4,revision=revision+1
                WHERE tenant_id=$1 AND %I=$2 RETURNING revision',tabla,columna)
                INTO siguiente USING institucion,codigo,etiqueta,habilitada;
        END IF;
    END IF;
    IF siguiente IS NOT NULL THEN
        PERFORM pacc.auditar(institucion,actor,CASE WHEN esperada=0 THEN 'alta' ELSE 'edicion' END,
            'referencia_catalogo',clase||':'||codigo,siguiente,previa,
            jsonb_build_object('nombre',etiqueta,'activo',habilitada));
    END IF;
    RETURN siguiente;
END $$;
REVOKE ALL ON FUNCTION pacc.guardar_referencia(bigint,text,text,text,text,boolean,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.guardar_referencia(bigint,text,text,text,text,boolean,bigint) TO pacc_app;

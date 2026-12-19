-- DB-02-04. Un lote confirmado registra sus revisiones y el resultado en la misma transacción.
-- El archivo, su referencia libre y los textos de las descripciones quedan fuera de la bitácora.
CREATE FUNCTION pacc.campos_insumo(i pacc.insumo) RETURNS jsonb
LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
    SELECT jsonb_build_object('codigo', i.codigo_insumo, 'revision', i.revision, 'estado', i.estado,
        'codigoUnspsc', i.codigo_unspsc, 'codigoAuxiliar', i.codigo_auxiliar, 'codigoUnidad', i.codigo_unidad,
        'precioReferencia', i.precio_referencia, 'vigenteDesde', i.vigente_desde)
$$;

CREATE FUNCTION pacc.auditar_catalogo() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    cantidad bigint;
BEGIN
    PERFORM pacc.auditar(NEW.tenant_id, NEW.sujeto,
        CASE WHEN i.revision=1 THEN 'alta' ELSE 'edicion' END, 'insumo', i.codigo_insumo, i.revision,
        pacc.campos_insumo(previa),
        pacc.campos_insumo(i) || jsonb_build_object('importacionId',NEW.importacion_id))
    FROM jsonb_to_recordset(NEW.filas) AS f("Codigo" text, "Revision" bigint)
    JOIN pacc.insumo i ON i.tenant_id=NEW.tenant_id
        AND i.codigo_insumo=f."Codigo" AND i.revision=f."Revision"
    LEFT JOIN pacc.insumo previa ON previa.tenant_id=NEW.tenant_id
        AND previa.codigo_insumo=i.codigo_insumo AND previa.revision=i.revision-1;
    GET DIAGNOSTICS cantidad = ROW_COUNT;
    IF cantidad <> jsonb_array_length(NEW.filas) THEN
        RAISE EXCEPTION 'Lote incompleto' USING ERRCODE='23514';
    END IF;
    PERFORM pacc.auditar(NEW.tenant_id, NEW.sujeto, 'confirmacion', 'importacion_catalogo',
        NEW.importacion_id::text, 1, NULL, jsonb_build_object('estado',NEW.estado,'filas',cantidad));
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION pacc.campos_insumo(pacc.insumo), pacc.auditar_catalogo() FROM PUBLIC;
CREATE TRIGGER registrar_catalogo AFTER INSERT ON pacc.importacion_catalogo
    FOR EACH ROW EXECUTE FUNCTION pacc.auditar_catalogo();

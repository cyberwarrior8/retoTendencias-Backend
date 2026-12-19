-- BE-03-04. El lote enlaza los números de fila originales con el orden de la revisión 020.
CREATE TABLE pacc.importacion_lineas (
    tenant_id bigint NOT NULL,
    sujeto text NOT NULL,
    referencia uuid NOT NULL,
    formato text NOT NULL CHECK (formato IN ('csv','xlsx')),
    sha256_archivo text NOT NULL CHECK (sha256_archivo ~ '^[0-9A-F]{64}$'),
    huella_validacion text NOT NULL CHECK (huella_validacion ~ '^[0-9A-F]{64}$'),
    filas integer[] NOT NULL CHECK (cardinality(filas) BETWEEN 1 AND 5000),
    PRIMARY KEY (tenant_id,sujeto,referencia),
    FOREIGN KEY (tenant_id,sujeto,referencia) REFERENCES pacc.operacion_lineas
);
ALTER TABLE pacc.importacion_lineas ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.importacion_lineas FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.importacion_lineas TO pacc_app;

-- Prevalidar sin crear una revisión provisional ni retener los datos del archivo.
CREATE FUNCTION pacc.prevalidar_importacion(institucion bigint, departamento bigint, objetivo text, esperada bigint)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    cabecera pacc.requerimiento;
    anterior pacc.revision_requerimiento;
BEGIN
    IF institucion IS NULL OR departamento IS NULL OR
       current_setting('pacc.tenant_id',true) IS DISTINCT FROM institucion::text THEN
        RAISE insufficient_privilege;
    END IF;
    SELECT * INTO STRICT cabecera FROM pacc.requerimiento
    WHERE tenant_id=institucion AND departamento_id=departamento AND requerimiento_id=objetivo FOR UPDATE;
    SELECT * INTO STRICT anterior FROM pacc.revision_requerimiento
    WHERE tenant_id=institucion AND ejercicio_id=cabecera.ejercicio_id AND requerimiento_id=objetivo
    ORDER BY revision DESC LIMIT 1;
    IF anterior.revision IS DISTINCT FROM esperada THEN
        RAISE EXCEPTION 'Revisión obsoleta' USING ERRCODE='PH003';
    END IF;
    IF anterior.estado<>'borrador' THEN
        RAISE EXCEPTION 'No es borrador' USING ERRCODE='PH004';
    END IF;
    PERFORM pg_advisory_xact_lock_shared(hashtextextended('catalogo:'||institucion::text,0));
    PERFORM pacc.exigir_periodo_abierto(institucion,cabecera.ejercicio_id,cabecera.periodo_id);
    PERFORM pacc.validar_referencias_captura(institucion,cabecera.ejercicio_id,departamento,
        anterior.proyecto_id,anterior.fuente_id,anterior.area_id,anterior.responsable_id);
    -- La edición que bloqueaba la cabecera puede haber confirmado esta revisión durante la espera.
    RETURN anterior.numero_lineas;
END $$;
REVOKE ALL ON FUNCTION pacc.prevalidar_importacion(bigint,bigint,text,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.prevalidar_importacion(bigint,bigint,text,bigint) TO pacc_app;

-- 020 repite los controles al aplicar, genera importes e identidades y audita el cambio.
CREATE FUNCTION pacc.confirmar_importacion(institucion bigint, operador text, departamento bigint,
    objetivo text, esperada bigint, operacion uuid, formato text, archivo text, huella text, filas integer[], entrada jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF cardinality(filas) IS DISTINCT FROM jsonb_array_length(entrada) THEN
        RAISE EXCEPTION 'Filas incompatibles' USING ERRCODE='23514';
    END IF;
    PERFORM pacc.guardar_lineas(institucion,operador,departamento,objetivo,esperada,operacion,
        'importacion:'||huella,entrada);
    INSERT INTO pacc.importacion_lineas VALUES(institucion,operador,operacion,formato,archivo,huella,filas);
    PERFORM pacc.auditar(institucion,operador,'importar_lineas','requerimiento',objetivo,esperada+1,NULL,
        jsonb_build_object('revision',esperada+1,'numeroLineas',cardinality(filas),'departamentoId',departamento,
            'referenciaOperacion',operacion,'formato',formato));
END $$;
REVOKE ALL ON FUNCTION pacc.confirmar_importacion(bigint,text,bigint,text,bigint,uuid,text,text,text,integer[],jsonb)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.confirmar_importacion(bigint,text,bigint,text,bigint,uuid,text,text,text,integer[],jsonb)
    TO pacc_app;

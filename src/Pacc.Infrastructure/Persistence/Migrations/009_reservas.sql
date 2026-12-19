-- DB-03-03 · Ejecutar como pacc_migration en una transacción.
-- Una operación por aprobación. Cada techo registra su efecto firmado.
CREATE TABLE pacc.operacion_presupuestaria (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    operacion_id uuid NOT NULL DEFAULT gen_random_uuid(),
    referencia_operacion text NOT NULL CHECK (referencia_operacion ~ '[^[:space:]]'),
    requerimiento_id text NOT NULL CHECK (requerimiento_id ~ '[^[:space:]]'),
    revision_requerimiento bigint NOT NULL CHECK (revision_requerimiento > 0),
    moneda text NOT NULL,
    departamento_id bigint NOT NULL,
    proyecto_id bigint,
    fuente_id bigint,
    monto numeric(18,2) NOT NULL CHECK (monto > 0),
    sujeto text NOT NULL CHECK (sujeto ~ '[^[:space:]]'),
    instante timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, ejercicio_id, operacion_id),
    UNIQUE (tenant_id, referencia_operacion),
    -- DEC-05 aún no permite reabrir un requerimiento con presupuesto aprobado.
    UNIQUE (tenant_id, ejercicio_id, requerimiento_id),
    FOREIGN KEY (tenant_id, ejercicio_id) REFERENCES pacc.ejercicio,
    FOREIGN KEY (tenant_id, departamento_id) REFERENCES pacc.organizacion,
    FOREIGN KEY (tenant_id, ejercicio_id, proyecto_id) REFERENCES pacc.proyecto,
    FOREIGN KEY (tenant_id, ejercicio_id, fuente_id) REFERENCES pacc.fuente
);

CREATE TABLE pacc.movimiento_presupuestario (
    tenant_id bigint NOT NULL,
    ejercicio_id bigint NOT NULL,
    operacion_id uuid NOT NULL,
    techo_id bigint NOT NULL,
    revision_techo bigint NOT NULL,
    tipo text NOT NULL DEFAULT 'RESERVA' CHECK (tipo = 'RESERVA'),
    importe numeric(18,2) NOT NULL CHECK (importe < 0),
    saldo_resultante numeric(18,2) NOT NULL CHECK (saldo_resultante >= 0),
    PRIMARY KEY (tenant_id, ejercicio_id, operacion_id, techo_id),
    FOREIGN KEY (tenant_id, ejercicio_id, operacion_id) REFERENCES pacc.operacion_presupuestaria,
    FOREIGN KEY (tenant_id, ejercicio_id, techo_id, revision_techo) REFERENCES pacc.revision_techo
);

ALTER TABLE pacc.operacion_presupuestaria ENABLE ROW LEVEL SECURITY;
ALTER TABLE pacc.movimiento_presupuestario ENABLE ROW LEVEL SECURITY;
CREATE POLICY ambito ON pacc.operacion_presupuestaria FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
CREATE POLICY ambito ON pacc.movimiento_presupuestario FOR SELECT TO pacc_app
    USING (tenant_id IN (SELECT tenant_id FROM pacc.institucion));
GRANT SELECT ON pacc.operacion_presupuestaria, pacc.movimiento_presupuestario TO pacc_app;

CREATE FUNCTION pacc.conservar_movimiento() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Conserve la operación y sus movimientos' USING ERRCODE = '23514';
END $$;
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.operacion_presupuestaria
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_movimiento();
CREATE TRIGGER conservar BEFORE UPDATE OR DELETE OR TRUNCATE ON pacc.movimiento_presupuestario
    FOR EACH STATEMENT EXECUTE FUNCTION pacc.conservar_movimiento();

-- Solo AprobarPresupuesto, dentro de la transacción de la revisión autorizada.
CREATE FUNCTION pacc.reservar_presupuesto(
    p_tenant bigint, p_ejercicio bigint, p_moneda text, p_departamento bigint,
    p_proyecto bigint, p_fuente bigint, p_requerimiento text, p_revision bigint,
    p_monto numeric, p_referencia text, p_sujeto text
) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    operacion uuid;
    anterior pacc.operacion_presupuestaria%ROWTYPE;
    techos bigint[];
    faltante text;
    limite record;
    afectados integer;
BEGIN
    -- El propietario no está sujeto a RLS. Verificar el contexto antes de leer el historial.
    IF p_tenant IS NULL OR current_setting('pacc.tenant_id', true) IS DISTINCT FROM p_tenant::text THEN
        RAISE EXCEPTION 'Contexto no disponible' USING ERRCODE = '42501';
    END IF;
    PERFORM FROM pacc.institucion WHERE tenant_id=p_tenant AND activa FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Contexto no disponible' USING ERRCODE = '42501';
    END IF;
    IF p_monto IS NULL OR p_monto NOT BETWEEN 0.01 AND 9999999999999999.99 OR scale(p_monto) > 2 THEN
        RAISE EXCEPTION 'MONTO_FUERA_DE_RANGO' USING ERRCODE = '22003';
    END IF;

    -- La clave única serializa reintentos. Una excepción revierte también esta fila.
    INSERT INTO pacc.operacion_presupuestaria (
        tenant_id, ejercicio_id, referencia_operacion, requerimiento_id, revision_requerimiento,
        moneda, departamento_id, proyecto_id, fuente_id, monto, sujeto
    ) VALUES (
        p_tenant, p_ejercicio, p_referencia, p_requerimiento, p_revision,
        p_moneda, p_departamento, p_proyecto, p_fuente, p_monto, p_sujeto
    ) ON CONFLICT DO NOTHING RETURNING operacion_id INTO operacion;

    IF NOT FOUND THEN
        SELECT * INTO anterior FROM pacc.operacion_presupuestaria
        WHERE tenant_id=p_tenant AND referencia_operacion=p_referencia;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'RESERVA_EXISTENTE' USING ERRCODE = 'P9004';
        END IF;
        IF (anterior.ejercicio_id, anterior.requerimiento_id, anterior.revision_requerimiento,
            anterior.moneda, anterior.departamento_id, anterior.proyecto_id, anterior.fuente_id,
            anterior.monto, anterior.sujeto) IS DISTINCT FROM
           (p_ejercicio, p_requerimiento, p_revision, p_moneda, p_departamento, p_proyecto,
            p_fuente, p_monto, p_sujeto) THEN
            RAISE EXCEPTION 'CONFLICTO_IDEMPOTENCIA' USING ERRCODE = 'P9003';
        END IF;
        RETURN anterior.operacion_id;
    END IF;

    PERFORM FROM pacc.organizacion WHERE tenant_id=p_tenant AND nodo_id=p_departamento
        AND tipo='departamento' AND activa FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Departamento no disponible' USING ERRCODE = '23503';
    END IF;
    IF p_proyecto IS NOT NULL THEN
        PERFORM FROM pacc.proyecto WHERE tenant_id=p_tenant AND ejercicio_id=p_ejercicio
            AND proyecto_id=p_proyecto AND activo FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Proyecto no disponible' USING ERRCODE = '23503';
        END IF;
    END IF;
    IF p_fuente IS NOT NULL THEN
        PERFORM FROM pacc.fuente WHERE tenant_id=p_tenant AND ejercicio_id=p_ejercicio
            AND fuente_id=p_fuente AND activo FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Fuente no disponible' USING ERRCODE = '23503';
        END IF;
    END IF;

    -- Resolver el ámbito con la misma regla de la consulta previa de DB-03-02.
    SELECT array_agg(a.techo_id ORDER BY a.techo_id), min(a.nivel) FILTER (WHERE a.techo_id IS NULL)
    INTO techos, faltante FROM pacc.techos_aplicables(
        p_tenant, p_ejercicio, p_moneda, p_departamento, p_proyecto, p_fuente) a;
    IF techos IS NULL THEN
        RAISE EXCEPTION 'Ejercicio o moneda incompatible' USING ERRCODE = '23503';
    END IF;
    IF faltante IS NOT NULL THEN
        RAISE EXCEPTION 'TECHO_NO_CONFIGURADO' USING ERRCODE = 'P9002', DETAIL = faltante;
    END IF;

    -- Leer el saldo de la fila bloqueada, incluso si tuvimos que esperar otra aprobación.
    FOR limite IN
        SELECT nivel, disponible FROM pacc.techo
        WHERE tenant_id=p_tenant AND ejercicio_id=p_ejercicio AND moneda=p_moneda AND techo_id=ANY(techos)
        ORDER BY CASE nivel WHEN 'INSTITUCIONAL' THEN 1 WHEN 'DEPARTAMENTAL' THEN 2 ELSE 3 END,
                 fuente_id NULLS FIRST, techo_id
        FOR UPDATE
    LOOP
        IF limite.disponible < p_monto THEN
            RAISE EXCEPTION 'PRESUPUESTO_INSUFICIENTE' USING ERRCODE = 'P9001', DETAIL = limite.nivel;
        END IF;
    END LOOP;

    -- Durante la espera pudo aparecer el límite general de un proyecto con fuente.
    -- Una nueva sentencia ve el conjunto confirmado al adquirir los bloqueos.
    IF techos IS DISTINCT FROM (
        SELECT array_agg(a.techo_id ORDER BY a.techo_id)
        FROM pacc.techos_aplicables(
            p_tenant, p_ejercicio, p_moneda, p_departamento, p_proyecto, p_fuente) a
    ) THEN
        RAISE EXCEPTION 'Cambió el conjunto de techos aplicables' USING ERRCODE = '40001';
    END IF;

    WITH cargados AS (
        UPDATE pacc.techo SET reservado=reservado + p_monto
        WHERE tenant_id=p_tenant AND ejercicio_id=p_ejercicio AND moneda=p_moneda AND techo_id=ANY(techos)
        RETURNING techo_id, revision, disponible
    )
    INSERT INTO pacc.movimiento_presupuestario (
        tenant_id, ejercicio_id, operacion_id, techo_id, revision_techo, importe, saldo_resultante)
    SELECT p_tenant, p_ejercicio, operacion, techo_id, revision, -p_monto, disponible FROM cargados;
    GET DIAGNOSTICS afectados = ROW_COUNT;
    IF afectados <> cardinality(techos) THEN
        RAISE EXCEPTION 'TECHO_NO_CONFIGURADO' USING ERRCODE = 'P9002';
    END IF;
    RETURN operacion;
END $$;
REVOKE ALL ON FUNCTION pacc.reservar_presupuesto(bigint,bigint,text,bigint,bigint,bigint,text,bigint,numeric,text,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.reservar_presupuesto(bigint,bigint,text,bigint,bigint,bigint,text,bigint,numeric,text,text)
    TO pacc_app;

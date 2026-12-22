-- DB-01-03 · PostgreSQL 18. Aplicar como pacc_migration en una única transacción.
-- El registro de plataforma conserva la unicidad de código y dominio.
-- Cada tabla con datos institucionales tiene un hijo físico por tenant_id.
CREATE FUNCTION pacc.crear_espacio(id bigint, migrando boolean) RETURNS void
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    espacio text := 'institucion_' || id;
    lector text := 'pacc_lector_' || id;
    tabla text;
    legado boolean := to_regnamespace(espacio) IS NOT NULL;
BEGIN
    IF NOT EXISTS (SELECT FROM pacc.institucion WHERE tenant_id = id) THEN
        RAISE EXCEPTION 'Institución sin registro';
    END IF;
    IF legado THEN
        -- Solo se actualizan las cuatro vistas de lectura de DB-01-03.
        IF NOT migrando OR NOT EXISTS (
            SELECT FROM pg_namespace n WHERE n.nspname = espacio
                AND n.nspowner = current_user::regrole
                AND (SELECT array_agg(c.relname::text ORDER BY c.relname)
                     FROM pg_class c WHERE c.relnamespace = n.oid AND c.relkind = 'v'
                       AND c.relowner = n.nspowner) =
                    ARRAY['configuracion','ejercicio','institucion','organizacion']
        ) OR to_regrole(lector) IS NULL THEN
            RAISE EXCEPTION 'Espacio institucional ocupado (%)', espacio;
        END IF;
        EXECUTE format('DROP VIEW %I.ejercicio, %I.configuracion, %I.organizacion', espacio, espacio, espacio);
    ELSE
        EXECUTE format('CREATE SCHEMA %I', espacio);
        EXECUTE format('CREATE VIEW %I.institucion WITH (security_barrier=true) AS
            SELECT * FROM pacc.institucion WHERE tenant_id = %L AND activa', espacio, id);
    END IF;
    EXECUTE format('REVOKE ALL ON SCHEMA %I FROM PUBLIC, pacc_app', espacio);
    FOR tabla IN SELECT c.relname FROM pg_class c JOIN pg_partitioned_table t ON t.partrelid=c.oid
        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=t.partattrs[0]
        WHERE c.relnamespace='pacc'::regnamespace AND t.partstrat='l' AND a.attname='tenant_id'
        ORDER BY c.relname
    LOOP
        EXECUTE format('CREATE TABLE %I.%I PARTITION OF pacc.%I FOR VALUES IN (%L)', espacio, tabla, tabla, id);
        -- El acceso directo no hereda las políticas del padre.
        EXECUTE format('ALTER TABLE %I.%I ENABLE ROW LEVEL SECURITY', espacio, tabla);
        IF tabla IN ('ejercicio','configuracion','organizacion') THEN
            EXECUTE format('CREATE POLICY lectura ON %I.%I FOR SELECT
                USING (tenant_id = %L AND EXISTS (SELECT FROM %I.institucion))', espacio, tabla, id, espacio);
            IF legado THEN
                EXECUTE format('GRANT SELECT ON %I.%I TO %I', espacio, tabla, lector);
            END IF;
        END IF;
    END LOOP;
END $$;
REVOKE ALL ON FUNCTION pacc.crear_espacio(bigint,boolean) FROM PUBLIC;

CREATE FUNCTION pacc.alta_espacio() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM pacc.crear_espacio(NEW.tenant_id, false);
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION pacc.alta_espacio() FROM PUBLIC;

-- La misma conversión sirve para subir y bajar sin mantener otra copia del modelo.
-- La tabla origen se elimina al final, sin CASCADE. Una dependencia externa desconocida
-- cancela toda la operación. El propietario de migraciones es el único ejecutor.
CREATE PROCEDURE pacc.convertir_tablas(particionar boolean)
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    t record;
    s record;
    id bigint;
    espacio text;
    lector text;
    tabla text;
    sentencia text;
    columnas text;
    anterior bigint;
    usado boolean;
    esperadas bigint;
    copiadas bigint;
BEGIN
    IF current_user <> 'pacc_migration' THEN RAISE insufficient_privilege; END IF;
    LOCK TABLE pacc.institucion IN ACCESS EXCLUSIVE MODE;
    CREATE TEMP TABLE convertir ON COMMIT DROP AS
        SELECT c.oid, c.relname AS nombre, c.relrowsecurity AS rls
        FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='tenant_id'
        WHERE c.relnamespace='pacc'::regnamespace AND c.relkind=CASE WHEN particionar THEN 'r' ELSE 'p' END
            AND c.relname <> 'institucion' AND NOT c.relispartition;
    IF (SELECT count(*) FROM pg_temp.convertir) <> 54 THEN
        RAISE EXCEPTION 'Se esperaba el modelo de las migraciones 001–039';
    END IF;
    FOR t IN SELECT * FROM pg_temp.convertir ORDER BY nombre LOOP
        EXECUTE format('LOCK TABLE pacc.%I IN ACCESS EXCLUSIVE MODE',t.nombre);
    END LOOP;

    -- Capturar los nombres y las referencias antes de mover las relaciones.
    CREATE TEMP TABLE restaurar (orden integer, ddl text NOT NULL) ON COMMIT DROP;
    INSERT INTO pg_temp.restaurar
    SELECT CASE WHEN k.contype='f' THEN 30 ELSE 10 END,
           format('ALTER TABLE pacc.%I ADD CONSTRAINT %I %s',origen.nombre,k.conname,
             CASE WHEN k.conname='evento_auditoria_pkey' THEN
                CASE WHEN particionar THEN 'PRIMARY KEY (tenant_id,evento_id)' ELSE 'PRIMARY KEY (evento_id)' END
             ELSE pg_get_constraintdef(k.oid) END)
    FROM pg_constraint k JOIN pg_temp.convertir origen ON origen.oid=k.conrelid
    WHERE k.contype IN ('f','p','u','x') AND k.conparentid=0
        AND NOT (origen.nombre='usuario' AND k.conname IN ('usuario_cuenta_key','usuario_emisor_sujeto_key'));
    IF NOT particionar THEN
        INSERT INTO pg_temp.restaurar VALUES
            (10,'ALTER TABLE pacc.usuario ADD CONSTRAINT usuario_cuenta_key UNIQUE (cuenta)'),
            (10,'ALTER TABLE pacc.usuario ADD CONSTRAINT usuario_emisor_sujeto_key UNIQUE (emisor,sujeto)');
    END IF;
    INSERT INTO pg_temp.restaurar
    SELECT 20,pg_get_indexdef(i.indexrelid) FROM pg_index i JOIN pg_temp.convertir origen ON origen.oid=i.indrelid
    WHERE NOT EXISTS (SELECT FROM pg_constraint k WHERE k.conindid=i.indexrelid AND k.contype IN ('p','u','x'));
    INSERT INTO pg_temp.restaurar
    SELECT 40,pg_get_triggerdef(g.oid) FROM pg_trigger g JOIN pg_temp.convertir origen ON origen.oid=g.tgrelid
    WHERE NOT g.tgisinternal AND g.tgparentid=0;
    INSERT INTO pg_temp.restaurar
    SELECT 50,format('CREATE POLICY %I ON pacc.%I AS %s FOR %s TO pacc_app%s%s',p.policyname,origen.nombre,
            p.permissive,p.cmd,coalesce(' USING ('||p.qual||')',''),coalesce(' WITH CHECK ('||p.with_check||')',''))
    FROM pg_policies p JOIN pg_temp.convertir origen ON origen.nombre=p.tablename
    WHERE p.schemaname='pacc' AND p.roles=ARRAY['pacc_app']::name[];
    IF (SELECT count(*) FROM pg_temp.restaurar WHERE orden=50) <> 48 THEN
        RAISE EXCEPTION 'Revise las políticas de las tablas de PACC';
    END IF;
    INSERT INTO pg_temp.restaurar
    SELECT 60,format('GRANT %s ON pacc.%I TO %I',g.privilege_type,origen.nombre,g.grantee)
    FROM information_schema.role_table_grants g JOIN pg_temp.convertir origen ON origen.nombre=g.table_name
    WHERE g.table_schema='pacc' AND g.grantee='pacc_app';
    INSERT INTO pg_temp.restaurar
    SELECT 60,format('GRANT %s (%I) ON pacc.%I TO pacc_app',g.privilege_type,a.attname,origen.nombre)
    FROM pg_temp.convertir origen JOIN pg_attribute a ON a.attrelid=origen.oid
    CROSS JOIN LATERAL aclexplode(a.attacl) g WHERE g.grantee='pacc_app'::regrole;
    INSERT INTO pg_temp.restaurar
    SELECT 70,format('CREATE OR REPLACE VIEW %I.%I %s AS %s',n.nspname,c.relname,
            coalesce('WITH ('||array_to_string(c.reloptions,',')||')',''),pg_get_viewdef(c.oid))
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE c.relkind='v' AND c.relowner=current_user::regrole
      AND (n.nspname='pacc' OR (n.nspname ~ '^auditoria_[0-9]+$' AND c.relname='eventos'));

    -- Las funciones que aceptan o devuelven filas conservan el OID del tipo antiguo.
    FOR s IN SELECT p.oid::regprocedure AS firma,pg_get_functiondef(p.oid) AS definicion,
                    has_function_privilege('pacc_app',p.oid,'EXECUTE') AS concedida
             FROM pg_proc p WHERE p.pronamespace='pacc'::regnamespace AND p.prokind='f'
             AND EXISTS (SELECT FROM pg_temp.convertir r JOIN pg_class c ON c.oid=r.oid
                         WHERE c.reltype=p.prorettype OR c.reltype=ANY(p.proargtypes))
    LOOP
        INSERT INTO pg_temp.restaurar VALUES (31,s.definicion),
            (32,format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',s.firma));
        IF s.concedida THEN
            INSERT INTO pg_temp.restaurar VALUES (33,format('GRANT EXECUTE ON FUNCTION %s TO pacc_app',s.firma));
        END IF;
        EXECUTE format('DROP FUNCTION %s',s.firma);
    END LOOP;
    CREATE SCHEMA pacc_traslado;
    FOR t IN SELECT * FROM pg_temp.convertir ORDER BY nombre LOOP
        EXECUTE format('ALTER TABLE pacc.%I SET SCHEMA pacc_traslado',t.nombre);
        EXECUTE format('CREATE TABLE pacc.%I (LIKE pacc_traslado.%I INCLUDING ALL EXCLUDING INDEXES) %s',
                       t.nombre,t.nombre,CASE WHEN particionar THEN 'PARTITION BY LIST (tenant_id)' ELSE '' END);
        IF t.rls THEN
            EXECUTE format('ALTER TABLE pacc.%I ENABLE ROW LEVEL SECURITY', t.nombre);
        END IF;
    END LOOP;
    IF particionar THEN
        FOR id IN SELECT tenant_id FROM pacc.institucion ORDER BY tenant_id LOOP
            PERFORM pacc.crear_espacio(id,true);
        END LOOP;
    END IF;
    -- Cargar sin volver a emitir eventos ni reconstruir estados históricos.
    FOR t IN SELECT * FROM pg_temp.convertir ORDER BY nombre LOOP
        SELECT string_agg(quote_ident(attname),',' ORDER BY attnum) INTO columnas FROM pg_attribute
        WHERE attrelid=t.oid AND attnum>0 AND NOT attisdropped AND attgenerated='';
        EXECUTE format('SELECT count(*) FROM pacc_traslado.%I',t.nombre) INTO esperadas;
        EXECUTE format('INSERT INTO pacc.%I (%s) OVERRIDING SYSTEM VALUE SELECT %s FROM pacc_traslado.%I',
                       t.nombre,columnas,columnas,t.nombre);
        GET DIAGNOSTICS copiadas = ROW_COUNT;
        IF copiadas <> esperadas THEN RAISE EXCEPTION 'Recuento incorrecto en %', t.nombre; END IF;
        FOR s IN SELECT attname FROM pg_attribute WHERE attrelid=t.oid AND attidentity<>'' LOOP
            EXECUTE format('SELECT last_value,is_called FROM %s',
                pg_get_serial_sequence(format('pacc_traslado.%I',t.nombre),s.attname)) INTO anterior,usado;
            PERFORM setval(pg_get_serial_sequence(format('pacc.%I',t.nombre),s.attname),anterior,usado);
        END LOOP;
    END LOOP;
    FOR sentencia IN SELECT ddl FROM pg_temp.restaurar ORDER BY orden,ddl LOOP
        EXECUTE sentencia;
    END LOOP;
    SELECT 'DROP TABLE '||string_agg(format('pacc_traslado.%I',nombre),',') INTO sentencia FROM pg_temp.convertir;
    EXECUTE sentencia;
    DROP SCHEMA pacc_traslado;

    IF NOT particionar THEN
        FOR id IN SELECT tenant_id FROM pacc.institucion LOOP
            espacio := 'institucion_' || id;
            lector := 'pacc_lector_' || id;
            IF to_regrole(lector) IS NOT NULL AND has_schema_privilege(lector,espacio,'USAGE') THEN
                FOREACH tabla IN ARRAY ARRAY['ejercicio','configuracion','organizacion'] LOOP
                    EXECUTE format('CREATE VIEW %I.%I WITH (security_barrier=true) AS
                           SELECT t.* FROM pacc.%I t JOIN %I.institucion i USING (tenant_id)',
                           espacio,tabla,tabla,espacio);
                    EXECUTE format('GRANT SELECT ON %I.%I TO %I',espacio,tabla,lector);
                END LOOP;
            ELSE
                EXECUTE format('DROP VIEW %I.institucion',espacio);
                EXECUTE format('DROP SCHEMA %I',espacio);
            END IF;
        END LOOP;
    END IF;
    DROP TABLE pg_temp.restaurar,pg_temp.convertir;
END $$;
REVOKE ALL ON PROCEDURE pacc.convertir_tablas(boolean) FROM PUBLIC;

CALL pacc.convertir_tablas(true);
CREATE TRIGGER aprovisionar AFTER INSERT ON pacc.institucion
    FOR EACH ROW EXECUTE FUNCTION pacc.alta_espacio();

-- Reservar la creación antes del INSERT. Dos altas que ya hubieran tomado
-- RowExclusiveLock no podrían ampliar a la vez el bloqueo exigido por las FK.
ALTER FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea)
    RENAME TO gestionar_institucion_007;
REVOKE EXECUTE ON FUNCTION pacc.gestionar_institucion_007(text,bigint,text,bigint,jsonb,bytea) FROM pacc_app;
CREATE FUNCTION pacc.gestionar_institucion(
    accion text, objetivo bigint, sujeto text, esperada bigint, datos jsonb, logo bytea
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF accion = 'alta' THEN
        IF current_setting('pacc.tenant_id',true) IS DISTINCT FROM '0' THEN
            RAISE insufficient_privilege;
        END IF;
        LOCK TABLE pacc.institucion IN SHARE ROW EXCLUSIVE MODE;
    END IF;
    RETURN pacc.gestionar_institucion_007(accion,objetivo,sujeto,esperada,datos,logo);
END $$;
REVOKE ALL ON FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea) TO pacc_app;

-- Las claves únicas de una tabla particionada incluyen el tenant. Este índice
-- privado conserva la unicidad global del sujeto OIDC y del identificador de cuenta.
CREATE TABLE pacc.directorio_identidad (
    tenant_id bigint NOT NULL,
    usuario_id bigint NOT NULL,
    cuenta text NOT NULL CONSTRAINT usuario_cuenta_key UNIQUE,
    emisor text NOT NULL,
    sujeto text,
    CONSTRAINT usuario_emisor_sujeto_key UNIQUE (emisor,sujeto),
    PRIMARY KEY (tenant_id,usuario_id),
    FOREIGN KEY (tenant_id,usuario_id) REFERENCES pacc.usuario ON DELETE CASCADE
);
REVOKE ALL ON TABLE pacc.directorio_identidad FROM PUBLIC, pacc_app;
INSERT INTO pacc.directorio_identidad SELECT tenant_id,usuario_id,cuenta,emisor,sujeto FROM pacc.usuario;
CREATE FUNCTION pacc.sincronizar_identidad() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    INSERT INTO pacc.directorio_identidad VALUES (NEW.tenant_id, NEW.usuario_id, NEW.cuenta, NEW.emisor, NEW.sujeto)
    ON CONFLICT (tenant_id,usuario_id) DO UPDATE
        SET cuenta=excluded.cuenta, emisor=excluded.emisor, sujeto=excluded.sujeto;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION pacc.sincronizar_identidad() FROM PUBLIC;
CREATE TRIGGER vincular_identidad AFTER INSERT OR UPDATE OF cuenta,emisor,sujeto ON pacc.usuario
    FOR EACH ROW EXECUTE FUNCTION pacc.sincronizar_identidad();

CREATE OR REPLACE FUNCTION pacc.institucion_usuario(iss text, sub text) RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT tenant_id FROM pacc.directorio_identidad WHERE emisor=iss AND sujeto=sub
$$;

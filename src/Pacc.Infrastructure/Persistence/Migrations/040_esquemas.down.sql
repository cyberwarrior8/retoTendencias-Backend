-- Reunificar las filas actuales, incluidas las altas y las escrituras posteriores a 040.
LOCK TABLE pacc.institucion IN ACCESS EXCLUSIVE MODE;
DROP FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea);
ALTER FUNCTION pacc.gestionar_institucion_007(text,bigint,text,bigint,jsonb,bytea)
    RENAME TO gestionar_institucion;
GRANT EXECUTE ON FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea) TO pacc_app;
DROP TRIGGER aprovisionar ON pacc.institucion;
DROP TRIGGER vincular_identidad ON pacc.usuario;
DROP FUNCTION pacc.sincronizar_identidad();
CREATE OR REPLACE FUNCTION pacc.institucion_usuario(iss text, sub text) RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT tenant_id FROM pacc.usuario WHERE emisor=iss AND sujeto=sub
$$;
DROP TABLE pacc.directorio_identidad;
CALL pacc.convertir_tablas(false);
DROP PROCEDURE pacc.convertir_tablas(boolean);
DROP FUNCTION pacc.alta_espacio();
DROP FUNCTION pacc.crear_espacio(bigint,boolean);

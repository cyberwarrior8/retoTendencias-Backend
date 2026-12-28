DROP FUNCTION pacc.ejercicios_institucion(bigint);
DROP FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea);
ALTER FUNCTION pacc.gestionar_institucion_040(text,bigint,text,bigint,jsonb,bytea)
    RENAME TO gestionar_institucion;
GRANT EXECUTE ON FUNCTION pacc.gestionar_institucion(text,bigint,text,bigint,jsonb,bytea) TO pacc_app;

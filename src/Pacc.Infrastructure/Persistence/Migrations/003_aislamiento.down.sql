-- Revocar primero el acceso funcional. No borrar registros.
REVOKE ALL ON pacc.contexto, pacc.institucion, pacc.ejercicio,
    pacc.configuracion, pacc.organizacion FROM pacc_app;
REVOKE USAGE ON SCHEMA pacc FROM pacc_app;
DROP FUNCTION pacc.fijar_contexto(bigint);
DROP POLICY ambito ON pacc.organizacion;
DROP POLICY ambito ON pacc.configuracion;
DROP POLICY ambito ON pacc.ejercicio;
DROP POLICY ambito ON pacc.institucion;
ALTER TABLE pacc.organizacion DISABLE ROW LEVEL SECURITY;
ALTER TABLE pacc.configuracion DISABLE ROW LEVEL SECURITY;
ALTER TABLE pacc.ejercicio DISABLE ROW LEVEL SECURITY;
ALTER TABLE pacc.institucion DISABLE ROW LEVEL SECURITY;

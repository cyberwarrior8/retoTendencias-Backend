-- El selector público solo resuelve una coincidencia activa y unívoca.
CREATE FUNCTION pacc.codigo_acceso(entrada text) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT min(i.codigo)
      FROM pacc.institucion i JOIN pacc.contexto c USING (tenant_id, dominio)
     WHERE length(btrim(entrada)) BETWEEN 1 AND 200
       AND (i.codigo = upper(btrim(entrada)) OR lower(btrim(i.nombre)) = lower(btrim(entrada)))
    HAVING count(*) = 1
$$;
REVOKE ALL ON FUNCTION pacc.codigo_acceso(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.codigo_acceso(text) TO pacc_app;

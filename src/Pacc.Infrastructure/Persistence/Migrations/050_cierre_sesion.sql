-- Referencias opacas de la sesión de identidad, compartidas por los cuatro servicios.
-- No contiene usuarios, credenciales, datos de negocio ni información de la institución.
CREATE TABLE pacc.sesion_cerrada (
    emisor text NOT NULL,
    sesion text NOT NULL CHECK (length(sesion) BETWEEN 1 AND 255),
    fecha timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (emisor, sesion)
);
REVOKE ALL ON pacc.sesion_cerrada FROM PUBLIC, pacc_app;

CREATE FUNCTION pacc.bloquear_sesion(text, text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    INSERT INTO pacc.sesion_cerrada(emisor, sesion) VALUES ($1,$2)
    ON CONFLICT DO NOTHING;
$$;

CREATE FUNCTION pacc.sesion_bloqueada(text, text) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT EXISTS(SELECT FROM pacc.sesion_cerrada WHERE emisor=$1 AND sesion=$2);
$$;

REVOKE ALL ON FUNCTION pacc.bloquear_sesion(text, text), pacc.sesion_bloqueada(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pacc.bloquear_sesion(text, text), pacc.sesion_bloqueada(text, text) TO pacc_app;

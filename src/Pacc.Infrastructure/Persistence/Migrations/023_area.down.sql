-- Las decisiones registradas se conservan en el historial común de 022.
DROP FUNCTION pacc.aprobar_area(bigint,text,bigint,text,bigint,uuid,text);
DROP FUNCTION pacc.exigir_director_area(bigint,bigint,bigint,text);
DROP FUNCTION pacc.dirige_area(bigint,bigint,bigint,text);
DROP FUNCTION pacc.exigir_sujeto_unico(bigint,text);
DROP TRIGGER serializar_vinculo ON pacc.usuario;
DROP FUNCTION pacc.serializar_vinculo();
DROP FUNCTION pacc.sujeto_unico(bigint,text);
DROP INDEX pacc.usuarios_por_sujeto;

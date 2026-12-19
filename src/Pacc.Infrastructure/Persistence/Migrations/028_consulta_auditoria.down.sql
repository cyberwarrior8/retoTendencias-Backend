-- La retirada del lector no modifica los eventos registrados.
DROP FUNCTION pacc.consultar_auditoria(bigint,text,text,text,timestamptz,timestamptz,timestamptz,bigint,integer);
DROP FUNCTION pacc.campos_auditor(jsonb);
DROP FUNCTION pacc.identificador_auditor(text);

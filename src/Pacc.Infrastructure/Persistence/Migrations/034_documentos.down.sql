-- No retirar referencias ni autorizaciones que ya estén en uso.
LOCK TABLE pacc.carga_documento,pacc.usuario IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pacc.carga_documento)
        OR EXISTS (SELECT FROM pacc.usuario WHERE 'compras.adjuntar'=ANY(permisos)) THEN
        RAISE EXCEPTION 'Conservar los documentos y permisos. Restaurar una copia independiente.';
    END IF;
END $$;
DROP FUNCTION pacc.avanzar_carga(bigint,bigint,text,uuid,text,text);
DROP FUNCTION pacc.abrir_carga(bigint,bigint,text,uuid,uuid,bigint,text,integer,text,date,date);
DROP FUNCTION pacc.exigir_documentos(bigint,bigint,text,boolean);
DROP TABLE pacc.carga_documento;
ALTER TABLE pacc.expediente DROP COLUMN carpeta_objetos;
UPDATE pacc.rol_delegable SET permisos=array_remove(permisos,'compras.adjuntar') WHERE rol='compras';

-- Conservar lotes y eventos. Deshabilitar las escrituras del catálogo antes de retirar el disparador.
DROP TRIGGER registrar_catalogo ON pacc.importacion_catalogo;
DROP FUNCTION pacc.auditar_catalogo(), pacc.campos_insumo(pacc.insumo);

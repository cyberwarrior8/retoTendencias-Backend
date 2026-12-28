-- Ejecutar con los servicios detenidos y una vez vencidas las sesiones afectadas.
DROP FUNCTION pacc.bloquear_sesion(text, text), pacc.sesion_bloqueada(text, text);
DROP TABLE pacc.sesion_cerrada;

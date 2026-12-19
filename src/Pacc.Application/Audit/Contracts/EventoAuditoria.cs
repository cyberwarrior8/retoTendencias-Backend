namespace Pacc.Application.Audit.Contracts;

public sealed record Instantanea(Dictionary<string, string?> Valores, bool HayCamposRestringidos);

public sealed record EventoAuditoria(long EventoId, string Actor, DateTimeOffset Instante, string Accion,
    string Entidad, string Clave, long Revision, string Correlacion, Instantanea? Anterior, Instantanea? Posterior);

public sealed record PaginaAuditoria(EventoAuditoria[] Eventos, string? Siguiente);

public sealed record FiltroAuditoria(string? Actor, string? Accion, DateTimeOffset? Desde, DateTimeOffset? Hasta,
    DateTimeOffset? Corte, long? Ultimo, int Limite);

namespace Pacc.Application.Approval.Contracts;

public sealed record RegistroRevision(long Revision, string Accion, string Autor, string? Motivo,
    string? EstadoAnterior, string Estado, DateTimeOffset Instante, string? Ubicacion);

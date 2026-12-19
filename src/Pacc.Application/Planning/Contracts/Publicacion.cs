using System.Text.Json.Serialization;

namespace Pacc.Application.Planning.Contracts;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record AccionVersion(string Accion, long RevisionEsperada, Guid ReferenciaOperacion, string? Motivo = null);

public sealed record DecisionVersion(long TenantId, long EjercicioId, long PeriodoId, long VersionId, long Revision,
    string Accion, string EstadoAnterior, string Estado, Guid ReferenciaOperacion, string Sujeto, string? Motivo,
    DateTimeOffset Instante, DateTimeOffset Corte, string Total, string Moneda);

public sealed record PublicacionPlan(long TenantId, long EjercicioId, long PeriodoId, long VersionId, long Revision,
    Guid ReferenciaOperacion, DateTimeOffset Instante, DateTimeOffset Corte, string Total, string Moneda);

public sealed record CanalPublicacion(bool InternoHabilitado);

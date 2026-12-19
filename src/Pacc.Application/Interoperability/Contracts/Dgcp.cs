using System.Text.Json.Serialization;

namespace Pacc.Application.Interoperability.Contracts;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record SolicitudDgcp(long RevisionEsperada, Guid ReferenciaOperacion, string Formato);

public sealed record DiagnosticoDgcp(string Codigo, string Campo);

public sealed record ValidacionDgcp(bool Valido, DiagnosticoDgcp? Error);

public sealed record ReciboDgcp(Guid ReferenciaOperacion, string Formato, string Canal, string Estado,
    DateTimeOffset Generado, long TenantId, long EjercicioId, long PeriodoId, long VersionId,
    long RevisionPublicacion, Guid ReferenciaPublicacion, DateTimeOffset Publicado, DateTimeOffset Corte,
    string Moneda, string Total, int Filas, DiagnosticoDgcp? Error);

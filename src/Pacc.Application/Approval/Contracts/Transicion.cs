using System.Text.Json.Serialization;

namespace Pacc.Application.Approval.Contracts;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record UbicacionCambio(string Seccion, int? Linea = null, int? Trimestre = null);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record AccionRequerimiento(string Accion, long RevisionEsperada, Guid ReferenciaOperacion,
    string? Motivo = null, UbicacionCambio? Ubicacion = null);

public sealed record Transicion(string RequerimientoId, long RevisionActual, string Estado, Guid ReferenciaOperacion,
    string Accion, string MontoAnual, string Moneda, DateTimeOffset Instante);

public sealed record EnRevision(string RequerimientoId, long RevisionActual, string Estado, long DepartamentoId,
    long PeriodoId, int Anio, string Moneda, string MontoAnual, int NumeroLineas, DateTimeOffset Instante,
    string EstadoPeriodo)
{
    public ContextoRequerimiento? Contexto { get; init; }
}

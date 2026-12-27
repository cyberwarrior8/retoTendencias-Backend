using System.Text.Json.Serialization;

namespace Pacc.Application.Planning.Contracts;

public sealed record EjercicioFiscal(long EjercicioId, int Anio, string Moneda);

public sealed record Periodo(long PeriodoId, long TenantId, long EjercicioId, int Anio, string Moneda,
    DateOnly Desde, DateOnly Hasta, string ZonaHoraria, string Estado, long Revision,
    bool EnPlazo, bool AdmiteCaptura, string[] Acciones);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record NuevoPeriodo(long EjercicioId, [property: JsonRequired] DateOnly Desde,
    [property: JsonRequired] DateOnly Hasta);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record CambioPeriodo(string Accion, long RevisionEsperada, string Motivo);

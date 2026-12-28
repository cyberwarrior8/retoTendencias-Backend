using System.Text.Json.Serialization;

namespace Pacc.Application.Planning.Contracts;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record DatosCabecera(long EjercicioId, int Anio, long PeriodoId, long DepartamentoId,
    Guid ReferenciaOperacion, long? ProyectoId = null, long? FuenteId = null, long? AreaId = null,
    long? ResponsableId = null, long? RevisionEsperada = null);

public sealed record CabeceraBorrador(string RequerimientoId, long Revision, string Estado, long EjercicioId,
    int Anio, string Moneda, long PeriodoId, long DepartamentoId, long? ProyectoId, long? FuenteId,
    long? AreaId, long? ResponsableId, int NumeroLineas, string MontoAnual, string EstadoPeriodo)
{
    public ContextoRequerimiento? Contexto { get; init; }
    public string? Proyecto { get; init; }
    public string? Fuente { get; init; }
    public string? Area { get; init; }
    public string? Responsable { get; init; }
}

public sealed record PeriodoCaptura(long PeriodoId, long EjercicioId, int Anio, string Moneda,
    DateOnly Desde, DateOnly Hasta);
public sealed record DepartamentoCaptura(long DepartamentoId, string Codigo, string Nombre);
public sealed record ProyectoCaptura(long ProyectoId, long EjercicioId, string Codigo, string Nombre);
public sealed record FuenteCaptura(long FuenteId, long EjercicioId, string Codigo, string Nombre);
public sealed record AreaCaptura(long AreaId, long DepartamentoId, string Codigo, string Nombre);
public sealed record ResponsableCaptura(long ResponsableId, long DepartamentoId, string Nombre);
public sealed record OpcionesCabecera(PeriodoCaptura[] Periodos, DepartamentoCaptura[] Departamentos,
    ProyectoCaptura[] Proyectos, FuenteCaptura[] Fuentes, AreaCaptura[] Areas, ResponsableCaptura[] Responsables);

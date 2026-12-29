using System.Text.Json.Serialization;

namespace Pacc.Application.Planning.Contracts;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record GenerarConsolidacion(long EjercicioId, long RevisionEsperada, Guid ReferenciaOperacion, string? Motivo = null);

public sealed record ElegibilidadPlan(long EjercicioId, long PeriodoId, long RevisionPeriodo,
    string EstadoPeriodo, string Moneda, CandidatoPlan[] Requerimientos);

public sealed record CandidatoPlan(string RequerimientoId, long DepartamentoId, long Revision,
    string Estado, int NumeroLineas, bool Elegible, string? MontoAnual)
{
    public string? Departamento { get; init; }
}

public sealed record ResultadoConsolidacion(long EjercicioId, long PeriodoId, long RevisionEsperada,
    Guid ReferenciaOperacion, DateTimeOffset Iniciada, string Estado, string? CodigoError, VersionPlan? Version);

public sealed record VersionPlan(long VersionId, long TenantId, long EjercicioId, long PeriodoId,
    Guid ReferenciaOperacion, DateTimeOffset Corte, DateTimeOffset Creada, string Criterios, long? RecuperadaDe,
    string Moneda, string Total, GrupoPlan[] Grupos, ExclusionPlan[] Exclusiones, DuplicadoPlan[] Duplicados);

public sealed record GrupoPlan(long GrupoId, long DepartamentoId, string CodigoUnspsc, string Rubro, int Trimestre,
    string CodigoUnidad, string CodigoAuxiliar, string Moneda, string Importe, OrigenPlan[] Origenes)
{
    public string? NombreUnspsc { get; init; }
    public string? NombreAuxiliar { get; init; }
    public string? NombreUnidad { get; init; }
    public string? Departamento { get; init; }
}

public sealed record OrigenPlan(string RequerimientoId, Guid LineaId, long Revision, int Trimestre,
    string CodigoInsumo, long RevisionInsumo, long? ProyectoId, long? FuenteId, string Cantidad,
    string PrecioUnitario, string Importe)
{
    public string? NombreInsumo { get; init; }
    public string? Proyecto { get; init; }
    public string? Fuente { get; init; }
}

public sealed record ExclusionPlan(string Requerimiento, long Revision, string Estado, int Lineas)
{
    public long? DepartamentoId { get; init; }
    public string? Departamento { get; init; }
}

public sealed record DuplicadoPlan(string RequerimientoId, Guid LineaId, long Revision, int Trimestre, long Repeticiones);

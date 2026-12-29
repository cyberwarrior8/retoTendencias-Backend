using System.Text.Json.Serialization;

namespace Pacc.Application.Planning.Contracts;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record RecuperarVersion(long VersionActualId, long RevisionEsperada, long RevisionPeriodo,
    Guid ReferenciaOperacion, string? Motivo = null);

public sealed record PeriodoPlan(long PeriodoId, long EjercicioId, int Anio, DateOnly Desde, DateOnly Hasta, string Moneda);

public sealed record HistorialPlan(long TenantId, long EjercicioId, long PeriodoId, long RevisionPeriodo,
    string EstadoPeriodo, VersionHistorica[] Versiones);

public sealed record VersionHistorica(long VersionId, long Revision, string Estado, bool Actual, bool PublicadaVigente,
    DateTimeOffset Creada, DateTimeOffset Corte, string Criterios, string Moneda, string Total, long? RecuperadaDe,
    Guid ReferenciaOperacion, string Sujeto, string? Motivo);

public sealed record ComparacionPlan(long TenantId, long EjercicioId, long PeriodoId, CortePlan Antes, CortePlan Despues,
    bool CambioCriterios, DiferenciaGrupo[] Grupos, DiferenciaOrigen[] Origenes);

public sealed record CortePlan(long VersionId, DateTimeOffset Corte, string Criterios, string Moneda, string Total);

public sealed record ClaveGrupoPlan(long DepartamentoId, string CodigoUnspsc, string Rubro, int Trimestre,
    string CodigoUnidad, string CodigoAuxiliar, string Moneda);

public sealed record DiferenciaGrupo(string Tipo, ClaveGrupoPlan Clave, long? GrupoAnteriorId, long? GrupoPosteriorId,
    string? ImporteAnterior, string? ImportePosterior, bool CambioProcedencia)
{
    public string? NombreUnspsc { get; init; }
    public string? NombreAuxiliar { get; init; }
    public string? NombreUnidad { get; init; }
    public string? Departamento { get; init; }
}

public sealed record DiferenciaOrigen(string Tipo, long? GrupoAnteriorId, long? GrupoPosteriorId, bool CambioClave,
    OrigenPlan? Antes, OrigenPlan? Despues);

using System.Text.Json.Serialization;

namespace Pacc.Application.Procurement.Contracts;

public sealed record ModalidadCompra(string Codigo, string Nombre, DateOnly Desde, DateOnly? Hasta);

public sealed record LineaCompra(long EjercicioId, long PeriodoId, long VersionId, long GrupoId,
    long RevisionPublicada, DateTimeOffset Corte, long DepartamentoId, int Trimestre,
    string CodigoUnspsc, string Rubro, string CodigoUnidad, string CodigoAuxiliar, string Moneda,
    string Importe, bool Elegible, string? Bloqueo, int Origenes, long[] ProcesosActivos, int Anio)
{
    public ContextoRequerimiento? Contexto { get; init; }
}

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record IniciarCompra(long VersionId, long GrupoId, long RevisionEsperada,
    string Modalidad, Guid ReferenciaOperacion);

public sealed record ProcesoCompra(long ProcesoId, string Numero, long ExpedienteId,
    long EjercicioId, long PeriodoId, long VersionId, long GrupoId, long Revision, string Estado,
    string Modalidad, string Moneda, string Importe, Guid ReferenciaOperacion, DateTimeOffset Creado, int Anio);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record GenerarSolicitud(long RevisionEsperada, Guid ReferenciaOperacion);

public sealed record SolicitudCompra(long SolicitudId, string Numero, Guid ReferenciaOperacion, DateTimeOffset Creada);

public sealed record FichaCompra(ProcesoCompra Proceso, SolicitudCompra? Solicitud);

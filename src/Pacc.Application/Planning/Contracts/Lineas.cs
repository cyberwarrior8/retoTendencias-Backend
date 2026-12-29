using System.Text.Json.Serialization;

namespace Pacc.Application.Planning.Contracts;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record DatosLinea(string Rubro, string CodigoInsumo, long RevisionInsumo, string PrecioUnitario,
    string CantidadT1, string CantidadT2, string CantidadT3, string CantidadT4,
    Guid? LineaId = null, string? DescripcionTecnica = null, string? CodigoUnspsc = null,
    string? CodigoAuxiliar = null, string? CodigoUnidad = null);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record GuardarLineas(long RevisionEsperada, Guid ReferenciaOperacion, DatosLinea[] Lineas);

public sealed record LineaValidada(int Posicion, Guid? LineaId, string Rubro, string CodigoInsumo, long RevisionInsumo,
    string? DescripcionTecnica, decimal PrecioUnitario, decimal CantidadT1, decimal CantidadT2, decimal CantidadT3,
    decimal CantidadT4, string? CodigoUnspsc, string? CodigoAuxiliar, string? CodigoUnidad, decimal ImporteAnual);

public sealed record LineaBorrador(Guid LineaId, string? Rubro, string CodigoInsumo, long RevisionInsumo,
    string NombreInsumo, string? DescripcionTecnica, string CodigoUnspsc, string CodigoAuxiliar,
    string CodigoUnidad, string PrecioUnitario, string CantidadT1, string CantidadT2, string CantidadT3,
    string CantidadT4, string ImporteT1, string ImporteT2, string ImporteT3, string ImporteT4, string ImporteAnual)
{
    public string? NombreUnspsc { get; init; }
    public string? NombreAuxiliar { get; init; }
    public string? NombreUnidad { get; init; }
}

public sealed record DetalleBorrador(string RequerimientoId, long Revision, string Estado, string Moneda,
    string MontoAnual, LineaBorrador[] Lineas);

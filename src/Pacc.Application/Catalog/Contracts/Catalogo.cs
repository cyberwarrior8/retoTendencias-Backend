using System.Text.Json.Serialization;

namespace Pacc.Application.Catalog.Contracts;

public sealed record ConsultaCatalogo(string? Texto, string? Codigo, DateOnly? Fecha, string? Vista,
    string? Estado, int? Pagina, int? Tamano);

public sealed record InsumoCatalogo(string Codigo, string Nombre, string? DescripcionTecnica,
    string CodigoUnspsc, string CodigoAuxiliar, string CodigoUnidad, string PrecioReferencia,
    string Estado, DateOnly VigenteDesde, long Revision, long RevisionActual, bool Vigente)
{
    public string? NombreUnspsc { get; init; }
    public string? NombreAuxiliar { get; init; }
    public string? NombreUnidad { get; init; }
}

public sealed record PaginaCatalogo(DateOnly Fecha, string Vista, int Pagina, int Tamano,
    string? Moneda, long Total, InsumoCatalogo[] Items);

public sealed record ReferenciaCatalogo(string Codigo, string Nombre);
public sealed record ReferenciasCatalogo(ReferenciaCatalogo[] Unspsc, ReferenciaCatalogo[] Auxiliares,
    ReferenciaCatalogo[] Unidades);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record DatosInsumo(string Codigo, string Nombre, string? DescripcionTecnica,
    string CodigoUnspsc, string CodigoAuxiliar, string CodigoUnidad, string PrecioReferencia,
    string Estado, string VigenteDesde, string ReferenciaOperacion, long? RevisionEsperada = null);

public sealed record ResultadoCatalogo(Guid ImportacionId, string ReferenciaOperacion, string Estado, RevisionInsumo[] Filas);

public sealed record ReferenciaAdministrada(string Tipo, string Codigo, string Nombre, bool Activo, long Revision);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record CambioReferencia(string Tipo, string Codigo, string Nombre,
    [property: JsonRequired] bool Activo, [property: JsonRequired] long RevisionEsperada);

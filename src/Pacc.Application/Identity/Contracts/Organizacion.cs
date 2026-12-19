using System.Text.Json.Serialization;

namespace Pacc.Application.Identity.Contracts;

public sealed record NodoOrganizacion(long NodoId, string Tipo, string Codigo, string Nombre, long? PadreId,
    bool Activa, long? ResponsableId, string? ResponsableNombre, long Revision);

public sealed record ResponsableDisponible(long UsuarioId, string Nombre, long DepartamentoId);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record DatosNodo(string Tipo, string Codigo, string Nombre, [property: JsonRequired] long? PadreId,
    [property: JsonRequired] long? ResponsableId, long? RevisionEsperada = null);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record EstadoNodo([property: JsonRequired] bool Activa, long RevisionEsperada);

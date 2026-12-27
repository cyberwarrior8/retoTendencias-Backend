using System.Text.Json.Serialization;

namespace Pacc.Application.Identity.Contracts;

public sealed record RolDelegable(string Rol, string Ambito, string[] Permisos);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record AsignacionRol(string Rol, string[] Permisos, long RevisionEsperada);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record EdicionAccesoInicial(string Rol, string[] Permisos, long RevisionEsperada, string? AmbitoEsperado);

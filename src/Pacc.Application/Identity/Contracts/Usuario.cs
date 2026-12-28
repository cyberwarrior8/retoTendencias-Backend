using System.Text.Json.Serialization;

namespace Pacc.Application.Identity.Contracts;

public sealed record Usuario(long Id, long TenantId, string Nombre, string Correo, long DepartamentoId,
    string Estado, string Rol, long Revision, string Resultado, string? Pendiente, string[] Permisos,
    [property: JsonIgnore] string Emisor, [property: JsonIgnore] string Cuenta,
    [property: JsonIgnore] string? Sujeto, [property: JsonIgnore] long RevocadoHasta,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] AccesoInicial? AccesoInicial = null,
    bool AltaTemporal = false)
{
    public string? Departamento { get; init; }
}

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record AccesoInicial(string Rol, string[] Permisos);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record AltaUsuario(string Nombre, string Correo, long DepartamentoId, AccesoInicial? AccesoInicial = null);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record EdicionUsuario(string Nombre, long DepartamentoId, long RevisionEsperada);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record AccionUsuario(string Accion, long RevisionEsperada);

public sealed record ResultadoProveedor(bool Confirmado, string? Sujeto, string Codigo);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record RevisionClave(long RevisionEsperada);

using System.Text.Json.Serialization;

namespace Pacc.Application.Identity.Contracts;

public sealed record AdministradorInstitucional(string Estado, long Revision);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record SolicitudAdministrador([property: JsonRequired] long RevisionEsperada, string? Nombre = null,
    string? Correo = null);

public sealed record VistaClave(Guid Referencia, string ClaveTemporal, int Segundos)
{
    public override string ToString() => nameof(VistaClave);
}

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record ConfirmacionClave(Guid Referencia, bool Guardada);

public sealed record CuentaTemporal(string Emisor, string Cuenta, string Correo, string? Sujeto);

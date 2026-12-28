namespace Pacc.Application.Identity.Contracts;

public sealed record SesionAutorizada(string Sujeto, long TenantId, string Institucion,
    string Rol, long? DepartamentoId, string[] Permisos)
{
    public string? Departamento { get; init; }
}

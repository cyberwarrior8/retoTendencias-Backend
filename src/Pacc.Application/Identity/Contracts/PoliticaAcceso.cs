namespace Pacc.Application.Identity.Contracts;

public static class PoliticaAcceso
{
    // La institución y el departamento proceden del recurso ya resuelto por el servidor.
    // Un recurso sin departamento exige alcance de toda la institución.
    public static void Exigir(this SesionAutorizada actor, string permiso, long tenantId, long? departamentoId)
    {
        if (actor.TenantId <= 0 || !actor.Permisos.Contains(permiso, StringComparer.Ordinal))
            throw new FalloOperacion(403);
        if (actor.TenantId != tenantId ||
            actor.DepartamentoId is not null && actor.DepartamentoId != departamentoId)
            throw new FalloOperacion(404);
    }
}

using System.Text.RegularExpressions;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;

namespace Pacc.Application.Identity.Commands;

public sealed class AdministrarOrganizacion(IOrganizacion repositorio)
{
    private static void Autorizar(SesionAutorizada actor)
    {
        if (actor.TenantId <= 0 || actor.DepartamentoId is not null ||
            !actor.Permisos.Contains("organizacion.administrar"))
            throw new FalloOperacion(403);
    }

    public Task<NodoOrganizacion[]> ListarAsync(SesionAutorizada actor, bool incluirInactivos, CancellationToken ct)
    {
        Autorizar(actor);
        return repositorio.LeerAsync(actor.TenantId, null, incluirInactivos, ct);
    }

    public async Task<NodoOrganizacion> ConsultarAsync(SesionAutorizada actor, long id, CancellationToken ct)
    {
        Autorizar(actor);
        return (await repositorio.LeerAsync(actor.TenantId, id, true, ct)).SingleOrDefault() ?? throw new FalloOperacion(404);
    }

    public Task<ResponsableDisponible[]> ResponsablesAsync(SesionAutorizada actor, CancellationToken ct)
    {
        Autorizar(actor);
        return repositorio.ResponsablesAsync(actor.TenantId, ct);
    }

    public Task<NodoOrganizacion> GuardarAsync(SesionAutorizada actor, long? id, DatosNodo datos, CancellationToken ct)
    {
        Autorizar(actor);
        if (id is null ? datos.RevisionEsperada is not null : datos.RevisionEsperada is not > 0)
            throw Invalido("revisionEsperada", "Indique la revisión positiva solo al editar.");
        var nodo = datos with
        {
            Codigo = datos.Codigo?.Trim().ToUpperInvariant() ?? "",
            Nombre = datos.Nombre?.Trim() ?? ""
        };
        if (nodo.Tipo is not ("direccion" or "departamento" or "unidad" or "centro_costo" or "area"))
            throw Invalido("tipo", "Seleccione un tipo de nodo válido.");
        if (!Regex.IsMatch(nodo.Codigo, @"\A[A-Z0-9_-]{1,32}\z"))
            throw Invalido("codigo", "Use de 1 a 32 letras, dígitos, guiones o guiones bajos.");
        if (nodo.Nombre.Length is < 1 or > 200 || nodo.Nombre.Any(char.IsControl))
            throw Invalido("nombre", "Indique un nombre de hasta 200 caracteres.");
        if ((nodo.Tipo == "direccion") != (nodo.PadreId is null) || nodo.PadreId is <= 0)
            throw Invalido("padreId", "Solo las direcciones carecen de nodo superior.");
        if (nodo.ResponsableId is <= 0)
            throw Invalido("responsableId", "Seleccione un usuario disponible.");
        return repositorio.GuardarAsync(actor, id, nodo.RevisionEsperada, nodo, ct);
    }

    public Task<NodoOrganizacion> CerrarAsync(SesionAutorizada actor, long id, EstadoNodo estado, CancellationToken ct)
    {
        Autorizar(actor);
        if (estado.Activa)
            throw Invalido("activa", "Para reutilizar un código cerrado, cree una versión nueva.");
        if (estado.RevisionEsperada <= 0)
            throw Invalido("revisionEsperada", "Indique la revisión positiva.");
        return repositorio.GuardarAsync(actor, id, estado.RevisionEsperada, null, ct);
    }

    private static FalloOperacion Invalido(string campo, string detalle) =>
        new(422, campo: campo, detalle: detalle);
}

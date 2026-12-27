using Pacc.Application.Identity.Contracts;
using Pacc.Application.Planning.Contracts;
using Pacc.Application.Planning.Ports;

namespace Pacc.Application.Planning.Commands;

public sealed class AdministrarPeriodos(IPeriodos repo)
{
    private static bool Lectura(SesionAutorizada actor)
    {
        var administra = actor.DepartamentoId is null && actor.Permisos.Contains("periodos.administrar");
        if (actor.TenantId <= 0 || !(administra || actor.Permisos.Contains("periodos.consultar")))
            throw new FalloOperacion(403);
        return administra;
    }

    public Task<int> MilisegundosHastaMedianocheAsync(SesionAutorizada actor, CancellationToken ct) =>
        actor.TenantId > 0 ? repo.MilisegundosHastaMedianocheAsync(actor.TenantId, ct) : throw new FalloOperacion(403);

    public Task<EjercicioFiscal[]> EjerciciosAsync(SesionAutorizada actor, CancellationToken ct)
    {
        Lectura(actor);
        return repo.EjerciciosAsync(actor.TenantId, ct);
    }

    public Task<Periodo[]> ListarAsync(SesionAutorizada actor, long? ejercicio, CancellationToken ct) =>
        repo.ConsultarAsync(actor.TenantId, ejercicio, null, Lectura(actor), ct);

    public async Task<Periodo> ConsultarAsync(SesionAutorizada actor, long id, CancellationToken ct) =>
        (await repo.ConsultarAsync(actor.TenantId, null, id, Lectura(actor), ct)).SingleOrDefault()
            ?? throw new FalloOperacion(404);

    public Task<Periodo> CrearAsync(SesionAutorizada actor, NuevoPeriodo nuevo, CancellationToken ct)
    {
        actor.Exigir("periodos.administrar", actor.TenantId, null);
        if (nuevo.EjercicioId <= 0)
            throw new FalloOperacion(422, campo: "ejercicioId", detalle: "Seleccione el ejercicio.");
        if (nuevo.Hasta < nuevo.Desde || nuevo.Desde.Year != nuevo.Hasta.Year)
            throw new FalloOperacion(422, campo: "hasta", detalle: "Use un intervalo ordenado del mismo año.");
        return repo.GuardarAsync(actor.TenantId, actor.Sujeto, nuevo, ct);
    }

    public Task<Periodo> CambiarAsync(SesionAutorizada actor, long id, CambioPeriodo cambio, CancellationToken ct)
    {
        actor.Exigir("periodos.administrar", actor.TenantId, null);
        if (cambio.RevisionEsperada <= 0)
            throw new FalloOperacion(422, campo: "revisionEsperada", detalle: "Consulte la revisión vigente.");
        if (cambio.Accion is not ("suspender" or "reanudar"))
            throw new FalloOperacion(422, campo: "accion", detalle: "Seleccione una acción válida.");
        if (string.IsNullOrWhiteSpace(cambio.Motivo) || cambio.Motivo.Length > 500)
            throw new FalloOperacion(422, campo: "motivo", detalle: "Indique el motivo en un máximo de 500 caracteres.");
        return repo.CambiarAsync(actor.TenantId, actor.Sujeto, id, cambio with { Motivo = cambio.Motivo.Trim() }, ct);
    }
}

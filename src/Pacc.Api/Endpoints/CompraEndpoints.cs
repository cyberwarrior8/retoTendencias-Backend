using Pacc.Api.Auth;
using Pacc.Application.Procurement.Commands;
using Pacc.Application.Procurement.Contracts;

namespace Pacc.Api.Endpoints;

internal static class CompraEndpoints
{
    internal static void MapCompras(this WebApplication app)
    {
        var rutas = app.MapGroup("/api/v1/compras").RequireAuthorization().WithTags("Compras");
        var modalidades = rutas.MapGet("/modalidades", (HttpContext http, GestionarProcesos servicio, CancellationToken ct) =>
            servicio.ModalidadesAsync(http.Sesion(), ct)).WithName("ModalidadesCompra")
            .WithSummary("Consultar las modalidades vigentes de la institución");
        var lineas = rutas.MapGet("/lineas", (HttpContext http, GestionarProcesos servicio, CancellationToken ct) =>
            servicio.LineasAsync(http.Sesion(), ct)).WithName("LineasCompra")
            .WithSummary("Consultar las líneas publicadas y el motivo de bloqueo en compras");
        var iniciar = rutas.MapPost("/procesos", (IniciarCompra datos, HttpContext http, GestionarProcesos servicio, CancellationToken ct) =>
            servicio.IniciarAsync(http.Sesion(), datos, ct)).WithName("IniciarProcesoCompra")
            .WithSummary("Abrir un proceso con expediente y reservar todos los orígenes en una transacción")
            .WithDescription("Use la revisión publicada y un UUID por intención. Si se pierde la respuesta, " +
                "consulte la operación antes de repetir el comando idéntico. El importe lo determina la línea publicada.");
        var proceso = rutas.MapGet("/procesos/{id:long}", (long id, HttpContext http, GestionarProcesos servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), id, null, ct)).WithName("ConsultarProcesoCompra")
            .WithSummary("Consultar el proceso y su expediente en la misma institución");
        var recibo = rutas.MapGet("/operaciones/{referencia:guid}", (Guid referencia, HttpContext http, GestionarProcesos servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), null, referencia, ct)).WithName("ReciboProcesoCompra")
            .WithSummary("Consultar el recibo de una apertura propia");
        foreach (var ruta in new[] { modalidades, lineas, iniciar, proceso, recibo })
            foreach (var estado in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
                ruta.Produces<ApiProblem>(estado, "application/problem+json");
    }
}

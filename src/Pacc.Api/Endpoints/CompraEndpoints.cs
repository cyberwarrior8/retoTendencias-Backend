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
        var lista = rutas.MapGet("/procesos", (HttpContext http, GestionarProcesos servicio, CancellationToken ct) =>
            servicio.ListarAsync(http.Sesion(), ct)).WithName("ListarProcesosCompra")
            .WithSummary("Recuperar procesos y solicitudes, incluidos los expedientes pendientes de solicitud");
        var generar = rutas.MapPost("/procesos/{id:long}/solicitud",
            (long id, GenerarSolicitud datos, HttpContext http, GestionarProcesos servicio, CancellationToken ct) =>
                servicio.GenerarAsync(http.Sesion(), id, datos, ct)).WithName("GenerarSolicitudCompra")
            .WithSummary("Generar la única solicitud del proceso confirmado")
            .WithDescription("Use la revisión del proceso y un UUID estable. Si se pierde la respuesta, consulte los " +
                "procesos o repita la misma intención. Ante SOLICITUD_EXISTENTE, recupere el vínculo en la lista.");
        var solicitud = rutas.MapGet("/solicitudes/{id:long}", (long id, HttpContext http, GestionarProcesos servicio, CancellationToken ct) =>
            servicio.SolicitudAsync(http.Sesion(), id, ct)).WithName("ConsultarSolicitudCompra")
            .WithSummary("Consultar solicitud, expediente, modalidad y línea de origen");
        const string movimientos = "/solicitudes/{id:long}/ejecucion";
        var historial = rutas.MapGet(movimientos, (long id, HttpContext http, GestionarEjecucion servicio, CancellationToken ct) =>
            servicio.ConsultarAsync(http.Sesion(), id, ct)).WithName("ConsultarEjecucionCompra")
            .WithSummary("Consultar la cadena de ejecución de una solicitud y su línea publicada");
        var registrar = rutas.MapPost(movimientos,
            (long id, RegistrarEjecucion datos, HttpContext http, GestionarEjecucion servicio, CancellationToken ct) =>
                servicio.RegistrarAsync(http.Sesion(), id, datos, ct)).WithName("RegistrarEjecucionCompra")
            .WithSummary("Registrar una orden, contrato, recepción, factura o pago")
            .WithDescription("Use tipo orden con origenId null o contrato con el registro de la orden. " +
                "Una recepcion apunta a la orden sin contratos o a un contrato. Una factura apunta a la recepcion y un pago a la factura. " +
                "Número único por institución y tipo. Importe con dos decimales. Para factura y pago envíe cantidad null. " +
                "En los otros casos use hasta cuatro decimales. La fecha pertenece al ejercicio y no precede al origen. " +
                "Reutilice el mismo UUID y cuerpo si se pierde la respuesta.");
        foreach (var ruta in new[] { modalidades, lineas, iniciar, proceso, recibo, lista, generar, solicitud, historial, registrar })
            foreach (var estado in new[] { 400, 401, 403, 404, 409, 422, 500, 503 })
                ruta.Produces<ApiProblem>(estado, "application/problem+json");
    }
}

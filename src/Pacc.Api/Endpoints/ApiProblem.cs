using System.Diagnostics;

namespace Pacc.Api.Endpoints;

internal sealed record ApiProblem(int Status, string Code, string Title, string CorrelationId,
    IDictionary<string, string[]>? Errors)
{
    internal static ApiProblem Create(int status, string correlationId,
        IDictionary<string, string[]>? errors = null)
    {
        var (code, title) = status switch
        {
            401 => ("SESION_REQUERIDA", "Inicie sesión para continuar."),
            403 => ("PERMISO_INSUFICIENTE", "La acción requiere otro permiso."),
            404 => ("NO_ENCONTRADO", "No se encontró el recurso."),
            409 => ("REVISION_DESACTUALIZADA", "Consulte la revisión vigente."),
            422 => ("ENTRADA_INVALIDA", "Revise los campos indicados."),
            _ => ("ERROR_INTERNO", "No se pudo completar la solicitud.")
        };
        return new(status, code, title, correlationId, errors);
    }

    internal static IResult Result(HttpContext http, int status, IDictionary<string, string[]>? errors = null)
    {
        var correlation = Activity.Current?.TraceId.ToString() ?? http.TraceIdentifier;
        return Results.Json(Create(status, correlation, errors), statusCode: status,
            contentType: "application/problem+json");
    }
}

internal static class ContractErrors
{
    internal static void UseContractErrors(this WebApplication app)
    {
        app.UseWhen(ctx => ctx.Request.Path.StartsWithSegments("/api/v1"), api =>
        {
            api.UseExceptionHandler(error => error.Run(ctx => ApiProblem.Result(ctx, 500).ExecuteAsync(ctx)));
            api.UseStatusCodePages(ctx =>
            {
                var http = ctx.HttpContext;
                var status = http.Response.StatusCode;
                return status is 401 or 403 or 404
                    ? ApiProblem.Result(http, status).ExecuteAsync(http)
                    : Task.CompletedTask;
            });
        });
    }
}

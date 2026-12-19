using System.Diagnostics;
using Pacc.Application;

namespace Pacc.Api.Endpoints;

internal sealed record ApiProblem(int Status, string Code, string Title, string CorrelationId,
    IDictionary<string, string[]>? Errors)
{
    internal static ApiProblem Create(int status, string correlationId,
        IDictionary<string, string[]>? errors = null)
    {
        var (code, title) = status switch
        {
            400 => ("SOLICITUD_INVALIDA", "Revise el cuerpo de la solicitud."),
            401 => ("SESION_REQUERIDA", "Inicie sesión para continuar."),
            403 => ("PERMISO_INSUFICIENTE", "La acción requiere otro permiso."),
            404 => ("NO_ENCONTRADO", "No se encontró el recurso."),
            409 => ("REVISION_OBSOLETA", "Consulte la revisión vigente."),
            422 => ("ENTRADA_INVALIDA", "Revise los campos indicados."),
            503 => ("DEPENDENCIA_NO_DISPONIBLE", "Servicio temporalmente no disponible."),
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
            api.Use(async (http, next) =>
            {
                try
                {
                    await next(http);
                }
                catch (FalloOperacion error) when (!http.Response.HasStarted)
                {
                    var problem = ApiProblem.Create(error.Status, Activity.Current?.TraceId.ToString() ?? http.TraceIdentifier);
                    var response = problem with
                    {
                        Code = error.Codigo ?? problem.Code,
                        Title = error.Detalle ?? problem.Title,
                        Errors = error.Campo is null ? null :
                            new Dictionary<string, string[]> { [error.Campo] = [error.Detalle ?? problem.Title] }
                    };
                    await Results.Json(response, statusCode: error.Status, contentType: "application/problem+json")
                        .ExecuteAsync(http);
                }
                catch (BadHttpRequestException error) when (!http.Response.HasStarted && error.StatusCode == 400)
                {
                    await ApiProblem.Result(http, 400).ExecuteAsync(http);
                }
            });
            api.UseStatusCodePages(ctx =>
            {
                var http = ctx.HttpContext;
                var status = http.Response.StatusCode;
                return status is 400 or 401 or 403 or 404
                    ? ApiProblem.Result(http, status).ExecuteAsync(http)
                    : Task.CompletedTask;
            });
        });
    }
}

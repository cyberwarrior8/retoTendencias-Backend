using Pacc.Infrastructure;

namespace Pacc.Api.Bootstrap;

internal sealed record HealthResponse(string Status);
internal sealed record HealthProblem(int Status, string Title, string Code, string[] Services,
    string CorrelationId, string Type);

internal static class LocalHealth
{
    internal static void AddLocalHealth(this WebApplicationBuilder builder)
    {
        var password = builder.Configuration["PaccLocalPassword"];
        if (string.IsNullOrWhiteSpace(password))
            throw new InvalidOperationException("Falta la clave local. Use python infra/dev.py up.");

        builder.Services.AddSingleton(new HttpClient(new HttpClientHandler
        {
            UseProxy = false,
            AllowAutoRedirect = false
        }));
        var mailPort = builder.Configuration.GetValue<int?>("Avisos:Puerto");
        builder.Services.AddSingleton(sp => new LocalReadiness(password, sp.GetRequiredService<HttpClient>(), mailPort));
    }

    internal static void MapLocalHealth(this WebApplication app)
    {
        app.MapGet("/health", () => Results.Ok(new HealthResponse("alive")))
            .Produces<HealthResponse>();
        app.MapGet("/health/ready", async (LocalReadiness checks, HttpContext http, CancellationToken token) =>
        {
            var failed = await checks.FailuresAsync(token);
            return failed.Length == 0
                ? Results.Ok(new HealthResponse("ready"))
                : Results.Json(new HealthProblem(503, "Dependencias locales no disponibles",
                    "DEPENDENCY_UNAVAILABLE", failed,
                    System.Diagnostics.Activity.Current?.TraceId.ToString() ?? http.TraceIdentifier,
                    "https://tools.ietf.org/html/rfc9110#section-15.6.4"),
                    statusCode: 503, contentType: "application/problem+json");
        }).Produces<HealthResponse>().Produces<HealthProblem>(503, "application/problem+json");
    }
}

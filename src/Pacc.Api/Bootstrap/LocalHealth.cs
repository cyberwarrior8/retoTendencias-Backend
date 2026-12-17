using Pacc.Infrastructure;

namespace Pacc.Api.Bootstrap;

internal sealed record HealthResponse(string Status);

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
        builder.Services.AddSingleton(sp => new LocalReadiness(password, sp.GetRequiredService<HttpClient>()));
    }

    internal static void MapLocalHealth(this WebApplication app)
    {
        app.MapGet("/health", () => Results.Ok(new HealthResponse("alive")))
            .Produces<HealthResponse>();
        app.MapGet("/health/ready", async (LocalReadiness checks, CancellationToken token) =>
        {
            var failed = await checks.FailuresAsync(token);
            return failed.Length == 0
                ? Results.Ok(new HealthResponse("ready"))
                : Results.Problem(statusCode: 503, title: "Dependencias locales no disponibles",
                    extensions: new Dictionary<string, object?>
                    {
                        ["code"] = "DEPENDENCY_UNAVAILABLE",
                        ["services"] = failed,
                        ["correlationId"] = System.Diagnostics.Activity.Current?.TraceId.ToString()
                    });
        }).Produces<HealthResponse>().ProducesProblem(503);
    }
}

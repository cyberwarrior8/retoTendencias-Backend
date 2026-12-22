using System.Net;
using System.Security.Cryptography;
using System.Text;
using Npgsql;
using Pacc.Api.Bootstrap;
using Pacc.Api.Endpoints;
using Pacc.Infrastructure;

namespace Pacc.Services;

internal static class ServiceHost
{
    internal static void AddService(this WebApplicationBuilder builder, bool administrar)
    {
        builder.AddBaseInstitucional();
        builder.AddIdentidad(administrar);
        if (builder.Environment.IsDevelopment() && builder.Configuration.GetValue<bool>("LocalProbes"))
        {
            var password = builder.Configuration["PaccLocalPassword"] ??
                throw new InvalidOperationException("Falta la clave local de PostgreSQL.");
            builder.Services.AddSingleton(new HttpClient(new HttpClientHandler
                { UseProxy = false, AllowAutoRedirect = false }));
            var mailPort = builder.Configuration.GetValue<int?>("Avisos:Puerto");
            builder.Services.AddSingleton(sp => new LocalReadiness(password, sp.GetRequiredService<HttpClient>(), mailPort));
        }
    }

    internal static void UseService(this WebApplication app, params string[] dependencies)
    {
        var key = app.Configuration["GatewayKey"];
        if (string.IsNullOrWhiteSpace(key) || key.Length < 32)
            throw new InvalidOperationException("Falta la clave interna del servicio.");
        var expected = Encoding.UTF8.GetBytes(key);
        app.Use(async (context, next) =>
        {
            var headers = context.Request.Headers;
            if (!CryptographicOperations.FixedTimeEquals(expected, Encoding.UTF8.GetBytes(headers["X-Pacc-Key"].ToString())))
            {
                context.Response.StatusCode = StatusCodes.Status403Forbidden;
                return;
            }
            headers.Remove("X-Pacc-Key");
            if (IPAddress.TryParse(headers["X-Pacc-Ip"], out var client))
                context.Connection.RemoteIpAddress = client;
            await next(context);
        });
        app.UseContractErrors();
        app.UseAuthentication();
        app.UseAuthorization();
        app.MapGet("/health", () => Results.Ok(new { status = "alive" }));
        app.MapGet("/health/ready", async (HttpContext context, NpgsqlDataSource db, CancellationToken ct) =>
        {
            string[] failures;
            if (context.RequestServices.GetService<LocalReadiness>() is { } local)
                failures = await local.FailuresAsync(ct, dependencies);
            else
            {
                try
                {
                    await using var command = db.CreateCommand("SELECT 1");
                    await command.ExecuteScalarAsync(ct);
                    failures = [];
                }
                catch (NpgsqlException)
                {
                    failures = ["postgres"];
                }
            }

            return Results.Json(new { services = failures }, statusCode: failures.Length == 0 ? 200 : 503);
        });
    }
}

using System.Net.Sockets;
using System.Text.Json;
using Npgsql;
using Pacc.Infrastructure.Notifications;

namespace Pacc.Infrastructure;

public sealed class LocalReadiness(string password, HttpClient http, int? mailPort)
{
    private readonly string connectionString = new NpgsqlConnectionStringBuilder
    {
        Host = "127.0.0.1",
        Port = 15432,
        Database = "pacc",
        Username = "pacc_app",
        Password = password,
        Timeout = 2,
        CommandTimeout = 2,
        Pooling = false
    }.ConnectionString;

    public async Task<string[]> FailuresAsync(CancellationToken cancellation, params string[] dependencies)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        timeout.CancelAfter(TimeSpan.FromSeconds(3));
        var token = timeout.Token;
        var checks = await Task.WhenAll(
            Probe("postgres", DatabaseAsync),
            Probe("keycloak", IdentityAsync),
            Probe("minio", StorageAsync),
            Probe("mailpit", MailAsync));
        return checks.OfType<string>().ToArray();

        async Task<string?> Probe(string service, Func<CancellationToken, Task<bool>> check)
        {
            if (dependencies.Length > 0 && !dependencies.Contains(service))
                return null;
            try
            {
                return await check(token) ? null : service;
            }
            catch (Exception e) when (e is NpgsqlException or IOException or SocketException
                or HttpRequestException or OperationCanceledException or JsonException)
            {
                return service;
            }
        }
    }

    private async Task<bool> DatabaseAsync(CancellationToken token)
    {
        await using var connection = new NpgsqlConnection(connectionString);
        await connection.OpenAsync(token);
        await using var query = new NpgsqlCommand(
            "SELECT count(*) FROM demo.instituciones WHERE codigo IN ('A','B')", connection);
        return await query.ExecuteScalarAsync(token) is 2L;
    }

    private async Task<bool> IdentityAsync(CancellationToken token)
    {
        const string issuer = "http://127.0.0.1:18080/realms/pacc";
        var metadata = await http.GetStringAsync(issuer + "/.well-known/openid-configuration", token);
        using var doc = JsonDocument.Parse(metadata);
        return doc.RootElement.ValueKind == JsonValueKind.Object &&
            doc.RootElement.TryGetProperty("issuer", out var value) && value.ValueEquals(issuer);
    }

    private async Task<bool> StorageAsync(CancellationToken token)
    {
        using var result = await http.GetAsync("http://127.0.0.1:19000/minio/health/ready", token);
        return result.IsSuccessStatusCode;
    }

    private async Task<bool> MailAsync(CancellationToken token)
    {
        var port = mailPort ?? CorreoLocal.PuertoPredeterminado;
        if (port is < 1 or > 65535)
            return false;
        using var client = new TcpClient();
        await client.ConnectAsync("127.0.0.1", port, token);
        using var reader = new StreamReader(client.GetStream());
        return (await reader.ReadLineAsync(token))?.StartsWith("220 ") == true;
    }
}

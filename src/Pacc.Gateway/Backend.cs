using System.Text.Json;
using Yarp.ReverseProxy.Forwarder;

namespace Pacc.Gateway;

internal sealed class Backend : HttpTransformer
{
    private readonly string key;
    public string Name { get; }
    public string Address { get; }

    public Backend(string name, IConfiguration configuration)
    {
        Name = name;
        var config = configuration.GetSection($"Services:{name}");
        if (!Uri.TryCreate(config["Address"], UriKind.Absolute, out var uri) ||
            !(uri.Scheme == "https" || (uri.Scheme == "http" && uri.IsLoopback)) ||
            uri.UserInfo.Length > 0 || uri.PathAndQuery != "/" || uri.Fragment.Length > 0)
            throw new InvalidOperationException($"Destino interno inválido para {name}.");
        Address = uri.AbsoluteUri;
        key = config["Key"] ?? "";
        if (string.IsNullOrWhiteSpace(key) || key.Length < 32)
            throw new InvalidOperationException($"Falta la clave interna de {name}.");
    }

    public override async ValueTask TransformRequestAsync(HttpContext context, HttpRequestMessage request,
        string destinationPrefix, CancellationToken ct)
    {
        await base.TransformRequestAsync(context, request, destinationPrefix, ct);
        request.Headers.Host = null;
        foreach (var header in new[] { "X-Pacc-Key", "X-Pacc-Ip", "X-Forwarded-For", "Forwarded", "Cookie" })
            request.Headers.Remove(header);
        request.Headers.Add("X-Pacc-Key", key);
        if (context.Connection.RemoteIpAddress is { } client)
            request.Headers.Add("X-Pacc-Ip", client.ToString());
    }

    public async Task<string[]> Probe(HttpMessageInvoker client, CancellationToken cancellation)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        timeout.CancelAfter(TimeSpan.FromSeconds(4));
        using var request = new HttpRequestMessage(HttpMethod.Get, Address + "health/ready");
        request.Headers.Add("X-Pacc-Key", key);
        try
        {
            using var response = await client.SendAsync(request, timeout.Token);
            if (response.IsSuccessStatusCode)
                return [];
            if (response.StatusCode == System.Net.HttpStatusCode.ServiceUnavailable &&
                await response.Content.ReadFromJsonAsync<Readiness>(timeout.Token) is { Services.Length: > 0 } result)
                return result.Services;
        }
        catch (Exception error) when (error is HttpRequestException or OperationCanceledException
            or IOException or JsonException or NotSupportedException)
        { }
        return [Name];
    }

    private sealed record Readiness(string[] Services);
}

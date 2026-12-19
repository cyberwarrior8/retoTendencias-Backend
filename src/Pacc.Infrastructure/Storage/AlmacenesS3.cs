using Amazon.S3;
using Pacc.Application;
using Pacc.Application.Documents.Ports;

namespace Pacc.Infrastructure.Storage;

// Solo se resuelven clientes preconfigurados, sin recurrir al cliente por defecto de AWS.
public sealed class AlmacenesS3 : IAlmacenes, IDisposable
{
    private readonly Dictionary<long, AmazonS3Client> clientes = [];
    private readonly string bucket;

    public AlmacenesS3(string? endpoint, bool local, string bucket, IReadOnlyDictionary<long, string> claves)
    {
        this.bucket = bucket;
        if (!Uri.TryCreate(endpoint, UriKind.Absolute, out var url) ||
            !(url.Scheme == "https" || (local && url.IsLoopback && url.Scheme == "http")) ||
            url.UserInfo.Length > 0 || url.Query.Length > 0 || url.Fragment.Length > 0 || string.IsNullOrWhiteSpace(bucket))
            return;

        foreach (var (tenant, clave) in claves)
        {
            if (tenant <= 0 || string.IsNullOrWhiteSpace(clave)) continue;
            clientes.Add(tenant, new AmazonS3Client($"pacc-servicio-{tenant}", clave, new AmazonS3Config
            {
                ServiceURL = url.AbsoluteUri,
                AuthenticationRegion = "us-east-1",
                ForcePathStyle = true,
                MaxErrorRetry = 0,
                Timeout = TimeSpan.FromSeconds(8)
            }));
        }
    }

    public IAlmacenObjetos Obtener(long tenant) => clientes.TryGetValue(tenant, out var cliente)
        ? new AlmacenS3(tenant, cliente, bucket) : throw new FalloOperacion(503, "ALMACEN_NO_DISPONIBLE");

    public void Dispose()
    {
        foreach (var cliente in clientes.Values) cliente.Dispose();
    }
}

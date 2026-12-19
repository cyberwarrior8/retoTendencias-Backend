using Amazon.S3;
using Amazon.S3.Model;
using Pacc.Application.Documents.Ports;
using Pacc.Infrastructure.Storage;

const string bucket = "pacc-expedientes";
static AmazonS3Client Cliente(string usuario, string variable, int puerto = 19000) =>
    new(usuario, Environment.GetEnvironmentVariable(variable), new AmazonS3Config
    {
        ServiceURL = $"http://127.0.0.1:{puerto}",
        AuthenticationRegion = "us-east-1",
        ForcePathStyle = true,
        MaxErrorRetry = 0,
        Timeout = TimeSpan.FromSeconds(5)
    });

static void Exigir(bool ok)
{
    if (!ok)
        throw new Exception("Error de conciliación");
}

using var clienteA = Cliente("pacc-servicio-101", "S3_A");
using var clienteB = Cliente("pacc-servicio-202", "S3_B");
var a = new AlmacenS3(101, clienteA, bucket);
var b = new AlmacenS3(202, clienteB, bucket);
var objeto = new Objeto(101, Guid.NewGuid(), Guid.NewGuid());
var primera = await a.Guardar(objeto, "primera"u8.ToArray(), default);
var segunda = await a.Guardar(objeto, "segunda"u8.ToArray(), default);
Exigir(primera.Version != segunda.Version);
Exigir((await a.Leer(primera, default)).SequenceEqual("primera"u8.ToArray()));
Exigir(await a.Verificar(segunda with { Version = null }, default) == EstadoObjeto.Pendiente);
var ausente = segunda with { Objeto = objeto with { Documento = Guid.NewGuid() } };
Exigir(await a.Verificar(ausente, default) != EstadoObjeto.Disponible);
Exigir(await a.Verificar(segunda with { Sha256 = "incorrecto" }, default) == EstadoObjeto.NoDisponible);
var copia = await b.Guardar(objeto with { TenantId = 202 }, "copia B"u8.ToArray(), default);
Exigir(await b.Verificar(copia, default) == EstadoObjeto.Disponible);
try
{
    await b.Leer(primera, default);
    throw new Exception("El adaptador permitió acceso cruzado");
}
catch (UnauthorizedAccessException) { }
try
{
    using var ajeno = await clienteB.GetObjectAsync(new GetObjectRequest
    {
        BucketName = bucket,
        Key = $"101/{objeto.Expediente:N}/{objeto.Documento:N}",
        VersionId = primera.Version
    });
    throw new Exception("Se permitió leer A con la cuenta de B");
}
catch (AmazonS3Exception e) when (e.StatusCode == System.Net.HttpStatusCode.Forbidden) { }
using var desconectado = Cliente("pacc-servicio-101", "S3_A", 1);
Exigir(await new AlmacenS3(101, desconectado, bucket).Verificar(primera, default) == EstadoObjeto.NoDisponible);
using var interrumpido = new SinLectura();
try
{
    await new AlmacenS3(101, interrumpido, bucket).Guardar(objeto, "tercera"u8.ToArray(), default);
    throw new Exception("Se publicó una carga sin comprobar");
}
catch (ConfirmacionPendiente pendiente)
{
    Exigir(pendiente.Estado == EstadoObjeto.NoDisponible);
    Exigir(!string.IsNullOrEmpty(pendiente.Version.Version) && pendiente.Version.Version != segunda.Version);
    Exigir((await a.Leer(pendiente.Version, default)).SequenceEqual("tercera"u8.ToArray()));
}
Console.WriteLine("Versiones A y B, acceso ajeno 403, pendiente, integridad e indisponibilidad correctos.");

sealed class SinLectura() : AmazonS3Client("pacc-servicio-101", Environment.GetEnvironmentVariable("S3_A"),
    new AmazonS3Config { ServiceURL = "http://127.0.0.1:19000", AuthenticationRegion = "us-east-1", ForcePathStyle = true })
{
    public override Task<GetObjectResponse> GetObjectAsync(GetObjectRequest request, CancellationToken ct) =>
        throw new HttpRequestException("Interrupción simulada después del PUT");
}

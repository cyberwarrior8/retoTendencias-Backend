using System.Security.Cryptography;
using Amazon.Runtime;
using Amazon.S3;
using Amazon.S3.Model;
using Pacc.Application.Documents.Ports;

namespace Pacc.Infrastructure.Storage;

// El cliente se resuelve con la credencial del tenant autorizado, nunca con la de administración.
public sealed class AlmacenS3(long tenant, IAmazonS3 cliente, string bucket) : IAlmacenObjetos
{
    private string Clave(Objeto objeto)
    {
        if (tenant <= 0 || objeto.TenantId != tenant)
            throw new UnauthorizedAccessException();
        if (objeto.Expediente == Guid.Empty || objeto.Documento == Guid.Empty)
            throw new ArgumentException("Identificador vacío");
        return $"{tenant}/{objeto.Expediente:N}/{objeto.Documento:N}";
    }

    public async Task<VersionObjeto> Guardar(Objeto objeto, byte[] contenido, CancellationToken ct)
    {
        var clave = Clave(objeto);
        if (contenido.Length == 0)
            throw new ArgumentException("Documento vacío");
        var hash = Convert.ToHexString(SHA256.HashData(contenido));
        using var stream = new MemoryStream(contenido, writable: false);
        PutObjectResponse resultado;
        try
        {
            resultado = await cliente.PutObjectAsync(new PutObjectRequest
            {
                BucketName = bucket,
                Key = clave,
                InputStream = stream,
                ContentType = "application/octet-stream"
            }, ct);
        }
        catch (Exception ex) when (ex is AmazonServiceException or AmazonClientException or HttpRequestException)
        {
            throw new IOException("No se obtuvo el recibo del almacén", ex);
        }
        var version = new VersionObjeto(objeto, resultado.VersionId, contenido.LongLength, hash);
        EstadoObjeto estado;
        try
        {
            estado = await Verificar(version, ct);
        }
        catch (OperationCanceledException)
        {
            // El PUT ya se confirmó. Conservar su versión incluso si el cliente se desconecta.
            throw new ConfirmacionPendiente(version, EstadoObjeto.Pendiente);
        }
        if (estado != EstadoObjeto.Disponible)
            throw new ConfirmacionPendiente(version, estado);
        return version;
    }

    public async Task<EstadoObjeto> Verificar(VersionObjeto version, CancellationToken ct)
    {
        Clave(version.Objeto);
        if (string.IsNullOrWhiteSpace(version.Version) || version.Version == "null")
            return EstadoObjeto.Pendiente;
        try
        {
            await Leer(version, ct);
            return EstadoObjeto.Disponible;
        }
        catch (ObjetoAusente)
        {
            return EstadoObjeto.Pendiente;
        }
        catch (Exception error) when (!ct.IsCancellationRequested &&
            error is AmazonS3Exception or HttpRequestException or IOException or TaskCanceledException)
        {
            return EstadoObjeto.NoDisponible;
        }
    }

    public async Task<byte[]> Leer(VersionObjeto version, CancellationToken ct)
    {
        try
        {
            return await LeerVersion(version, ct);
        }
        // El bucket y la ruta del servicio también pueden responder 404 sin identificar la versión.
        catch (AmazonS3Exception ex) when (ex.StatusCode == System.Net.HttpStatusCode.NotFound
            && ex.ErrorCode is "NoSuchKey" or "NoSuchVersion")
        {
            throw new ObjetoAusente();
        }
        catch (Exception ex) when (ex is AmazonServiceException or AmazonClientException or HttpRequestException)
        {
            throw new IOException("No se obtuvo la versión del almacén", ex);
        }
    }

    private async Task<byte[]> LeerVersion(VersionObjeto version, CancellationToken ct)
    {
        var clave = Clave(version.Objeto);
        if (string.IsNullOrWhiteSpace(version.Version) || version.Version == "null")
            throw new InvalidOperationException("Falta la versión de almacenamiento");
        using var result = await cliente.GetObjectAsync(new GetObjectRequest
        {
            BucketName = bucket,
            Key = clave,
            VersionId = version.Version
        }, ct);
        if (result.VersionId != version.Version || result.ContentLength != version.Longitud)
            throw new IOException("Metadatos inconsistentes");
        using var buffer = new MemoryStream();
        await result.ResponseStream.CopyToAsync(buffer, ct);
        var bytes = buffer.ToArray();
        if (bytes.LongLength != version.Longitud || Convert.ToHexString(SHA256.HashData(bytes)) != version.Sha256)
            throw new IOException("Contenido inconsistente");
        return bytes;
    }
}

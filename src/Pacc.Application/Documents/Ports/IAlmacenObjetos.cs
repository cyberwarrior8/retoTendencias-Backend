namespace Pacc.Application.Documents.Ports;

public enum EstadoObjeto { Pendiente, Disponible, NoDisponible }
public sealed record Objeto(long TenantId, Guid Expediente, Guid Documento);
public sealed record VersionObjeto(Objeto Objeto, string? Version, long Longitud, string Sha256);
public sealed class ConfirmacionPendiente(VersionObjeto version, EstadoObjeto estado)
    : IOException("Versión pendiente de conciliación")
{
    public VersionObjeto Version { get; } = version;
    public EstadoObjeto Estado { get; } = estado;
}

public sealed class ObjetoAusente() : IOException("Versión no encontrada");

public interface IAlmacenObjetos
{
    Task<VersionObjeto> Guardar(Objeto objeto, byte[] contenido, CancellationToken ct);
    Task<EstadoObjeto> Verificar(VersionObjeto version, CancellationToken ct);
    Task<byte[]> Leer(VersionObjeto version, CancellationToken ct);
}

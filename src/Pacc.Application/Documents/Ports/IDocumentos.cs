using Pacc.Application.Documents.Contracts;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Documents.Ports;

// Los identificadores del almacén no forman parte de las respuestas HTTP.
public sealed record Registro(long Id, Documento Datos, VersionObjeto Objeto);

public interface IDocumentos
{
    Task Abrir(SesionAutorizada actor, long expediente, Guid documento, RegistrarCarga carga, CancellationToken ct);
    Task Avanzar(SesionAutorizada actor, long expediente, Guid operacion, string paso, string? almacen, CancellationToken ct);
    Task ExigirLectura(SesionAutorizada actor, long expediente, CancellationToken ct);
    Task<Registro> Carga(SesionAutorizada actor, long expediente, Guid operacion, bool escritura, CancellationToken ct);
    Task<Registro> Version(SesionAutorizada actor, long expediente, Guid documento, long version, CancellationToken ct);
    Task<Registro[]> Historial(SesionAutorizada actor, long expediente, long? antesDe, int limite, CancellationToken ct);
}

public interface IAlmacenes
{
    IAlmacenObjetos Obtener(long tenant);
}

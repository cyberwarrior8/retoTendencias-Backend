using Pacc.Application.Reporting.Contracts;

namespace Pacc.Application.Reporting.Ports;

public sealed record ArchivoReporte(byte[] Contenido, string Medio, string Nombre);

public interface IArchivoReporte
{
    ArchivoReporte Crear(ReporteCompras datos, string formato, string? versionPlantilla, CancellationToken ct);
}

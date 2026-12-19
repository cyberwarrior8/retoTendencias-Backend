using Pacc.Application.Identity.Contracts;
using Pacc.Application.Reporting.Ports;

namespace Pacc.Application.Reporting.Queries;

public sealed class ExportarCompras(ConsultarCompras compras, IArchivoReporte archivos)
{
    public async Task<ArchivoReporte> DescargarAsync(SesionAutorizada sesion, long periodoId, long? departamentoId,
        int? trimestre, string? moneda, string? corte, long? proyectoId, string? proveedor, long? partidaId,
        string? formato, string? versionPlantilla, CancellationToken ct)
    {
        var filtro = ConsultarPanel.Filtro(sesion, periodoId, departamentoId, trimestre, moneda, corte);
        if (filtro.Corte is null)
            throw new FalloOperacion(422, "CORTE_REQUERIDO", "corte", "Use el corte de la consulta que desea descargar.");
        if (formato is not ("csv" or "xlsx" or "pdf" or "digecog"))
            throw new FalloOperacion(422, "FORMATO_INVALIDO", "formato", "Seleccione un formato de reporte.");
        if (versionPlantilla is not null && formato != "digecog")
            throw new FalloOperacion(422, "PLANTILLA_INVALIDA", "versionPlantilla", "Solo se admite para la muestra DIGECOG.");
        var datos = await compras.ConsultarAsync(sesion, filtro, proyectoId, proveedor, partidaId, 1, int.MaxValue, ct);
        ct.ThrowIfCancellationRequested();
        return archivos.Crear(datos, formato, versionPlantilla, ct);
    }
}

using System.Globalization;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Reporting.Contracts;
using Pacc.Application.Reporting.Ports;

namespace Pacc.Application.Reporting.Queries;

public sealed class ConsultarCompras(IReportes reportes)
{
    public async Task<ReporteCompras> EjecutarAsync(SesionAutorizada sesion, long periodoId, long? departamentoId,
        int? trimestre, string? moneda, string? corte, long? proyectoId, string? proveedor, long? partidaId,
        int? pagina, int? limite, CancellationToken ct)
    {
        var filtro = ConsultarPanel.Filtro(sesion, periodoId, departamentoId, trimestre, moneda, corte);
        if (pagina < 1 || limite is < 1 or > 100 || pagina > 1 && filtro.Corte is null)
            throw new FalloOperacion(422, "PAGINACION_INVALIDA", "pagina", "Use una página desde 1, límite de 1 a 100 y el corte inicial.");
        return await ConsultarAsync(sesion, filtro, proyectoId, proveedor, partidaId, pagina ?? 1, limite ?? 25, ct);
    }

    internal async Task<ReporteCompras> ConsultarAsync(SesionAutorizada sesion, FiltroPanel filtro, long? proyectoId,
        string? proveedor, long? partidaId, int pagina, int limite, CancellationToken ct)
    {
        if (proveedor is not null && (string.IsNullOrWhiteSpace(proveedor) || proveedor.Length > 120 ||
            proveedor != proveedor.Trim() || proveedor.Any(char.IsControl)))
            throw new FalloOperacion(422, "FILTRO_INVALIDO", "proveedor", "Use el proveedor exacto de la orden.");
        // Las opciones corresponden al alcance autorizado antes de combinar los filtros.
        var fuente = await reportes.OperacionalAsync(sesion, filtro with { DepartamentoId = sesion.DepartamentoId }, ct);
        var basePanel = fuente.Panel;
        var deptos = basePanel.Departamentos.ToDictionary(d => d.DepartamentoId, d => d.Nombre);
        var dimensiones = fuente.Detalles.Values;
        var opciones = new DimensionesCompra(
            dimensiones.SelectMany(d => d.Proyectos).DistinctBy(p => p.ProyectoId).OrderBy(p => p.ProyectoId).ToArray(),
            dimensiones.Select(d => d.Proveedor).OfType<string>().Distinct().Order(StringComparer.Ordinal).ToArray(),
            dimensiones.Select(d => d.Partida).OfType<PartidaReporte>().DistinctBy(p => p.PartidaId).OrderBy(p => p.PartidaId).ToArray());
        if (filtro.DepartamentoId.HasValue && !deptos.ContainsKey(filtro.DepartamentoId.Value) ||
            proyectoId.HasValue && !opciones.Proyectos.Any(p => p.ProyectoId == proyectoId) ||
            partidaId.HasValue && !opciones.Partidas.Any(p => p.PartidaId == partidaId))
            throw new FalloOperacion(404);

        var documentos = basePanel.Hechos.Where(h => h.RegistroId.HasValue).ToDictionary(h => h.RegistroId!.Value);
        var totales = new Dictionary<string, decimal>();
        List<FilaCompra> filas = [];
        var contador = 0;
        var inicio = (long)(pagina - 1) * limite;
        foreach (var hecho in documentos.Values.OrderBy(h => h.Fecha).ThenBy(h => h.RegistroId))
        {
            if (filtro.DepartamentoId.HasValue && filtro.DepartamentoId != hecho.DepartamentoId ||
                filtro.Trimestre.HasValue && filtro.Trimestre != hecho.Trimestre)
                continue;
            var id = hecho.RegistroId!.Value;
            var datos = fuente.Detalles[id];
            var origen = hecho;
            while (origen.OrigenId is long padre)
                origen = documentos[padre];
            var orden = fuente.Detalles[origen.RegistroId!.Value];
            if (proveedor is not null && proveedor != orden.Proveedor ||
                partidaId.HasValue && partidaId != orden.Partida?.PartidaId ||
                proyectoId.HasValue && !datos.Proyectos.Any(p => p.ProyectoId == proyectoId))
                continue;
            totales[hecho.Tipo] = totales.GetValueOrDefault(hecho.Tipo) + hecho.Importe;
            if (contador++ < inicio || filas.Count == limite)
                continue;
            filas.Add(new(id, datos.SolicitudId, datos.ExpedienteId, hecho.VersionId, hecho.GrupoId,
                hecho.DepartamentoId, deptos[hecho.DepartamentoId], hecho.Trimestre, hecho.Fecha!.Value, hecho.Tipo,
                datos.Numero, hecho.OrigenId, orden.Proveedor, orden.Partida?.PartidaId, orden.Partida?.Codigo,
                datos.CodigoAuxiliar, datos.Rubro, datos.Proyectos, Texto(hecho.Importe)));
        }
        string Total(string tipo) => Texto(totales.GetValueOrDefault(tipo));
        return new(basePanel.Periodo, basePanel.VersionId, basePanel.Corte, filtro.DepartamentoId,
            filtro.Trimestre, proyectoId, proveedor, partidaId, pagina, limite, contador,
            new(Total("orden"), Total("contrato"), Total("recepcion"), Total("factura"), Total("pago")),
            filas.ToArray(), opciones);
    }

    private static string Texto(decimal valor) => valor.ToString("F2", CultureInfo.InvariantCulture);
}

using System.Globalization;
using System.Text.RegularExpressions;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Reporting.Contracts;
using Pacc.Application.Reporting.Ports;

namespace Pacc.Application.Reporting.Queries;

public sealed class ConsultarPanel(IReportes reportes)
{
    internal static void Autorizar(SesionAutorizada sesion)
    {
        if (sesion.Rol is not ("consultor" or "autoridad" or "auditor") ||
            (sesion.Rol == "consultor") != sesion.DepartamentoId.HasValue)
            throw new FalloOperacion(403);
        sesion.Exigir("reportes.consultar", sesion.TenantId, sesion.DepartamentoId);
    }

    public Task<OpcionesReporte> OpcionesAsync(SesionAutorizada sesion, CancellationToken ct)
    {
        Autorizar(sesion);
        return reportes.OpcionesAsync(sesion, ct);
    }

    internal static FiltroPanel Filtro(SesionAutorizada sesion, long periodoId, long? departamentoId, int? trimestre,
        string? moneda, string? corte)
    {
        Autorizar(sesion);
        if (sesion.DepartamentoId is not null && departamentoId is not null && departamentoId != sesion.DepartamentoId)
            throw new FalloOperacion(404);
        if (periodoId <= 0 || departamentoId is <= 0)
            throw new FalloOperacion(404);
        if (trimestre is < 1 or > 4)
            throw new FalloOperacion(422, "FILTRO_INVALIDO", "trimestre", "Indique un trimestre de 1 a 4.");
        DateTimeOffset? instante = null;
        if (corte is not null)
        {
            if (corte.Length > 32 ||
                !Regex.IsMatch(corte, @"\A[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})\z") ||
                !DateTimeOffset.TryParse(corte, CultureInfo.InvariantCulture, DateTimeStyles.AdjustToUniversal, out var fecha) ||
                fecha == DateTimeOffset.MinValue)
                throw new FalloOperacion(422, "FILTRO_INVALIDO", "corte", "Indique un instante ISO 8601 con zona.");
            instante = fecha;
        }
        return new(periodoId, sesion.DepartamentoId ?? departamentoId, trimestre, moneda, instante);
    }

    public async Task<PanelEjecucion> EjecutarAsync(SesionAutorizada sesion, long periodoId, long? departamentoId,
        int? trimestre, string? moneda, string? corte, CancellationToken ct)
    {
        var filtro = Filtro(sesion, periodoId, departamentoId, trimestre, moneda, corte);
        var fuente = await reportes.ConsultarAsync(sesion, filtro, ct);
        return Resumir(fuente, filtro);
    }

    // Primero resolver la cadena completa. Un pago posterior reduce el saldo de su
    // factura, aunque pertenezca a otro trimestre. La recepción se atribuye a la orden.
    internal static PanelEjecucion Resumir(FuentePanel fuente, FiltroPanel filtro)
    {
        var hechos = fuente.Hechos;
        var contratos = hechos.Where(h => h.Tipo == "contrato")
            .ToDictionary(h => h.RegistroId!.Value, h => h.OrigenId!.Value);
        var recepciones = hechos.Where(h => h.Tipo == "recepcion").ToLookup(h =>
            contratos.GetValueOrDefault(h.OrigenId!.Value, h.OrigenId.Value));
        var pagos = hechos.Where(h => h.Tipo == "pago").ToLookup(h => h.OrigenId!.Value);
        var general = new Acumulado();
        var trimestres = Enumerable.Range(1, 4).Where(t => filtro.Trimestre is null || t == filtro.Trimestre)
            .ToDictionary(t => t, _ => new Acumulado());
        var departamentos = fuente.Departamentos.ToDictionary(d => d.DepartamentoId, _ => new Acumulado());
        foreach (var h in hechos)
        {
            if (!trimestres.TryGetValue(h.Trimestre, out var periodo))
                continue;
            foreach (var grupo in new[] { general, periodo, departamentos[h.DepartamentoId] })
                grupo.Sumar(h, recepciones, pagos);
        }
        return new(fuente.Periodo, fuente.VersionId, fuente.Corte, filtro.DepartamentoId, filtro.Trimestre,
            general.Resultado(), trimestres.Select(t => new TrimestrePanel(t.Key, t.Value.Resultado())).ToArray(),
            fuente.Departamentos.Select(d => new DepartamentoPanel(d.DepartamentoId, d.Nombre,
                departamentos[d.DepartamentoId].Resultado())).ToArray());
    }

    private sealed class Acumulado
    {
        private bool hayDatos;
        private int pendientesInicio;
        private decimal plan, ejecutado, pendiente, importePendienteInicio;
        private long ordenes, cumplidas, recibidas, dias;

        public void Sumar(HechoReporte hecho, ILookup<long, HechoReporte> recepciones, ILookup<long, HechoReporte> pagos)
        {
            hayDatos = true;
            switch (hecho.Tipo)
            {
                case "plan":
                    plan += hecho.Importe;
                    if (hecho.PendienteInicio)
                    {
                        pendientesInicio++;
                        importePendienteInicio += hecho.Importe;
                    }
                    break;
                case "pago":
                    ejecutado += hecho.Importe;
                    break;
                case "factura":
                    pendiente += hecho.Importe - pagos[hecho.RegistroId!.Value].Sum(p => p.Importe);
                    break;
                case "orden":
                    ordenes++;
                    var entregas = recepciones[hecho.RegistroId!.Value];
                    if (!entregas.Any())
                        break;
                    recibidas++;
                    dias += entregas.Min(r => r.Fecha!.Value.DayNumber) - hecho.Fecha!.Value.DayNumber;
                    if (entregas.Sum(r => r.Importe) == hecho.Importe && entregas.Sum(r => r.Cantidad) == hecho.Cantidad)
                        cumplidas++;
                    break;
            }
        }

        public Indicadores Resultado() => !hayDatos
            ? new("sin_datos", null, null, null, null, null, null, null, null, null, null)
            : new("con_datos", Texto(plan), Texto(ejecutado), Texto(ejecutado - plan),
                Cociente(ejecutado * 100, plan), Cociente((ejecutado - plan) * 100, plan),
                Texto(pendiente), Cociente(cumplidas * 100m, ordenes), Cociente(dias, recibidas), pendientesInicio,
                Texto(importePendienteInicio));

        private static string? Cociente(decimal suma, decimal baseCalculo) => baseCalculo == 0 ? null : Texto(suma / baseCalculo);
        private static string Texto(decimal valor) =>
            Math.Round(valor, 2, MidpointRounding.AwayFromZero).ToString("F2", CultureInfo.InvariantCulture);
    }
}

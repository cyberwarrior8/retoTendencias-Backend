using System.Globalization;
using System.Text.RegularExpressions;
using Pacc.Application.Audit.Contracts;
using Pacc.Application.Audit.Ports;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Audit.Queries;

public sealed class ConsultarAuditoria(IBitacora repo)
{
    public async Task<PaginaAuditoria> EjecutarAsync(SesionAutorizada sesion, string? actor, string? accion,
        string? desde, string? hasta, string? cursor, int? limite, CancellationToken ct)
    {
        if (sesion.Rol != "auditor" || sesion.DepartamentoId is not null)
            throw new FalloOperacion(403);
        sesion.Exigir("auditoria.consultar", sesion.TenantId, null);
        var inicio = Instante(desde, "desde");
        var fin = Instante(hasta, "hasta");
        if (inicio >= fin)
            throw Invalido("hasta");
        var cantidad = limite ?? 25;
        if (cantidad is < 1 or > 100)
            throw Invalido("limite");
        DateTimeOffset? corte = null;
        long? ultimo = null;
        if (cursor is not null)
        {
            if (cursor.Length > 40 || cursor.Split('.') is not [var fecha, var clave] ||
                !long.TryParse(fecha, NumberStyles.None, CultureInfo.InvariantCulture, out var ticks) ||
                ticks <= 0 || ticks >= DateTime.MaxValue.Ticks || ticks % 10 != 0 ||
                !long.TryParse(clave, NumberStyles.None, CultureInfo.InvariantCulture, out var id) || id <= 0)
                throw Invalido("cursor");
            corte = new DateTimeOffset(ticks, TimeSpan.Zero);
            ultimo = id;
        }
        var filtro = new FiltroAuditoria(Texto(actor, "actor"), Texto(accion, "accion"),
            inicio, fin, corte, ultimo, cantidad + 1);
        var resultados = await repo.ConsultarAsync(sesion, filtro, ct);
        if (resultados.Length <= cantidad)
            return new(resultados, null);
        var fila = resultados[cantidad - 1];
        return new(resultados[..cantidad], FormattableString.Invariant($"{fila.Instante.UtcTicks}.{fila.EventoId}"));
    }

    private static string? Texto(string? valor, string campo)
    {
        if (valor is null)
            return null;
        if (string.IsNullOrWhiteSpace(valor) || valor.Length > 255 || valor.Any(char.IsControl))
            throw Invalido(campo);
        return valor.Trim();
    }

    private static DateTimeOffset? Instante(string? valor, string campo)
    {
        if (valor is null)
            return null;
        if (valor.Length > 32 ||
            !Regex.IsMatch(valor, @"\A[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})\z") ||
            !DateTimeOffset.TryParse(valor, CultureInfo.InvariantCulture, DateTimeStyles.AdjustToUniversal, out var instante) ||
            instante == DateTimeOffset.MinValue)
            throw Invalido(campo);
        return instante;
    }

    private static FalloOperacion Invalido(string campo) =>
        new(422, "FILTRO_INVALIDO", campo, "Revise el intervalo, el cursor o el filtro indicado.");
}

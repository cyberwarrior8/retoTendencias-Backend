using System.Text.Json;
using Npgsql;
using NpgsqlTypes;
using Pacc.Application.Audit.Contracts;
using Pacc.Application.Audit.Ports;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class Bitacora(BaseInstitucional db) : IBitacora
{
    public Task<EventoAuditoria[]> ConsultarAsync(SesionAutorizada actor, FiltroAuditoria filtro, CancellationToken ct) =>
        db.EjecutarAsync(actor.TenantId, async (cn, tx, token) =>
        {
            await using var cmd = new NpgsqlCommand(
                "SELECT * FROM pacc.consultar_auditoria($1,$2,$3,$4,$5,$6,$7,$8,$9)", cn, tx);
            cmd.Parameters.AddWithValue(actor.TenantId);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)filtro.Actor ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Text, (object?)filtro.Accion ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.TimestampTz, (object?)filtro.Desde ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.TimestampTz, (object?)filtro.Hasta ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.TimestampTz, (object?)filtro.Corte ?? DBNull.Value);
            cmd.Parameters.AddWithValue(NpgsqlDbType.Bigint, (object?)filtro.Ultimo ?? DBNull.Value);
            cmd.Parameters.AddWithValue(filtro.Limite);
            var eventos = new List<EventoAuditoria>();
            await using var fila = await cmd.ExecuteReaderAsync(token);
            while (await fila.ReadAsync(token))
                eventos.Add(new(fila.GetInt64(0), fila.GetString(1), fila.GetFieldValue<DateTimeOffset>(2),
                    fila.GetString(3), fila.GetString(4), fila.GetString(5), fila.GetInt64(6), fila.GetString(7),
                    Leer(fila, 8, 10), Leer(fila, 9, 11)));
            return eventos.ToArray();
        }, ct);

    private static Instantanea? Leer(NpgsqlDataReader fila, int columna, int restringido)
    {
        if (fila.IsDBNull(columna))
            return null;
        using var doc = JsonDocument.Parse(fila.GetString(columna));
        var valores = new Dictionary<string, string?>();
        foreach (var campo in doc.RootElement.EnumerateObject())
        {
            valores.Add(campo.Name, campo.Value.ValueKind switch
            {
                JsonValueKind.Null => null,
                JsonValueKind.String => campo.Value.GetString(),
                _ => campo.Value.GetRawText()
            });
        }
        return new(valores, fila.GetBoolean(restringido));
    }
}

using Npgsql;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;
using Pacc.Infrastructure.Identity;

namespace Pacc.Infrastructure.Persistence.Repositories;

public sealed class AltaAdministrador(BaseInstitucional db, MembresiasJson directorio, string emisor,
    IProveedorIdentidad proveedor) : IAltaAdministrador
{
    private sealed record Registro(string? Cuenta, string? Nombre, string? Correo, string? Emisor, string? Sujeto);

    public Task ValidarAsync(SesionAutorizada actor, long id, long revision, CancellationToken ct) =>
        db.RegistroAsync(actor, (c, tx, token) => Iniciar(c, tx, id, revision, false, token), ct);

    public async Task<AdministradorInstitucional> ConfirmarAsync(SesionAutorizada actor, long id,
        SolicitudAdministrador solicitud, Func<CuentaTemporal, CancellationToken, Task<ResultadoProveedor>> enviar,
        CancellationToken ct)
    {
        var revision = solicitud.RevisionEsperada;
        // Solo el identificador interno sobrevive si se pierde la respuesta del proveedor.
        if (revision == 0)
            await db.RegistroAsync(actor, (c, tx, token) => Iniciar(c, tx, id, 0, true, token), ct);
        var estado = await db.RegistroAsync(actor, async (c, tx, token) =>
        {
            var previo = await Iniciar(c, tx, id, revision, false, token);
            if (previo.Cuenta is null || previo.Emisor is not null && previo.Emisor != emisor)
                throw new FalloOperacion(409, "ADMINISTRADOR_EXISTENTE");
            var nombre = previo.Nombre ?? solicitud.Nombre!;
            var correo = previo.Correo ?? solicitud.Correo!;
            var cuenta = new CuentaTemporal(emisor, previo.Cuenta, correo, previo.Sujeto);
            var sujeto = previo.Sujeto;
            if (revision == 0)
            {
                var reserva = await proveedor.ReservarAsync(cuenta, token);
                if (!reserva.Confirmado || reserva.Sujeto is null)
                    throw new FalloOperacion(reserva.Codigo == "IDP_CUENTA_INCOMPATIBLE" ? 409 : 503, reserva.Codigo);
                sujeto = reserva.Sujeto;
            }
            else
            {
                var actual = await proveedor.ComprobarCambioAsync(emisor, sujeto!, token);
                if (actual.Codigo != "CAMBIO_REQUERIDO")
                    throw new FalloOperacion(actual.Confirmado ? 409 : 503, "REVISAR_ACTIVACION");
            }
            await using var cmd = new NpgsqlCommand("SELECT pacc.confirmar_administrador($1,$2,$3,$4,$5,$6,$7)", c, tx);
            cmd.Parameters.AddWithValue(id);
            cmd.Parameters.AddWithValue(revision);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            cmd.Parameters.AddWithValue(nombre);
            cmd.Parameters.AddWithValue(correo);
            cmd.Parameters.AddWithValue(emisor);
            cmd.Parameters.AddWithValue(sujeto!);
            try
            {
                await cmd.ExecuteNonQueryAsync(token);
                return new AdministradorInstitucional("pendiente", revision + 1);
            }
            catch (PostgresException e) when (e.SqlState == "PI001")
            {
                throw new FalloOperacion(409, "ADMINISTRADOR_EXISTENTE");
            }
        }, ct);
        // Tanto el alta como el restablecimiento requieren una autorización ya
        // auditada. Solo la revisión vigente puede pedir una clave al proveedor.
        return await db.RegistroAsync(actor, async (c, tx, token) =>
        {
            var registro = await Iniciar(c, tx, id, estado.Revision, false, token);
            var respuesta = await enviar(new(emisor, registro.Cuenta!, registro.Correo!, registro.Sujeto), token);
            if (!respuesta.Confirmado)
                throw new FalloOperacion(respuesta.Codigo == "IDP_CUENTA_INCOMPATIBLE" ? 409 : 503, respuesta.Codigo);
            await using var cmd = new NpgsqlCommand("SELECT pacc.registrar_emision_administrador($1,$2,$3)", c, tx);
            cmd.Parameters.AddWithValue(id);
            cmd.Parameters.AddWithValue(estado.Revision);
            cmd.Parameters.AddWithValue(actor.Sujeto);
            await cmd.ExecuteNonQueryAsync(token);
            return estado;
        }, ct);
    }

    private async Task<Registro> Iniciar(NpgsqlConnection c, NpgsqlTransaction tx, long id, long revision, bool reservar,
        CancellationToken ct)
    {
        await using var cmd = new NpgsqlCommand("SELECT * FROM pacc.iniciar_administrador($1,$2,$3)", c, tx);
        cmd.Parameters.AddWithValue(id);
        cmd.Parameters.AddWithValue(revision);
        cmd.Parameters.AddWithValue(reservar);
        try
        {
            await using var row = await cmd.ExecuteReaderAsync(ct);
            if (!await row.ReadAsync(ct) || (await directorio.AdministradoresAsync(ct)).Contains(id))
                throw new FalloOperacion(409, "ADMINISTRADOR_EXISTENTE");
            string? Valor(int indice) => row.IsDBNull(indice) ? null : row.GetString(indice);
            return new(Valor(0), Valor(1), Valor(2), Valor(3), Valor(4));
        }
        catch (PostgresException e) when (e.SqlState is "PI001" or "P0002")
        {
            throw e.SqlState == "P0002" ? new FalloOperacion(404) : new FalloOperacion(409, "ADMINISTRADOR_EXISTENTE");
        }
    }
}

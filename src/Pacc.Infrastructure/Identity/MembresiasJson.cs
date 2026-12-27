using System.Text.Json;
using Pacc.Application;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Infrastructure.Identity;

// Adaptador local. El archivo autorizado se vuelve a leer en cada solicitud para aplicar revocaciones.
public sealed class MembresiasJson(string? ruta, string? emisorConfigurado)
{
    private sealed record Directorio(string Emisor, SesionAutorizada[] Miembros, string[]? CuentasDeArranque);

    internal async Task<HashSet<long>> AdministradoresAsync(CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(ruta))
            return [];
        try
        {
            await using var archivo = File.OpenRead(ruta);
            var directorio = await JsonSerializer.DeserializeAsync<Directorio>(archivo, JsonSerializerOptions.Web, ct);
            if (directorio?.Miembros is null || directorio.Emisor != emisorConfigurado)
                throw new FalloOperacion(503);
            return directorio.Miembros.Where(m => m is { TenantId: > 0, Rol: "administrador", DepartamentoId: null }
                && directorio.CuentasDeArranque?.Contains(m.Sujeto, StringComparer.Ordinal) == true
                && m.Permisos?.Contains("sesion.consultar") == true).Select(m => m.TenantId).ToHashSet();
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        {
            throw new FalloOperacion(503);
        }
    }

    internal async Task<(SesionAutorizada Sesion, bool Arranque)?> ConsultarAsync(
        string emisor, string sujeto, CancellationToken cancellation)
    {
        if (string.IsNullOrWhiteSpace(ruta))
            return null;
        try
        {
            await using var file = File.OpenRead(ruta);
            var directory = await JsonSerializer.DeserializeAsync<Directorio>(file, JsonSerializerOptions.Web, cancellation);
            if (directory?.Emisor != emisor || directory.Miembros is null)
                return null;

            // Una cuenta tiene como máximo una institución activa en el ensayo.
            var members = directory.Miembros.Where(m => m?.Sujeto == sujeto).Take(2).ToArray();
            if (members is not [var member] || member.DepartamentoId is <= 0 ||
                string.IsNullOrWhiteSpace(member.Institucion) || string.IsNullOrWhiteSpace(member.Rol) ||
                member.Permisos is null || member.Permisos.Any(string.IsNullOrWhiteSpace) ||
                member.TenantId <= 0 && !member.EsPlataforma())
                return null;
            return (member, directory.CuentasDeArranque?.Contains(sujeto, StringComparer.Ordinal) == true);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException)
        {
            return null;
        }
    }
}

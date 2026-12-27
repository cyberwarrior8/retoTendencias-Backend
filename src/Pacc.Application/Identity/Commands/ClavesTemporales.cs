using System.Net.Mail;
using System.Security.Cryptography;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Identity.Commands;

// Una instancia por servicio de identidad. Reiniciar el servicio exige otra vista previa.
public sealed class ClavesTemporales : IDisposable
{
    private const int Segundos = 300;
    private const string Alfabeto = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!_+-";
    private readonly Dictionary<Guid, Entrada> pendientes = [];
    private readonly Timer limpieza;

    private sealed class Entrada(string operador, long origen, long destino, object datos, string clave)
    {
        internal readonly string Operador = operador;
        internal readonly long Origen = origen;
        internal readonly long Destino = destino;
        internal readonly object Datos = datos;
        internal readonly string Clave = clave;
        internal readonly long Vence = Environment.TickCount64 + Segundos * 1000;
    }

    public ClavesTemporales()
    {
        limpieza = new Timer(_ => Limpiar(), null, TimeSpan.FromSeconds(30), TimeSpan.FromSeconds(30));
    }

    internal VistaClave Preparar<T>(SesionAutorizada actor, long id, T datos) where T : class
    {
        var referencia = Guid.NewGuid();
        string clave;
        do
        {
            clave = RandomNumberGenerator.GetString(Alfabeto, 24);
        } while (!clave.Any(char.IsAsciiDigit) || !clave.Any(char.IsAsciiLetterUpper)
            || !clave.Any(char.IsAsciiLetterLower) || clave.All(char.IsAsciiLetterOrDigit));
        lock (pendientes)
        {
            if (pendientes.Count >= 2048)
                throw new FalloOperacion(503);
            pendientes.Add(referencia, new(actor.Sujeto, actor.TenantId, id, datos, clave));
        }
        return new(referencia, clave, Segundos);
    }

    internal (T Datos, string Clave) Consumir<T>(SesionAutorizada actor, long id, ConfirmacionClave confirmacion)
        where T : class
    {
        if (!confirmacion.Guardada)
            throw new FalloOperacion(422, "CONFIRME_GUARDADO", "guardada", "Confirme que guardó la contraseña.");
        lock (pendientes)
        {
            if (!pendientes.TryGetValue(confirmacion.Referencia, out var entrada) || entrada.Datos is not T datos ||
                entrada.Vence <= Environment.TickCount64 || entrada.Operador != actor.Sujeto ||
                entrada.Origen != actor.TenantId || entrada.Destino != id)
                throw new FalloOperacion(409, "VISTA_CADUCADA", "referencia", "Genere otra contraseña temporal.");
            pendientes.Remove(confirmacion.Referencia);
            return (datos, entrada.Clave);
        }
    }

    private void Limpiar()
    {
        lock (pendientes)
        {
            foreach (var (referencia, entrada) in pendientes)
                if (entrada.Vence <= Environment.TickCount64)
                    pendientes.Remove(referencia);
        }
    }

    public void Dispose() => limpieza.Dispose();

    internal static string Nombre(string? nombre) =>
        nombre?.Trim() is { Length: > 0 and <= 150 } value && !value.Any(char.IsControl)
            ? value : throw new FalloOperacion(422, campo: "nombre", detalle: "Use un nombre de 1 a 150 caracteres.");

    internal static string Correo(string? valor)
    {
        var correo = valor?.Trim().ToLowerInvariant();
        if (correo is not { Length: > 0 and <= 254 } || !MailAddress.TryCreate(correo, out var mail)
            || mail.Address != correo || !mail.Host.Contains('.') || correo.Any(c => c > 127 || char.IsControl(c)))
            throw new FalloOperacion(422, campo: "correo", detalle: "Indique un correo válido.");
        return correo;
    }
}

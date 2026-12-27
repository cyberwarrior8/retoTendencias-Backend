using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;

namespace Pacc.Infrastructure.Identity;

public sealed class KeycloakUsuarios(HttpClient http, string emisor, string? secreto, bool desarrollo)
    : IProveedorIdentidad
{
    private sealed record Cuenta(string Id, string Username, string? Email, string[]? RequiredActions);
    private sealed record Destino(string Emisor, string Cuenta, string Correo, string? Sujeto, string? Pendiente);

    public Task<ResultadoProveedor> TemporalAsync(CuentaTemporal cuenta, string clave, CancellationToken ct) =>
        EjecutarAsync(new(cuenta.Emisor, cuenta.Cuenta, cuenta.Correo, cuenta.Sujeto, "temporal"), clave, ct);

    public Task<ResultadoProveedor> EjecutarAsync(Usuario usuario, CancellationToken ct) =>
        EjecutarAsync(new(usuario.Emisor, usuario.Cuenta, usuario.Correo, usuario.Sujeto, usuario.Pendiente), null, ct);

    private async Task<ResultadoProveedor> EjecutarAsync(Destino usuario, string? clave, CancellationToken ct)
    {
        string? sujeto = usuario.Sujeto;
        int realm = emisor.LastIndexOf("/realms/", StringComparison.Ordinal);
        if (realm < 0 || string.IsNullOrWhiteSpace(secreto)
            || usuario.Emisor != emisor && !(desarrollo && usuario.Emisor == "demo"))
            return new(false, sujeto, "IDP_NO_CONFIGURADO");
        string usuarios = emisor.Insert(realm, "/admin") + "/users";
        using var limite = CancellationTokenSource.CreateLinkedTokenSource(ct);
        limite.CancelAfter(TimeSpan.FromSeconds(12));
        var token = limite.Token;
        try
        {
            using var credenciales = new FormUrlEncodedContent(new Dictionary<string, string>
            {
                ["client_id"] = "pacc-usuarios",
                ["client_secret"] = secreto,
                ["grant_type"] = "client_credentials"
            });
            using var respuesta = await http.PostAsync(emisor + "/protocol/openid-connect/token", credenciales, token);
            respuesta.EnsureSuccessStatusCode();
            var contenido = await respuesta.Content.ReadFromJsonAsync<JsonElement>(token);
            string? acceso = contenido.GetProperty("access_token").GetString();
            if (string.IsNullOrEmpty(acceso))
                return new(false, sujeto, "IDP_NO_DISPONIBLE");

            async Task<HttpResponseMessage> Enviar(HttpMethod metodo, string url, object? datos = null)
            {
                using var peticion = new HttpRequestMessage(metodo, url);
                peticion.Headers.Authorization = new AuthenticationHeaderValue("Bearer", acceso);
                if (datos is not null)
                    peticion.Content = JsonContent.Create(datos);
                return await http.SendAsync(peticion, token);
            }

            // Solo asociar el identificador interno aleatorio de esta alta. Nunca buscar por correo.
            if (sujeto is null)
            {
                using var consulta = await Enviar(HttpMethod.Get, usuarios + "?exact=true&username=" + Uri.EscapeDataString(usuario.Cuenta));
                consulta.EnsureSuccessStatusCode();
                var cuentas = await consulta.Content.ReadFromJsonAsync<Cuenta[]>(token);
                if (cuentas is [var existente] && existente.Username == usuario.Cuenta && existente.Email == usuario.Correo)
                    sujeto = existente.Id;
                else if (cuentas is not [])
                    return new(false, null, "IDP_CUENTA_INCOMPATIBLE");
                else if (usuario.Pendiente == "desactivar")
                    return new(true, null, "CUENTA_DESACTIVADA");
                else
                {
                    object perfil = clave is null ? new
                    {
                        username = usuario.Cuenta,
                        email = usuario.Correo,
                        enabled = true,
                        emailVerified = false,
                        firstName = "Usuario",
                        lastName = "PACC",
                        requiredActions = new[] { "VERIFY_EMAIL", "UPDATE_PASSWORD" }
                    } : new
                    {
                        username = usuario.Cuenta,
                        email = usuario.Correo,
                        enabled = true,
                        emailVerified = false,
                        firstName = "Usuario",
                        lastName = "PACC",
                        requiredActions = new[] { "UPDATE_PASSWORD" },
                        credentials = new[] { new { type = "password", temporary = true, value = clave } }
                    };
                    using var alta = await Enviar(HttpMethod.Post, usuarios, perfil);
                    if (alta.StatusCode == HttpStatusCode.Conflict)
                        return new(false, null, "IDP_CUENTA_INCOMPATIBLE");
                    alta.EnsureSuccessStatusCode();
                    sujeto = alta.Headers.Location?.Segments.LastOrDefault();
                    if (clave is not null && Guid.TryParse(sujeto, out _))
                        return new(true, sujeto, "CAMBIO_REQUERIDO");
                }
            }
            if (!Guid.TryParse(sujeto, out _))
                return new(false, usuario.Sujeto, "IDP_CUENTA_INCOMPATIBLE");

            var ruta = usuarios + "/" + Uri.EscapeDataString(sujeto);
            if (clave is not null)
            {
                // Si ya cambió la contraseña no se permite restablecerla desde el alta,
                // aunque la aplicación todavía no haya recibido el primer acceso.
                using var consulta = await Enviar(HttpMethod.Get, ruta);
                consulta.EnsureSuccessStatusCode();
                var actual = await consulta.Content.ReadFromJsonAsync<Cuenta>(token);
                if (actual?.Id != sujeto || actual.Username != usuario.Cuenta || actual.Email != usuario.Correo ||
                    actual.RequiredActions?.Contains("UPDATE_PASSWORD") != true)
                    return new(false, sujeto, "IDP_CUENTA_INCOMPATIBLE");
                using var cambio = await Enviar(HttpMethod.Put, ruta + "/reset-password",
                    new { type = "password", temporary = true, value = clave });
                cambio.EnsureSuccessStatusCode();
                return new(true, sujeto, "CAMBIO_REQUERIDO");
            }
            if (usuario.Pendiente is "invitar" or "recuperar")
            {
                bool invitar = usuario.Pendiente == "invitar";
                string[] acciones = invitar ? ["VERIFY_EMAIL", "UPDATE_PASSWORD"] : ["UPDATE_PASSWORD"];
                using var accionesEnviadas = await Enviar(HttpMethod.Put, ruta + "/execute-actions-email?lifespan=900", acciones);
                accionesEnviadas.EnsureSuccessStatusCode();
                return new(true, sujeto, invitar ? "INVITACION_ENVIADA" : "RECUPERACION_ENVIADA");
            }

            bool habilitar = usuario.Pendiente == "desbloquear";
            using var actualizacion = await Enviar(HttpMethod.Put, ruta, new { enabled = habilitar });
            actualizacion.EnsureSuccessStatusCode();
            if (habilitar)
                return new(true, sujeto, "CUENTA_DESBLOQUEADA");
            using var cierre = await Enviar(HttpMethod.Post, ruta + "/logout");
            cierre.EnsureSuccessStatusCode();
            return new(true, sujeto, usuario.Pendiente == "bloquear" ? "CUENTA_BLOQUEADA" : "CUENTA_DESACTIVADA");
        }
        catch (Exception ex) when (!ct.IsCancellationRequested &&
            ex is HttpRequestException or OperationCanceledException or JsonException or KeyNotFoundException or InvalidOperationException)
        {
            return new(false, sujeto, "IDP_NO_DISPONIBLE");
        }
    }
}

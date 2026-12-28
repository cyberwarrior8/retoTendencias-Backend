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
    private sealed record Cuenta(string Id, string Username, string? Email, string[]? RequiredActions, bool Enabled);
    private sealed record Destino(string Emisor, string Cuenta, string Correo, string? Sujeto, string? Pendiente);

    public Task<ResultadoProveedor> ReservarAsync(CuentaTemporal cuenta, CancellationToken ct) =>
        EjecutarAsync(new(cuenta.Emisor, cuenta.Cuenta, cuenta.Correo, null, "reservar"), null, ct);

    public Task<ResultadoProveedor> ComprobarCambioAsync(string issuer, string sujeto, CancellationToken ct) =>
        EjecutarAsync(new(issuer, "", "", sujeto, "comprobar"), null, ct);

    public Task<ResultadoProveedor> TemporalAsync(CuentaTemporal cuenta, string clave, CancellationToken ct) =>
        EjecutarAsync(new(cuenta.Emisor, cuenta.Cuenta, cuenta.Correo, cuenta.Sujeto, "temporal"), clave, ct);

    public Task<ResultadoProveedor> EjecutarAsync(Usuario usuario, CancellationToken ct) =>
        EjecutarAsync(new(usuario.Emisor, usuario.Cuenta, usuario.Correo, usuario.Sujeto, usuario.Pendiente), null, ct);

    private async Task<string?> AccesoAsync(CancellationToken ct)
    {
        using var credenciales = new FormUrlEncodedContent(new Dictionary<string, string>
        {
            ["client_id"] = "pacc-usuarios",
            ["client_secret"] = secreto!,
            ["grant_type"] = "client_credentials"
        });
        using var respuesta = await http.PostAsync(emisor + "/protocol/openid-connect/token", credenciales, ct);
        respuesta.EnsureSuccessStatusCode();
        var contenido = await respuesta.Content.ReadFromJsonAsync<JsonElement>(ct);
        return contenido.GetProperty("access_token").GetString();
    }

    public async Task<bool> CerrarSesionAsync(string sesion, string sujeto, CancellationToken ct)
    {
        int realm = emisor.LastIndexOf("/realms/", StringComparison.Ordinal);
        if (realm < 0 || string.IsNullOrWhiteSpace(secreto))
            return false;
        using var limite = CancellationTokenSource.CreateLinkedTokenSource(ct);
        limite.CancelAfter(TimeSpan.FromSeconds(12));
        var token = limite.Token;
        try
        {
            string? acceso = await AccesoAsync(token);
            if (string.IsNullOrEmpty(acceso)) return false;

            var raiz = emisor.Insert(realm, "/admin");
            using var solicitud = new HttpRequestMessage(HttpMethod.Delete, raiz + "/sessions/" + Uri.EscapeDataString(sesion));
            solicitud.Headers.Authorization = new AuthenticationHeaderValue("Bearer", acceso);
            using var respuesta = await http.SendAsync(solicitud, token);
            if (respuesta.StatusCode == HttpStatusCode.NoContent) return true;
            if (respuesta.StatusCode != HttpStatusCode.NotFound) return false;

            // Distinguir un cierre ya aplicado de una ruta administrativa no disponible.
            using var consulta = new HttpRequestMessage(HttpMethod.Get, raiz + "/users/" + Uri.EscapeDataString(sujeto) + "/sessions");
            consulta.Headers.Authorization = new AuthenticationHeaderValue("Bearer", acceso);
            using var estado = await http.SendAsync(consulta, token);
            if (estado.StatusCode != HttpStatusCode.OK) return false;
            var lista = await estado.Content.ReadFromJsonAsync<JsonElement[]>(token);
            return lista is not null && lista.All(s => s.GetProperty("id").GetString() is string id && id != sesion);
        }
        catch (Exception ex) when (!ct.IsCancellationRequested &&
            ex is HttpRequestException or OperationCanceledException or JsonException or KeyNotFoundException or InvalidOperationException)
        {
            return false;
        }
    }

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
            string? acceso = await AccesoAsync(token);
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
            if (sujeto is null && usuario.Pendiente is "temporal" or "comprobar")
                return new(false, null, "IDP_CUENTA_INCOMPATIBLE");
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
                    var reserva = usuario.Pendiente == "reservar";
                    object perfil = new
                    {
                        username = usuario.Cuenta,
                        email = usuario.Correo,
                        enabled = !reserva,
                        emailVerified = false,
                        firstName = "Usuario",
                        lastName = "PACC",
                        requiredActions = reserva ? new[] { "UPDATE_PASSWORD" } : new[] { "VERIFY_EMAIL", "UPDATE_PASSWORD" }
                    };
                    using var alta = await Enviar(HttpMethod.Post, usuarios, perfil);
                    if (alta.StatusCode == HttpStatusCode.Conflict)
                        return new(false, null, "IDP_CUENTA_INCOMPATIBLE");
                    alta.EnsureSuccessStatusCode();
                    sujeto = alta.Headers.Location?.Segments.LastOrDefault();
                }
            }
            if (!Guid.TryParse(sujeto, out _))
                return new(false, usuario.Sujeto, "IDP_CUENTA_INCOMPATIBLE");

            var ruta = usuarios + "/" + Uri.EscapeDataString(sujeto);
            if (usuario.Pendiente == "reservar")
                return new(true, sujeto, "CUENTA_RESERVADA");

            async Task<Cuenta?> Consultar()
            {
                using var consulta = await Enviar(HttpMethod.Get, ruta);
                consulta.EnsureSuccessStatusCode();
                return await consulta.Content.ReadFromJsonAsync<Cuenta>(token);
            }

            if (usuario.Pendiente == "comprobar")
            {
                var actual = await Consultar();
                return actual is { Enabled: true, RequiredActions: [] } && actual.Id == sujeto
                    ? new(true, sujeto, "ACCESO_CONFIRMADO")
                    : new(false, sujeto, "CAMBIO_REQUERIDO");
            }
            if (clave is not null)
            {
                bool Pendiente(Cuenta? cuenta) => cuenta?.Id == sujeto && cuenta.Username == usuario.Cuenta
                    && cuenta.Email == usuario.Correo && cuenta.RequiredActions?.Contains("UPDATE_PASSWORD") == true;
                var actual = await Consultar();
                if (!Pendiente(actual))
                    return new(false, sujeto, "IDP_CUENTA_INCOMPATIBLE");

                // Detener nuevos accesos mientras se comprueba de nuevo la acción.
                // Si el titular terminó entretanto, no sustituir su contraseña personal.
                if (actual!.Enabled)
                {
                    using var pausa = await Enviar(HttpMethod.Put, ruta, new { enabled = false });
                    pausa.EnsureSuccessStatusCode();
                }
                try
                {
                    var pausada = await Consultar();
                    if (!Pendiente(pausada) || pausada!.Enabled)
                        return new(false, sujeto, "IDP_CUENTA_INCOMPATIBLE");
                    using var cambio = await Enviar(HttpMethod.Put, ruta + "/reset-password",
                        new { type = "password", temporary = true, value = clave });
                    cambio.EnsureSuccessStatusCode();
                }
                finally
                {
                    // El cliente puede haber cerrado la página durante el cambio.
                    using var restaurar = new CancellationTokenSource(TimeSpan.FromSeconds(4));
                    using var activar = new HttpRequestMessage(HttpMethod.Put, ruta);
                    activar.Headers.Authorization = new AuthenticationHeaderValue("Bearer", acceso);
                    activar.Content = JsonContent.Create(new { enabled = true });
                    using var habilitada = await http.SendAsync(activar, restaurar.Token);
                    habilitada.EnsureSuccessStatusCode();
                }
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

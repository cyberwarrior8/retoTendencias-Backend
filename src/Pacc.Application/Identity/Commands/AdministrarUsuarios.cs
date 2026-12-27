using System.Net.Mail;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;

namespace Pacc.Application.Identity.Commands;

public sealed class AdministrarUsuarios(IUsuarios usuarios, IProveedorIdentidad proveedor)
{
    public Task<Usuario[]> ListarAsync(SesionAutorizada actor, CancellationToken ct)
    {
        Autorizar(actor, lectura: true);
        return usuarios.ConsultarAsync(actor, null, ct);
    }

    public async Task<Usuario> ConsultarAsync(SesionAutorizada actor, long id, CancellationToken ct)
    {
        Autorizar(actor, lectura: true);
        var usuario = (await usuarios.ConsultarAsync(actor, id, ct)).SingleOrDefault() ?? throw new FalloOperacion(404);
        actor.Exigir(actor.Permisos.Contains("usuarios.consultar") ? "usuarios.consultar" : "usuarios.administrar",
            usuario.TenantId, usuario.DepartamentoId);
        return usuario;
    }

    public async Task<Usuario> InvitarAsync(SesionAutorizada actor, AltaUsuario datos, CancellationToken ct)
    {
        Autorizar(actor);
        if (datos.AccesoInicial is { } acceso)
        {
            AdministrarRoles.ExigirDelegacion(actor);
            AdministrarRoles.Validar(acceso.Rol, acceso.Permisos);
        }
        var correo = datos.Correo?.Trim().ToLowerInvariant();
        if (correo is not { Length: > 0 and <= 254 } || !MailAddress.TryCreate(correo, out var mail)
            || mail.Address != correo || !mail.Host.Contains('.') || correo.Any(c => c > 127 || char.IsControl(c)))
            throw new FalloOperacion(422, campo: "correo", detalle: "Indique un correo válido.");
        ValidarDepartamento(actor, datos.DepartamentoId);
        var creado = await usuarios.CrearAsync(actor, datos with { Nombre = Nombre(datos.Nombre), Correo = correo }, ct);
        return await SincronizarAsync(actor, creado.Id, creado.Revision, ct);
    }

    public Task<Usuario> EditarAsync(SesionAutorizada actor, long id, EdicionUsuario datos, CancellationToken ct)
    {
        Autorizar(actor);
        ValidarDepartamento(actor, datos.DepartamentoId);
        return usuarios.CambiarAsync(actor, id, datos.RevisionEsperada, (usuario, _) =>
        {
            ValidarDestino(actor, usuario);
            if (usuario.AccesoInicial is not null && usuario.DepartamentoId != datos.DepartamentoId)
                AdministrarRoles.ExigirDelegacion(actor);
            if (usuario.Pendiente is not null || usuario.Estado == "desactivado")
                throw TransicionInvalida();
            return Task.FromResult(usuario with
            {
                Nombre = Nombre(datos.Nombre),
                DepartamentoId = datos.DepartamentoId,
                Resultado = "PERFIL_ACTUALIZADO"
            });
        }, ct);
    }

    public async Task<Usuario> EjecutarAsync(SesionAutorizada actor, long id, AccionUsuario datos, CancellationToken ct)
    {
        Autorizar(actor);
        if (datos.Accion == "reintentar")
            return await SincronizarAsync(actor, id, datos.RevisionEsperada, ct);
        // Confirmar el cierre local antes de llamar al IdP. Un corte conserva la intención en la cuenta.
        var cambio = await usuarios.CambiarAsync(actor, id, datos.RevisionEsperada, (actual, _) =>
        {
            ValidarDestino(actor, actual);
            if (actual.Pendiente is not null && datos.Accion != "desactivar"
                && !(datos.Accion == "bloquear" && actual.Pendiente == "recuperar"))
                throw TransicionInvalida();
            var estado = (datos.Accion, actual.Estado) switch
            {
                ("bloquear", "activo") => "bloqueado",
                ("desbloquear", "bloqueado") => "bloqueado",
                ("desactivar", not "desactivado") => "desactivado",
                ("recuperar", "activo") => "activo",
                ("invitar", "invitado") => "invitado",
                ("bloquear" or "desbloquear" or "desactivar" or "recuperar" or "invitar", _) => throw TransicionInvalida(),
                _ => throw new FalloOperacion(422, campo: "accion", detalle: "Elija una acción de acceso válida.")
            };
            return Task.FromResult(actual with { Estado = estado, Pendiente = datos.Accion, Resultado = "IDP_PENDIENTE" });
        }, ct);
        return await SincronizarAsync(actor, id, cambio.Revision, ct);
    }

    private Task<Usuario> SincronizarAsync(SesionAutorizada actor, long id, long revision, CancellationToken ct) =>
        usuarios.CambiarAsync(actor, id, revision, async (actual, token) =>
        {
            ValidarDestino(actor, actual);
            if (actual.Pendiente is null)
                throw TransicionInvalida();
            var resultado = await proveedor.EjecutarAsync(actual, token);
            if (!resultado.Confirmado)
                return actual with { Sujeto = resultado.Sujeto, Resultado = resultado.Codigo };
            return actual with
            {
                Estado = actual.Pendiente == "desbloquear" ? "activo" : actual.Estado,
                RevocadoHasta = actual.Pendiente == "bloquear"
                    ? Math.Max(actual.RevocadoHasta, DateTimeOffset.UtcNow.ToUnixTimeSeconds()) : actual.RevocadoHasta,
                Sujeto = resultado.Sujeto,
                Pendiente = null,
                Resultado = resultado.Codigo
            };
        }, ct);

    private static void Autorizar(SesionAutorizada actor, bool lectura = false)
    {
        if (actor.TenantId <= 0 || !(actor.Permisos.Contains("usuarios.administrar") ||
            lectura && actor.Permisos.Contains("usuarios.consultar")))
            throw new FalloOperacion(403);
    }

    private static void ValidarDestino(SesionAutorizada actor, Usuario usuario)
    {
        actor.Exigir("usuarios.administrar", usuario.TenantId, usuario.DepartamentoId);
        if (actor.Sujeto == usuario.Sujeto)
            throw new FalloOperacion(403);
    }

    private static void ValidarDepartamento(SesionAutorizada actor, long departamento)
    {
        if (departamento <= 0 || actor.DepartamentoId is not null && actor.DepartamentoId != departamento)
            throw new FalloOperacion(422, "DEPARTAMENTO_INVALIDO", "departamentoId", "Seleccione un departamento vigente de su ámbito.");
    }

    private static string Nombre(string? nombre) =>
        nombre?.Trim() is { Length: > 0 and <= 150 } value && !value.Any(char.IsControl)
            ? value : throw new FalloOperacion(422, campo: "nombre", detalle: "Use un nombre de 1 a 150 caracteres.");

    private static FalloOperacion TransicionInvalida() =>
        new(409, "TRANSICION_NO_DISPONIBLE", "accion", "Compruebe el estado y la acción pendiente.");
}

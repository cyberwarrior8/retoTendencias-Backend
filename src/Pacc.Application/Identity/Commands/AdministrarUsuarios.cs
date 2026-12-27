using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;

namespace Pacc.Application.Identity.Commands;

public sealed class AdministrarUsuarios(IUsuarios usuarios, IProveedorIdentidad proveedor, ClavesTemporales claves)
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

    public async Task<VistaClave> PrepararAsync(SesionAutorizada actor, AltaUsuario datos, CancellationToken ct)
    {
        var alta = Normalizar(actor, datos);
        await usuarios.ValidarAltaAsync(actor, alta, ct);
        return claves.Preparar(actor, actor.TenantId, alta);
    }

    public async Task<Usuario> CrearAsync(SesionAutorizada actor, ConfirmacionClave datos, CancellationToken ct)
    {
        Autorizar(actor);
        var (alta, clave) = claves.Consumir<AltaUsuario>(actor, actor.TenantId, datos);
        var usuario = await usuarios.CrearAsync(actor, Normalizar(actor, alta), ct);
        return await EmitirAsync(actor, usuario, clave, ct);
    }

    public async Task<VistaClave> PrepararCambioAsync(SesionAutorizada actor, long id, RevisionClave datos,
        CancellationToken ct)
    {
        Autorizar(actor);
        var usuario = await ConsultarAsync(actor, id, ct);
        ValidarCambio(actor, usuario, datos.RevisionEsperada);
        return claves.Preparar(actor, id, datos);
    }

    public async Task<Usuario> RestablecerAsync(SesionAutorizada actor, long id, ConfirmacionClave datos,
        CancellationToken ct)
    {
        Autorizar(actor);
        var (revision, clave) = claves.Consumir<RevisionClave>(actor, id, datos);
        var usuario = await ConsultarAsync(actor, id, ct);
        ValidarCambio(actor, usuario, revision.RevisionEsperada);
        return await EmitirAsync(actor, usuario, clave, ct);
    }

    private static void ValidarCambio(SesionAutorizada actor, Usuario usuario, long revision)
    {
        ValidarDestino(actor, usuario);
        if (!usuario.AltaTemporal || usuario.Estado != "invitado" || usuario.Pendiente is not (null or "temporal") ||
            usuario.Revision != revision)
            throw TransicionInvalida();
        if (usuario.AccesoInicial is not null)
            AdministrarRoles.ExigirDelegacion(actor);
    }

    private async Task<Usuario> EmitirAsync(SesionAutorizada actor, Usuario usuario, string clave, CancellationToken ct)
    {
        // Registrar la solicitud antes de habilitar una clave. El proveedor
        // reserva primero una identidad sin credenciales que se puede reanudar.
        usuario = await usuarios.CambiarAsync(actor, usuario.Id, usuario.Revision, async (actual, token) =>
        {
            ValidarCambio(actor, actual, usuario.Revision);
            if (actual.Sujeto is null)
            {
                var reserva = await proveedor.ReservarAsync(new(actual.Emisor, actual.Cuenta, actual.Correo, null), token);
                if (!reserva.Confirmado || reserva.Sujeto is null)
                    return actual with { Resultado = reserva.Codigo };
                actual = actual with { Sujeto = reserva.Sujeto };
            }
            else
            {
                var estado = await proveedor.ComprobarCambioAsync(actual.Emisor, actual.Sujeto, token);
                if (estado.Codigo != "CAMBIO_REQUERIDO")
                    throw new FalloOperacion(estado.Confirmado ? 409 : 503, "REVISAR_ACTIVACION");
            }
            return actual with { Pendiente = null, Resultado = "CLAVE_SOLICITADA" };
        }, ct);
        if (usuario.Sujeto is null)
            return usuario;
        return await usuarios.CambiarAsync(actor, usuario.Id, usuario.Revision, async (actual, token) =>
        {
            ValidarCambio(actor, actual, usuario.Revision);
            var resultado = await proveedor.TemporalAsync(
                new(actual.Emisor, actual.Cuenta, actual.Correo, actual.Sujeto), clave, token);
            if (resultado.Codigo == "IDP_CUENTA_INCOMPATIBLE")
                throw TransicionInvalida();
            if (!resultado.Confirmado)
                throw new FalloOperacion(503, resultado.Codigo);
            return actual with { Resultado = "CAMBIO_REQUERIDO", Pendiente = null };
        }, ct);
    }

    private static AltaUsuario Normalizar(SesionAutorizada actor, AltaUsuario datos)
    {
        Autorizar(actor);
        if (datos.AccesoInicial is { } acceso)
        {
            AdministrarRoles.ExigirDelegacion(actor);
            AdministrarRoles.Validar(acceso.Rol, acceso.Permisos);
        }
        ValidarDepartamento(actor, datos.DepartamentoId);
        return datos with { Nombre = ClavesTemporales.Nombre(datos.Nombre), Correo = ClavesTemporales.Correo(datos.Correo) };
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
                Nombre = ClavesTemporales.Nombre(datos.Nombre),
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
                ("invitar", "invitado") when !actual.AltaTemporal => "invitado",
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
            if (actual.Pendiente is null or "temporal" || actual.AltaTemporal && actual.Pendiente == "invitar")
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

    private static FalloOperacion TransicionInvalida() =>
        new(409, "TRANSICION_NO_DISPONIBLE", "accion", "Compruebe el estado y la acción pendiente.");
}

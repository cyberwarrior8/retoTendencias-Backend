using System.Globalization;
using System.Text.RegularExpressions;
using Pacc.Application.Budget.Contracts;
using Pacc.Application.Budget.Ports;
using Pacc.Application.Identity.Contracts;

namespace Pacc.Application.Budget.Commands;

public sealed class AdministrarPresupuesto(IPresupuesto repositorio)
{
    private static void Consultar(SesionAutorizada actor) =>
        actor.Exigir("techos.consultar", actor.TenantId, actor.DepartamentoId);

    private static void Administrar(SesionAutorizada actor) =>
        actor.Exigir("techos.administrar", actor.TenantId, null);

    public Task<AmbitosPresupuestarios> AmbitosAsync(SesionAutorizada actor, CancellationToken ct)
    {
        Consultar(actor);
        return repositorio.AmbitosAsync(actor, ct);
    }

    public Task<CatalogoPresupuestario> CatalogoAsync(SesionAutorizada actor, long ejercicio, CancellationToken ct)
    {
        Consultar(actor);
        return repositorio.CatalogoAsync(actor, ejercicio, ct);
    }

    public Task<Clasificador> GuardarClasificadorAsync(SesionAutorizada actor, long ejercicio, string tipo,
        long? id, DatosClasificador datos, CancellationToken ct)
    {
        Administrar(actor);
        if (tipo is not ("partida" or "programa" or "subprograma" or "actividad" or "proyecto" or
            "fondo" or "fuente" or "financiador"))
            throw Invalido("tipo", "Seleccione una dimensión presupuestaria.");
        if ((tipo is "subprograma" or "actividad") != (datos.PadreId is not null) || datos.PadreId is <= 0)
            throw Invalido("padreId", "Solo subprograma y actividad requieren un clasificador superior.");
        if (string.IsNullOrEmpty(datos.Codigo) || datos.Codigo.Length > 100 ||
            datos.Codigo.Any(c => char.IsWhiteSpace(c) || char.IsControl(c)))
            throw Invalido("codigo", "Use un código de hasta 100 caracteres sin espacios.");
        if (string.IsNullOrWhiteSpace(datos.Nombre) || datos.Nombre.Length > 200 || datos.Nombre.Any(char.IsControl))
            throw Invalido("nombre", "Indique un nombre de hasta 200 caracteres.");
        return repositorio.GuardarClasificadorAsync(actor, ejercicio, tipo, id,
            datos with { Nombre = datos.Nombre.Trim() }, ct);
    }

    public Task<Clasificacion> GuardarClasificacionAsync(SesionAutorizada actor, long ejercicio, long? id,
        DatosClasificacion datos, CancellationToken ct)
    {
        Administrar(actor);
        if (string.IsNullOrWhiteSpace(datos.CodigoAuxiliar) || datos.CodigoAuxiliar.Any(char.IsControl))
            throw Invalido("codigoAuxiliar", "Seleccione un auxiliar del catálogo.");
        if (datos.PartidaId <= 0 || datos.ActividadId <= 0 || datos.ProyectoId is <= 0 ||
            datos.FondoId <= 0 || datos.FuenteId <= 0 || datos.FinanciadorId <= 0)
            throw Invalido("clasificacion", "Seleccione los clasificadores vigentes del ejercicio.");
        return repositorio.GuardarClasificacionAsync(actor, ejercicio, id, datos, ct);
    }

    public Task<Techo[]> ListarAsync(SesionAutorizada actor, long ejercicio, CancellationToken ct)
    {
        Consultar(actor);
        return repositorio.ListarAsync(actor, ejercicio, ct);
    }

    public Task<Techo> CrearAsync(SesionAutorizada actor, long ejercicio, NuevoTecho datos, CancellationToken ct)
    {
        Administrar(actor);
        var valido = (datos.Nivel, datos.DepartamentoId, datos.ProyectoId, datos.FuenteId) switch
        {
            ("INSTITUCIONAL", null, null, null) => true,
            ("DEPARTAMENTAL", > 0, null, null) => true,
            ("PROYECTO", null, > 0, null or > 0) => true,
            ("PARTICIPACION", > 0, > 0, null) => true,
            _ => false
        };
        if (!valido)
            throw Invalido("nivel", "El nivel y las referencias del techo deben corresponder al mismo ámbito.");
        return repositorio.CrearAsync(actor, ejercicio, datos, Importe(datos.Moneda, datos.Monto), ct);
    }

    public Task<Techo> EditarAsync(SesionAutorizada actor, long ejercicio, long id, CambioTecho datos, CancellationToken ct)
    {
        Administrar(actor);
        if (datos.RevisionEsperada <= 0)
            throw Invalido("revisionEsperada", "Indique la revisión positiva del techo.");
        return repositorio.EditarAsync(actor, ejercicio, id, datos, Importe(datos.Moneda, datos.Monto), ct);
    }

    public Task<Techo[]> DisponibilidadAsync(SesionAutorizada actor, long ejercicio, long departamento,
        long? proyecto, long? fuente, CancellationToken ct)
    {
        actor.Exigir("techos.consultar", actor.TenantId, departamento);
        if (departamento <= 0 || proyecto is <= 0 || fuente is <= 0)
            throw Invalido("ambito", "Indique las referencias positivas del ámbito.");
        return repositorio.DisponibilidadAsync(actor, ejercicio, departamento, proyecto, fuente, ct);
    }

    private static decimal Importe(string moneda, string monto)
    {
        if (!Regex.IsMatch(moneda ?? "", @"\A[A-Z]{3}\z"))
            throw Invalido("moneda", "Indique la moneda del ejercicio.");
        if (monto is null || !Regex.IsMatch(monto, @"\A(?:0|[1-9][0-9]{0,15})\.[0-9]{2}\z"))
            throw Invalido("monto", "Use un monto no negativo con hasta 16 enteros y dos decimales.");
        return decimal.Parse(monto, CultureInfo.InvariantCulture);
    }

    private static FalloOperacion Invalido(string campo, string detalle) =>
        new(422, campo: campo, detalle: detalle);
}

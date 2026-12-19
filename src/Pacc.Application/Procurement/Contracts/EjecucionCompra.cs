using System.Text.Json.Serialization;

namespace Pacc.Application.Procurement.Contracts;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record RegistrarEjecucion(long ExpedienteId, string Tipo, string Numero, long? OrigenId,
    string Moneda, string Importe, string? Cantidad, [property: JsonRequired] DateOnly Fecha, Guid ReferenciaOperacion);

public sealed record RegistroEjecucion(long RegistroId, long SolicitudId, long ExpedienteId,
    string Tipo, string Numero, long? OrigenId, string Moneda, string Importe, string? Cantidad,
    DateOnly Fecha, long UsuarioId, Guid ReferenciaOperacion, DateTimeOffset Creado);

public sealed record EjecucionCompra(long SolicitudId, long ExpedienteId, long ProcesoId, long VersionId,
    long GrupoId, long EjercicioId, int Anio, string CodigoUnidad, string Moneda, string Importe,
    string Cantidad, RegistroEjecucion[] Registros);

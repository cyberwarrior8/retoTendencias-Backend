using System.Text.Json.Serialization;

namespace Pacc.Application.Budget.Contracts;

public sealed record EjercicioPresupuestario(long EjercicioId, int Anio, string Moneda, bool Vigente);
public sealed record DepartamentoPresupuestario(long DepartamentoId, string Codigo, string Nombre);
public sealed record AmbitosPresupuestarios(EjercicioPresupuestario[] Ejercicios, DepartamentoPresupuestario[] Departamentos);
public sealed record Clasificador(long Id, string Tipo, string Codigo, string Nombre, long? PadreId);
public sealed record AuxiliarPresupuestario(string Codigo, string Nombre);
public sealed record Clasificacion(long ClasificacionId, long PartidaId, string CodigoAuxiliar,
    long ActividadId, long? ProyectoId, long FondoId, long FuenteId, long FinanciadorId);
public sealed record CatalogoPresupuestario(long EjercicioId, string Moneda, Clasificador[] Clasificadores,
    AuxiliarPresupuestario[] Auxiliares, Clasificacion[] Clasificaciones);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record DatosClasificador(string Codigo, string Nombre, long? PadreId = null);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record DatosClasificacion(long PartidaId, string CodigoAuxiliar, long ActividadId,
    [property: JsonRequired] long? ProyectoId, long FondoId, long FuenteId, long FinanciadorId);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record NuevoTecho(string Moneda, string Nivel, string Monto,
    long? DepartamentoId = null, long? ProyectoId = null, long? FuenteId = null);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record CambioTecho(string Moneda, string Monto, long RevisionEsperada);

public sealed record Techo(long EjercicioId, string Moneda, string Nivel, long? DepartamentoId, long? ProyectoId,
    long? FuenteId, long? TechoId, long? Revision, string? Monto, string? Disponible, string Condicion,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? SinParticipacion = null);

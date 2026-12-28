using System.Text.Json;
using System.Text.Json.Serialization;

namespace Pacc.Application.Identity.Contracts;

public sealed record EjercicioInstitucional(long EjercicioId, int Anio, string Moneda);

public sealed record Institucion(long TenantId, string Codigo, string Nombre, string Dominio, bool Activa,
    long EjercicioId, int Anio, string Moneda, Dictionary<string, JsonElement> Parametros, string? LogoPng, long Revision,
    EjercicioInstitucional[] Ejercicios,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] AdministradorInstitucional? Administrador = null);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record DatosInstitucion(string Codigo, string Nombre, string Dominio, int Anio,
    [property: JsonRequired] string? Moneda, Dictionary<string, JsonElement> Parametros,
    [property: JsonRequired] string? LogoPng, long? RevisionEsperada = null);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record EstadoInstitucion([property: JsonRequired] bool Activa, long RevisionEsperada);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record PreparacionEjercicio(int Anio, string Moneda, long RevisionEsperada);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record VigenciaEjercicio(long EjercicioId, long RevisionEsperada);

public static class Alcance
{
    public static bool EsPlataforma(this SesionAutorizada sesion) =>
        sesion.TenantId == 0 && sesion.Rol == "plataforma" && sesion.Permisos.Contains("instituciones.plataforma");
}

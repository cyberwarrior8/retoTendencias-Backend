using Pacc.Application.Planning.Contracts;

namespace Pacc.Application.Planning.Queries;

internal static class CompararVersiones
{
    private sealed record Aporte(long Grupo, ClaveGrupoPlan Clave, OrigenPlan Linea);

    private static ClaveGrupoPlan Clave(GrupoPlan g) =>
        new(g.DepartamentoId, g.CodigoUnspsc, g.Rubro, g.Trimestre, g.CodigoUnidad, g.CodigoAuxiliar, g.Moneda);

    private static CortePlan Corte(VersionPlan v) => new(v.VersionId, v.Corte, v.Criterios, v.Moneda, v.Total);

    private static Dictionary<(string, Guid, int), Aporte> Aportes(Dictionary<ClaveGrupoPlan, GrupoPlan> grupos) =>
        grupos.SelectMany(par => par.Value.Origenes.Select(o => new Aporte(par.Value.GrupoId, par.Key, o)))
            .ToDictionary(x => (x.Linea.RequerimientoId, x.Linea.LineaId, x.Linea.Trimestre));

    // Una etiqueta actual del directorio no es parte del contenido congelado del plan.
    private static OrigenPlan? Contenido(OrigenPlan? linea) => linea is null ? null :
        linea with { Proyecto = null, Fuente = null, NombreInsumo = null };

    private static string Tipo(object? antes, object? despues) =>
        antes is null ? "alta" : despues is null ? "baja" : "cambio";

    internal static ComparacionPlan Comparar(VersionPlan antes, VersionPlan despues)
    {
        var a = antes.Grupos.ToDictionary(Clave);
        var b = despues.Grupos.ToDictionary(Clave);
        List<DiferenciaGrupo> grupos = [];
        foreach (var clave in a.Keys.Union(b.Keys))
        {
            var previo = a.GetValueOrDefault(clave);
            var nuevo = b.GetValueOrDefault(clave);
            // La lectura ordena por requerimiento y línea dentro del grupo.
            var composicion = previo is null || nuevo is null || !previo.Origenes
                .Select(Contenido).SequenceEqual(nuevo.Origenes.Select(Contenido));
            if (composicion || previo?.Importe != nuevo?.Importe)
                grupos.Add(new(Tipo(previo, nuevo), clave, previo?.GrupoId, nuevo?.GrupoId,
                    previo?.Importe, nuevo?.Importe, composicion)
                {
                    Departamento = nuevo?.Departamento ?? previo?.Departamento,
                    NombreUnspsc = nuevo?.NombreUnspsc ?? previo?.NombreUnspsc,
                    NombreAuxiliar = nuevo?.NombreAuxiliar ?? previo?.NombreAuxiliar,
                    NombreUnidad = nuevo?.NombreUnidad ?? previo?.NombreUnidad
                });
        }

        // El ordinal del grupo puede cambiar al insertar otra clave. La identidad de la línea
        // no incluye ese ordinal ni la revisión, que sí forma parte del contenido comparado.
        var izquierda = Aportes(a);
        var derecha = Aportes(b);
        List<DiferenciaOrigen> origenes = [];
        foreach (var identidad in izquierda.Keys.Union(derecha.Keys))
        {
            var previo = izquierda.GetValueOrDefault(identidad);
            var nuevo = derecha.GetValueOrDefault(identidad);
            var distintaClave = previo is not null && nuevo is not null && previo.Clave != nuevo.Clave;
            if (distintaClave || Contenido(previo?.Linea) != Contenido(nuevo?.Linea))
                origenes.Add(new(Tipo(previo, nuevo), previo?.Grupo, nuevo?.Grupo, distintaClave,
                    previo?.Linea, nuevo?.Linea));
        }
        return new(antes.TenantId, antes.EjercicioId, antes.PeriodoId, Corte(antes), Corte(despues),
            antes.Criterios != despues.Criterios, grupos.ToArray(), origenes.ToArray());
    }
}

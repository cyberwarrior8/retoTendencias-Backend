using Pacc.Application.Planning.Queries;

namespace Pacc.Api.Endpoints;

internal static class ContractEndpoints
{
    internal const string Path = "/api/v1/ejemplos/requerimientos/{id}";

    internal static IResult Get(string id, string? revisionEsperada, HttpContext http, ConsultarEjemplo query)
    {
        var result = query.Ejecutar(http.User.FindFirst("sub")?.Value, new(id, revisionEsperada));
        return result.Estado switch
        {
            Resultado.Correcto => Results.Ok(result.Datos),
            Resultado.SinPermiso => ApiProblem.Result(http, 403),
            Resultado.Ausente => ApiProblem.Result(http, 404),
            Resultado.Conflicto => ApiProblem.Result(http, 409),
            Resultado.Invalido => ApiProblem.Result(http, 422, result.Errores),
            _ => throw new InvalidOperationException()
        };
    }
}

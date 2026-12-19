using System.Text.Json;
using Microsoft.OpenApi;
using Pacc.Api.Endpoints;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Api.Bootstrap;

internal static class EjemplosCabecera
{
    internal static void Aplicar(OpenApiDocument doc)
    {
        const string id = "8497375a-715c-4baa-9bc3-620d4c4c68ce";
        var crear = doc.Paths[CabeceraEndpoints.Path].Operations![HttpMethod.Post];
        var leer = doc.Paths[CabeceraEndpoints.Path + "/{id}"].Operations![HttpMethod.Get];
        var editar = doc.Paths[CabeceraEndpoints.Path + "/{id}/cabecera"].Operations![HttpMethod.Put];
        var datos = new DatosCabecera(1001, 2026, 1, 11, Guid.Parse("ff2b60cd-885e-45ec-975f-ad252d0431f2"));
        var alta = new CabeceraBorrador(id, 1, "borrador", 1001, 2026, "DOP", 1, 11, null, null, null, null, 0, "0.00");
        var cambio = datos with
        {
            ReferenciaOperacion = Guid.Parse("cd25d58f-5914-4faf-9dd2-dd41f78b1b5d"),
            RevisionEsperada = 1,
            ProyectoId = 1,
            FuenteId = 1,
            AreaId = 15,
            ResponsableId = 1
        };
        var json = JsonSerializerOptions.Web;
        crear.RequestBody!.Content!["application/json"].Example = JsonSerializer.SerializeToNode(datos, json);
        editar.RequestBody!.Content!["application/json"].Example = JsonSerializer.SerializeToNode(cambio, json);
        foreach (var operacion in new[] { leer, editar })
            operacion.Parameters!.OfType<OpenApiParameter>().Single().Example = id;
        crear.Responses!["201"].Content!.Values.Single().Example = JsonSerializer.SerializeToNode(alta, json);
        leer.Responses!["200"].Content!.Values.Single().Example = JsonSerializer.SerializeToNode(alta, json);
        editar.Responses!["200"].Content!.Values.Single().Example = JsonSerializer.SerializeToNode(
            alta with { Revision = 2, ProyectoId = 1, FuenteId = 1, AreaId = 15, ResponsableId = 1 }, json);
        editar.Responses["409"].Content!.Values.Single().Example = JsonSerializer.SerializeToNode(
            ApiProblem.Create(409, "ejemplo", new Dictionary<string, string[]> { ["revisionEsperada"] = ["Consulte la revisión vigente."] }), json);
    }
}

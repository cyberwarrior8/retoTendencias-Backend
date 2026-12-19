using System.Text.Json;
using Microsoft.OpenApi;
using Pacc.Api.Endpoints;
using Pacc.Application.Catalog.Contracts;

namespace Pacc.Api.Bootstrap;

internal static class EjemplosCatalogo
{
    internal static void Aplicar(OpenApiDocument doc)
    {
        var insumos = doc.Paths[CatalogoEndpoints.Path + "/insumos"].Operations!;
        var crear = insumos[HttpMethod.Post];
        var consultar = insumos[HttpMethod.Get];
        var importar = doc.Paths[CatalogoEndpoints.Path + "/importaciones"].Operations![HttpMethod.Post];
        var datos = new DatosInsumo("INS-0002", "Resma reciclada", null, "14111507", "211101", "RES", "12.50",
            "ACTIVO", "2027-01-01", "alta-02");
        crear.RequestBody!.Content!["application/json"].Example = JsonSerializer.SerializeToNode(datos, JsonSerializerOptions.Web);
        var lote = new ResultadoCatalogo(Guid.Parse("d64eb97d-070f-4841-8cdc-d027017511f2"), "alta-02",
            "CONFIRMADO", [new RevisionInsumo(2, "INS-0002", 1)]);
        Respuesta(crear, "201", lote);

        foreach (var parametro in consultar.Parameters!.OfType<OpenApiParameter>())
            parametro.Example = parametro.Name switch
            {
                "fecha" => "2027-01-15",
                "texto" => "resma",
                "codigo" => "INS-0002",
                "vista" => "vigentes",
                "estado" => "ACTIVO",
                "pagina" => 1,
                _ => 25
            };
        var fecha = new DateOnly(2027, 1, 15);
        Respuesta(consultar, "200", new PaginaCatalogo(fecha, "vigentes", 1, 25, "DOP", 1,
            [new(datos.Codigo, datos.Nombre, null, datos.CodigoUnspsc, datos.CodigoAuxiliar, datos.CodigoUnidad,
                datos.PrecioReferencia, datos.Estado, new DateOnly(2027, 1, 1), 1, 1, true)]));

        foreach (var parametro in importar.Parameters!.OfType<OpenApiParameter>())
            parametro.Example = parametro.Name == "formato" ? "csv" : "carga-02";
        foreach (var (tipo, media) in importar.RequestBody!.Content!)
        {
            if (tipo == "text/csv")
                media.Example = "version_plantilla,codigo_insumo,nombre_insumo,descripcion_tecnica,codigo_unspsc," +
                    "codigo_auxiliar,codigo_unidad,precio_referencia,estado,vigente_desde\n" +
                    "PACC-CAT-V1,INS-0002,Resma reciclada,,14111507,211101,RES,12.50,ACTIVO,2027-01-01\n";
            else
                media.Schema = new OpenApiSchema { Type = JsonSchemaType.String, Format = "binary" };
        }
        Respuesta(importar, "200", lote with
        {
            ReferenciaOperacion = "carga-02",
            ImportacionId = Guid.Parse("f5c1bb07-8d88-48c4-ad73-d758347935a0"),
            Filas = [new RevisionInsumo(2, "INS-0002", 2)]
        });
        Respuesta(importar, "422", new ProblemaCatalogo(422, "FILAS_INVALIDAS", "Corrija los valores indicados.",
            "ejemplo", "RECHAZADO", 0, "fila", [new(2, "codigo_unidad", "REFERENCIA_INVALIDA", "UND")]));
    }

    private static void Respuesta<T>(OpenApiOperation operacion, string estado, T ejemplo) =>
        operacion.Responses![estado].Content!.Values.Single().Example =
            JsonSerializer.SerializeToNode(ejemplo, JsonSerializerOptions.Web);
}

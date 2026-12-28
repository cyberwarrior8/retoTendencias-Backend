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
        var alta = new CabeceraBorrador(id, 1, "borrador", 1001, 2026, "DOP", 1, 11, null, null, null, null, 0, "0.00", "abierto")
        {
            Contexto = new("D1 - Departamento de planificación", new(2026, 1, 1), new(2026, 12, 31))
        };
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
            alta with
            {
                Revision = 2,
                ProyectoId = 1,
                Proyecto = "PR1 - Mantenimiento",
                FuenteId = 1,
                Fuente = "F1 - Fondos generales",
                AreaId = 15,
                Area = "A1 - Servicios",
                ResponsableId = 1,
                Responsable = "Julia García"
            }, json);
        editar.Responses["409"].Content!.Values.Single().Example = JsonSerializer.SerializeToNode(
            ApiProblem.Create(409, "ejemplo", new Dictionary<string, string[]> { ["revisionEsperada"] = ["Consulte la revisión vigente."] }), json);
        Lineas(doc, id);
        Importaciones(doc, id);
    }

    private static void Importaciones(OpenApiDocument doc, string id)
    {
        var referencia = Guid.Parse("45190ef4-9b29-4b08-941b-849f37251c5a");
        var fila = new FilaImportada(2, "VALIDADA", null, "PAPEL", 1, "Resma blanca", "14111507", "211101", "RES", "20.03");
        var previa = new ResultadoImportacion(referencia, "csv", "PACC-REQ-V1", "REEMPLAZO_TOTAL",
            "VALIDADO", id, 1001, 2026, 1, 2, null, "DOP", 1, 1, 0, "20.03", new string('A', 64), [fila]);
        var guardada = previa with
        {
            Estado = "CONFIRMADO",
            Revision = 3,
            Confirmadas = 1,
            Filas = [fila with { Estado = "CONFIRMADA", LineaId = Guid.Parse("00548c9f-0d24-49d3-a894-7dfc30e3bb28") }]
        };
        foreach (string sufijo in new[] { "/prevalidar", "", "/{referencia}" })
        {
            var operacion = doc.Paths[ImportacionEndpoints.Ruta + sufijo].Operations!.Values.Single();
            operacion.Responses!["200"].Content!.Values.Single().Example =
                JsonSerializer.SerializeToNode(sufijo == "/prevalidar" ? previa : guardada, JsonSerializerOptions.Web);
            if (operacion.RequestBody == null)
                continue;
            foreach (var (tipo, media) in operacion.RequestBody.Content!)
            {
                if (tipo == "text/csv")
                    media.Example = "version_plantilla,codigo_insumo,rubro,descripcion_tecnica,precio_unitario," +
                        "cantidad_t1,cantidad_t2,cantidad_t3,cantidad_t4\nPACC-REQ-V1,PAPEL,Oficina,Resma,10.01,0.5,1.5,0,0\n";
                else
                    media.Schema = new OpenApiSchema { Type = JsonSchemaType.String, Format = "binary" };
            }
            operacion.Responses["422"].Content!.Values.Single().Example = JsonSerializer.SerializeToNode(
                new ProblemaImportacion(422, "FILAS_INVALIDAS", "Revise las filas indicadas. Ninguna se aplicó.",
                    "ejemplo", "RECHAZADO", 0, "fila", [], [new(2, "cantidad_t2", "CELDA_ERROR", "#REF!")]),
                JsonSerializerOptions.Web);
        }
    }

    private static void Lineas(OpenApiDocument doc, string id)
    {
        var ruta = doc.Paths[CabeceraEndpoints.Path + "/{id}/lineas"].Operations!;
        var entrada = new GuardarLineas(2, Guid.Parse("cbb04d9a-81fd-4556-ab65-292612c15459"),
            [new DatosLinea("Papelería", "INS-0001", 1, "10.01", "0.5", "1.5", "0", "0", DescripcionTecnica: "Resma")]);
        var salida = new DetalleBorrador(id, 3, "borrador", "DOP", "20.03",
            [new LineaBorrador(Guid.Parse("b98f7713-1f1f-4de9-8579-be795a54d3ff"), "Papelería", "INS-0001", 1,
                "Resma de papel", "Resma", "14111507", "211101", "RES", "10.01", "0.5000", "1.5000",
                "0.0000", "0.0000", "5.01", "15.02", "0.00", "0.00", "20.03")]);
        foreach (var operacion in ruta.Values)
        {
            operacion.Parameters!.OfType<OpenApiParameter>().Single().Example = id;
            operacion.Responses!["200"].Content!.Values.Single().Example =
                JsonSerializer.SerializeToNode(salida, JsonSerializerOptions.Web);
        }
        var guardar = ruta[HttpMethod.Put];
        guardar.RequestBody!.Content!["application/json"].Example = JsonSerializer.SerializeToNode(entrada, JsonSerializerOptions.Web);
        const string mensaje = "El insumo cambió. Actualice la selección y confirme sus atributos.";
        guardar.Responses!["409"].Content!.Values.Single().Example = JsonSerializer.SerializeToNode(
            new ApiProblem(409, "INSUMO_ACTUALIZADO", mensaje, "ejemplo",
                new Dictionary<string, string[]> { ["lineas[0].revisionInsumo"] = [mensaje] }), JsonSerializerOptions.Web);
    }
}

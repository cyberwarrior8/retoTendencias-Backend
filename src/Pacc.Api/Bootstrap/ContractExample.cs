using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using FluentValidation;
using Microsoft.IdentityModel.Tokens;
using Microsoft.OpenApi;
using Pacc.Api.Endpoints;
using Pacc.Application.Identity.Commands;
using Pacc.Application.Planning.Queries;

namespace Pacc.Api.Bootstrap;

internal static class ContractExample
{
    private const string Scheme = "ContratoLocal";

    internal static void AddContractExample(this WebApplicationBuilder builder)
    {
        var key = builder.Configuration["PaccContractKey"] is string encoded
            ? Convert.FromBase64String(encoded) : RandomNumberGenerator.GetBytes(32);
        if (key.Length < 32)
            throw new InvalidOperationException("La clave de ensayo requiere al menos 32 bytes.");

        builder.Services.AddAuthentication().AddJwtBearer(Scheme, options =>
        {
            options.IncludeErrorDetails = false;
            options.MapInboundClaims = false;
            options.TokenValidationParameters = new TokenValidationParameters
            {
                ValidIssuer = "pacc-ensayo",
                ValidAudience = "pacc-contrato",
                ValidateIssuer = true,
                ValidateAudience = true,
                ValidateLifetime = true,
                ValidateIssuerSigningKey = true,
                IssuerSigningKey = new SymmetricSecurityKey(key),
                ValidAlgorithms = [SecurityAlgorithms.HmacSha256],
                ClockSkew = TimeSpan.Zero
            };
        });
        builder.Services.AddAuthorizationBuilder().AddPolicy(Scheme, policy =>
            policy.AddAuthenticationSchemes(Scheme).RequireAuthenticatedUser().RequireClaim("sub"));
        builder.Services.AddSingleton<IValidator<Consulta>, ValidarConsulta>();
        builder.Services.AddScoped<ConsultarEjemplo>();
        builder.Services.AddOpenApi("v1", options =>
            options.AddDocumentTransformer((doc, _, _) =>
            {
                doc.Info.Title = "PACC · API de desarrollo";
                doc.Info.Description = "Contrato de ensayo. Importes decimales en texto, dos posiciones y moneda explícita. " +
                    "Las decisiones usan revisionEsperada y un UUID por operación. Consultar la confirmación antes de reintentar.";
                doc.Servers = [];
                doc.Components ??= new();
                // El generador pierde la nulabilidad de los valores de Dictionary<string, string?>.
                if (doc.Components.Schemas?.TryGetValue("Instantanea", out var audit) == true &&
                    audit.Properties?["valores"] is OpenApiSchema values)
                    values.AdditionalProperties = new OpenApiSchema { Type = JsonSchemaType.String | JsonSchemaType.Null };
                if (doc.Components.Schemas?.TryGetValue("DatosInstitucion", out var datos) == true &&
                    datos.Properties?["moneda"] is OpenApiSchema moneda)
                {
                    moneda.Enum = [.. AdministrarInstituciones.Monedas.Select(x => JsonValue.Create(x)), null!];
                    moneda.Description = "DOP o USD en el alta. Al editar, null conserva la moneda de un ejercicio existente.";
                }
                if (doc.Components.Schemas?.TryGetValue("PreparacionEjercicio", out var preparacion) == true &&
                    preparacion.Properties?["moneda"] is OpenApiSchema divisa)
                    divisa.Enum = [.. AdministrarInstituciones.Monedas.Select(x => JsonValue.Create(x))];
                doc.Components.SecuritySchemes ??= new Dictionary<string, IOpenApiSecurityScheme>();
                doc.Components.SecuritySchemes[Scheme] = new OpenApiSecurityScheme
                {
                    Type = SecuritySchemeType.Http,
                    Scheme = "bearer",
                    BearerFormat = "JWT",
                    Description = "Solo ensayo. El servidor asocia sujeto, permiso de consulta e institución."
                };
                doc.Components.SecuritySchemes[Identidad.Scheme] = new OpenApiSecurityScheme
                {
                    Type = SecuritySchemeType.Http,
                    Scheme = "bearer",
                    BearerFormat = "JWT",
                    Description = "Access token OIDC de la SPA. La membresía se comprueba en el servidor."
                };
                foreach (var operation in doc.Paths
                    .Where(pair => pair.Key.StartsWith("/api/v1/", StringComparison.Ordinal) &&
                                   pair.Key != ContractEndpoints.Path && pair.Key != Identidad.Consulta)
                    .SelectMany(pair => pair.Value.Operations!.Values))
                {
                    operation.Security = [new OpenApiSecurityRequirement
                    {
                        [new OpenApiSecuritySchemeReference(Identidad.Scheme, doc)] = []
                    }];
                }
                EjemplosCatalogo.Aplicar(doc);
                EjemplosCabecera.Aplicar(doc);
                var archivo = doc.Paths["/api/v1/reportes/compras/exportar"].Operations![HttpMethod.Get];
                foreach (var medio in archivo.Responses!["200"].Content!.Values)
                    medio.Schema = new OpenApiSchema { Type = JsonSchemaType.String, Format = "binary" };
                foreach (var parametro in archivo.Parameters!.OfType<OpenApiParameter>())
                    if (parametro.Name is "corte" or "formato")
                        parametro.Required = true;
                var adjuntar = doc.Paths["/api/v1/expedientes/{id}/cargas/{referencia}/contenido"].Operations![HttpMethod.Put];
                var descargar = doc.Paths["/api/v1/expedientes/{id}/documentos/{documentoId}/versiones/{version}/contenido"]
                    .Operations![HttpMethod.Get];
                adjuntar.RequestBody!.Content!["application/octet-stream"].Schema =
                    new OpenApiSchema { Type = JsonSchemaType.String, Format = "binary" };
                descargar.Responses!["200"].Content!["application/octet-stream"].Schema =
                    new OpenApiSchema { Type = JsonSchemaType.String, Format = "binary" };
                var accion = doc.Paths[CabeceraEndpoints.Path + "/{id}/acciones"].Operations![HttpMethod.Post];
                accion.RequestBody!.Content!["application/json"].Example = JsonSerializer.SerializeToNode(new
                {
                    accion = "EnviarRevision",
                    revisionEsperada = 3,
                    referenciaOperacion = "d44f9758-6983-4f13-95bd-35d1aed9348d"
                });
                accion.Responses!["409"].Content!.Values.Single().Example = JsonSerializer.SerializeToNode(new
                {
                    status = 409,
                    code = "TECHO_NO_CONFIGURADO",
                    title = "Falta configurar un techo obligatorio.",
                    correlationId = "ejemplo"
                });
                var get = doc.Paths[ContractEndpoints.Path].Operations![HttpMethod.Get];
                get.Security = [new OpenApiSecurityRequirement
                {
                    [new OpenApiSecuritySchemeReference(Scheme, doc)] = []
                }];
                foreach (var parameter in get.Parameters!.OfType<OpenApiParameter>())
                    parameter.Example = parameter.Name == "id" ? "REQ-A-01" : "3";
                foreach (var (status, response) in get.Responses!)
                {
                    var media = response.Content!.Values.Single();
                    media.Example = status == "200"
                        ? JsonSerializer.SerializeToNode(new Resumen("REQ-A-01", "3", "DOP", "75.00"), JsonSerializerOptions.Web)
                        : JsonSerializer.SerializeToNode(ApiProblem.Create(int.Parse(status), "ejemplo",
                            status == "422" ? new Dictionary<string, string[]>
                            { ["id"] = ["Use el formato REQ-A-01."] } : null), JsonSerializerOptions.Web);
                }
                return Task.CompletedTask;
            }));
    }

    internal static void MapContractExample(this WebApplication app)
    {
        var route = app.MapGet(ContractEndpoints.Path, ContractEndpoints.Get)
            .WithName("ConsultarEjemplo")
            .WithSummary("Consultar un requerimiento sintético del planificador autorizado")
            .WithDescription("Ejemplo local sin escrituras. Use REQ-A-01 con revisión 3 o REQ-B-01 con revisión 1. " +
                "revisionEsperada es opcional y admite entre 1 y 18 dígitos sin ceros iniciales. " +
                "Una revisión anterior exige recargar. Un identificador ajeno se trata como inexistente.")
            .RequireAuthorization(Scheme)
            .Produces<Resumen>();
        foreach (var status in new[] { 401, 403, 404, 409, 422, 500 })
            route.Produces<ApiProblem>(status, "application/problem+json");
    }
}

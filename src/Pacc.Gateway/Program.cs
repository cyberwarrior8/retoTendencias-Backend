using System.Diagnostics;
using System.Text.Json.Nodes;
using Pacc.Gateway;
using Yarp.ReverseProxy.Forwarder;

var builder = WebApplication.CreateBuilder(args);
var routes = new Dictionary<string, string[]>
{
    ["Identity"] = ["acceso", "sesion", "instituciones", "usuarios", "roles", "organizacion"],
    ["Planning"] = ["catalogo", "presupuesto", "requerimientos", "periodos", "planes"],
    ["Purchasing"] = ["compras", "expedientes"],
    ["Reporting"] = ["avisos", "reportes", "auditoria"]
};
var backends = routes.Keys.Select(name => new Backend(name, builder.Configuration)).ToArray();
builder.Services.AddHttpForwarder();
builder.Services.AddSingleton(_ => new HttpMessageInvoker(new SocketsHttpHandler
{
    UseProxy = false,
    UseCookies = false,
    AllowAutoRedirect = false,
    ConnectTimeout = TimeSpan.FromSeconds(3),
    PooledConnectionLifetime = TimeSpan.FromMinutes(2)
}));
builder.Services.AddCors(options => options.AddDefaultPolicy(policy =>
{
    if (builder.Configuration["Oidc:Origin"] is { } origin)
        policy.WithOrigins(origin).WithHeaders("Authorization", "Content-Type", "If-Match", "X-Pacc-Entrada")
            .WithMethods("GET", "POST", "PUT", "PATCH", "DELETE");
}));

var app = builder.Build();
app.UseDirectoryCors();
app.MapGet("/health", () => Results.Ok(new { status = "alive" }));
app.MapGet("/health/ready", async (HttpContext context, HttpMessageInvoker client, CancellationToken ct) =>
{
    var probes = await Task.WhenAll(backends.Select(service => service.Probe(client, ct)));
    var failed = probes.SelectMany(list => list).Distinct().ToArray();
    return failed.Length == 0
        ? Results.Ok(new { status = "ready" })
        : Results.Json(new
        {
            status = 503,
            title = "Dependencias locales no disponibles",
            code = "DEPENDENCY_UNAVAILABLE",
            services = failed,
            correlationId = Trace(context),
            type = "https://tools.ietf.org/html/rfc9110#section-15.6.4"
        }, statusCode: 503, contentType: "application/problem+json");
});
if (app.Environment.IsDevelopment())
{
    // El host de compatibilidad también expone ejemplos y admite sesiones sin selección.
    var contract = JsonNode.Parse(File.ReadAllBytes(Path.Combine(AppContext.BaseDirectory, "openapi.v1.json")))!;
    var paths = contract["paths"]!.AsObject();
    paths.Remove("/api/v1/ejemplos/requerimientos/{id}");
    contract["components"]!["securitySchemes"]!.AsObject().Remove("ContratoLocal");
    var parameters = paths["/api/v1/sesion"]!["get"]!["parameters"]!.AsArray();
    var entry = parameters.Single(p => (string?)p?["name"] == "X-Pacc-Entrada")!;
    entry["required"] = true;
    entry["description"] = "Selección del portal, plataforma o institucion.<código>.";
    var json = contract.ToJsonString();
    app.MapGet("/openapi/v1.json", () => Results.Text(json, "application/json"));
}

foreach (var service in backends)
{
    foreach (var prefix in routes[service.Name])
    {
        app.Map("/api/v1/" + prefix + "/{**rest}", async (HttpContext http, IHttpForwarder forwarder,
            HttpMessageInvoker client) =>
        {
            var error = await forwarder.SendAsync(http, service.Address, client, ForwarderRequestConfig.Empty,
                service, http.RequestAborted);
            if (error == ForwarderError.None || http.Response.HasStarted || http.RequestAborted.IsCancellationRequested)
                return;
            http.Response.Clear();
            await Problem(http, 503, "DEPENDENCIA_NO_DISPONIBLE", "Servicio temporalmente no disponible.")
                .ExecuteAsync(http);
        });
    }
}
app.Map("/api/v1/{**rest}", (HttpContext http) => Problem(http, 404, "NO_ENCONTRADO", "No se encontró el recurso."));
app.Run();

static string Trace(HttpContext http) => Activity.Current?.TraceId.ToString() ?? http.TraceIdentifier;
static IResult Problem(HttpContext http, int status, string code, string title) =>
    Results.Json(new { status, code, title, correlationId = Trace(http), errors = (object?)null },
        statusCode: status, contentType: "application/problem+json");

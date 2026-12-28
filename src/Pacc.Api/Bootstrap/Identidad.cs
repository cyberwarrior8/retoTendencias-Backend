using System.Threading.RateLimiting;
using Microsoft.AspNetCore.Mvc;
using Npgsql;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.AspNetCore.Authorization;
using Microsoft.IdentityModel.Tokens;
using Pacc.Api.Auth;
using Pacc.Api.Endpoints;
using Pacc.Application.Identity.Commands;
using Pacc.Application.Identity.Contracts;
using Pacc.Application.Identity.Ports;
using Pacc.Infrastructure.Identity;
using Pacc.Infrastructure.Persistence;
using Pacc.Infrastructure.Persistence.Repositories;

namespace Pacc.Api.Bootstrap;

internal sealed record ConsultaAcceso(string? Institucion, Guid? Referencia = null, string? CodigoEsperado = null);
internal sealed record RecuperarSeleccion(Guid Referencia);
internal sealed record ResultadoAcceso(string? Codigo);

internal static class Identidad
{
    internal const string Consulta = "/api/v1/acceso/institucion";
    internal const string Entrada = "X-Pacc-Entrada";
    internal const string Scheme = "PaccOidc";
    internal const string Path = "/api/v1/sesion";

    internal static void AddIdentidad(this WebApplicationBuilder builder, bool administrar = true)
    {
        var options = builder.Configuration.GetSection("Oidc");
        var issuer = options["Issuer"];
        var audience = options["Audience"];
        var client = options["ClientId"];
        var origin = options["Origin"];
        var local = builder.Environment.IsDevelopment();

        if (issuer is not null && (!ValidUrl(issuer, local) ||
            string.IsNullOrWhiteSpace(audience) || string.IsNullOrWhiteSpace(client)))
            throw new InvalidOperationException("Revise Oidc__Issuer, Oidc__Audience y Oidc__ClientId.");
        if (origin is not null && (!ValidUrl(origin, local) || new Uri(origin).GetLeftPart(UriPartial.Authority) != origin))
            throw new InvalidOperationException("Oidc__Origin requiere el origen exacto de la SPA.");

        builder.Services.AddCors(cors => cors.AddDefaultPolicy(policy =>
        {
            if (origin is not null)
                policy.WithOrigins(origin).WithHeaders("Authorization", "Content-Type", "If-Match", Entrada)
                    .WithMethods("GET", "POST", "PUT", "PATCH", "DELETE");
        }));
        builder.Services.AddAuthentication().AddJwtBearer(Scheme, jwt =>
        {
            jwt.IncludeErrorDetails = false;
            jwt.MapInboundClaims = false;
            jwt.SaveToken = false;
            if (issuer is null)
            {
                // Sin proveedor las rutas protegidas quedan cerradas. Salud permanece disponible.
                jwt.Events.OnMessageReceived = ctx =>
                {
                    ctx.NoResult();
                    return Task.CompletedTask;
                };
                return;
            }

            jwt.Authority = issuer;
            jwt.RequireHttpsMetadata = !issuer.StartsWith("http://", StringComparison.OrdinalIgnoreCase);
            jwt.TokenValidationParameters = new TokenValidationParameters
            {
                ValidateIssuer = true,
                ValidIssuer = issuer,
                ValidateAudience = true,
                ValidAudience = audience,
                IgnoreTrailingSlashWhenValidatingAudience = false,
                ValidateIssuerSigningKey = true,
                RequireSignedTokens = true,
                ValidAlgorithms = [SecurityAlgorithms.RsaSha256],
                ValidateLifetime = true,
                RequireExpirationTime = true,
                ClockSkew = TimeSpan.Zero
            };
            jwt.Events.OnTokenValidated = ctx =>
            {
                var user = ctx.Principal!;
                if (user.FindFirst("iss")?.Value != issuer ||
                    user.FindFirst("azp")?.Value != client ||
                    user.FindFirst("typ")?.Value != "Bearer" || user.IdSesion() is null ||
                    string.IsNullOrWhiteSpace(user.FindFirst("sub")?.Value))
                    ctx.Fail("Token de acceso incompatible.");
                return Task.CompletedTask;
            };
        });
        builder.Services.AddScoped<Cierres>();
        builder.Services.AddScoped<AccesoInstitucional>();
        builder.Services.AddSingleton<SeleccionesAcceso>();
        builder.Services.AddRateLimiter(options =>
        {
            options.RejectionStatusCode = 429;
            options.AddPolicy("directorio", http => RateLimitPartition.GetFixedWindowLimiter(
                http.Connection.RemoteIpAddress?.ToString() ?? "local",
                _ => new FixedWindowRateLimiterOptions { PermitLimit = 60, Window = TimeSpan.FromMinutes(1) }));
        });
        builder.Services.AddSingleton(new MembresiasJson(options["MembershipsPath"], issuer));
        builder.Services.AddScoped<IMembresias, Membresias>();
        if (administrar)
        {
            builder.Services.AddScoped(sp =>
                new Usuarios(sp.GetRequiredService<BaseInstitucional>(), issuer ?? ""));
            builder.Services.AddScoped<IUsuarios>(sp => sp.GetRequiredService<Usuarios>());
            builder.Services.AddScoped<IRoles>(sp => sp.GetRequiredService<Usuarios>());
            builder.Services.AddScoped<AdministrarRoles>();
            builder.Services.AddScoped<AdministrarUsuarios>();
            builder.Services.AddSingleton<ClavesTemporales>();
            builder.Services.AddScoped<PrimerAdministrador>();
            builder.Services.AddScoped<IAltaAdministrador>(sp => new AltaAdministrador(
                sp.GetRequiredService<BaseInstitucional>(), sp.GetRequiredService<MembresiasJson>(), issuer ?? "",
                sp.GetRequiredService<IProveedorIdentidad>()));
            builder.Services.AddHttpClient("usuarios-idp").RemoveAllLoggers()
                .ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false });
            builder.Services.AddScoped(sp =>
                new KeycloakUsuarios(sp.GetRequiredService<IHttpClientFactory>().CreateClient("usuarios-idp"),
                    issuer ?? "", options["UsersSecret"], local));
            builder.Services.AddScoped<IProveedorIdentidad>(sp => sp.GetRequiredService<KeycloakUsuarios>());
        }
        builder.Services.AddScoped<IAuthorizationHandler, VerificarSesion>();
        builder.Services.AddAuthorizationBuilder().SetDefaultPolicy(
            new AuthorizationPolicyBuilder(Scheme).RequireAuthenticatedUser()
                .AddRequirements(new RequiereSesion()).Build());
    }

    private static bool ValidUrl(string url, bool local) =>
        Uri.TryCreate(url, UriKind.Absolute, out var uri) && uri.UserInfo == "" &&
        uri.Query == "" && uri.Fragment == "" &&
        (uri.Scheme == Uri.UriSchemeHttps || local && uri.IsLoopback && uri.Scheme == Uri.UriSchemeHttp);

    internal static void MapSesion(this WebApplication app)
    {
        app.UseRateLimiter();
        app.MapPost(Consulta, async Task<IResult> (ConsultaAcceso datos, AccesoInstitucional acceso, SeleccionesAcceso selecciones,
            HttpContext http, CancellationToken ct) =>
        {
            http.Response.Headers.CacheControl = "no-store";
            var criterio = datos.Institucion?.Trim();
            if (string.IsNullOrEmpty(criterio) || criterio.Length > 200 || criterio.Any(char.IsControl) ||
                datos.Referencia == Guid.Empty || datos.Referencia.HasValue != (datos.CodigoEsperado is not null))
                return ApiProblem.Result(http, 400);
            try
            {
                var codigo = await acceso.ResolverAsync(criterio, ct);
                if (datos.Referencia is { } id)
                {
                    if (codigo is null || codigo != datos.CodigoEsperado)
                        return Results.Ok(new ResultadoAcceso(null));
                    if (!selecciones.Guardar(id, codigo)) return ApiProblem.Result(http, 503);
                }
                return Results.Ok(new ResultadoAcceso(codigo));
            }
            catch (NpgsqlException) { return ApiProblem.Result(http, 503); }
        }).AllowAnonymous().RequireRateLimiting("directorio").WithName("ResolverInstitucion")
          .WithSummary("Resolver un código o nombre exacto de institución activa")
          .Produces<ResultadoAcceso>().Produces<ApiProblem>(400).Produces(429).Produces<ApiProblem>(503);

        app.MapPost("/api/v1/acceso/seleccion", async Task<IResult> (RecuperarSeleccion datos,
            SeleccionesAcceso selecciones, AccesoInstitucional acceso, HttpContext http, CancellationToken ct) =>
        {
            http.Response.Headers.CacheControl = "no-store";
            var actor = http.Sesion();
            var codigo = selecciones.Leer(datos.Referencia);
            try
            {
                if (codigo is null || actor.EsPlataforma() || !await acceso.CoincideAsync(actor.TenantId, codigo, ct))
                    return ApiProblem.Result(http, 403);
                return Results.Ok(new ResultadoAcceso(codigo));
            }
            catch (NpgsqlException) { return ApiProblem.Result(http, 503); }
        }).RequireAuthorization().WithName("RecuperarSeleccion")
          .WithSummary("Comprobar la selección temporal contra la membresía autenticada")
          .Produces<ResultadoAcceso>().Produces<ApiProblem>(401).Produces<ApiProblem>(403).Produces<ApiProblem>(503);

        // Única excepción a la comprobación de membresía. Tras bloquear el acceso,
        // el mismo JWT firmado y vigente permite reintentar solo su propio cierre.
        app.MapPost(Path + "/cerrar", async Task<IResult> (HttpContext http, Cierres cierres,
            KeycloakUsuarios proveedor, CancellationToken ct) =>
        {
            http.Response.Headers.CacheControl = "no-store";
            if (http.Request.QueryString.HasValue || http.Request.ContentLength is > 0 ||
                http.Request.Headers.ContainsKey("Transfer-Encoding"))
                return ApiProblem.Result(http, 400);
            var sid = http.User.IdSesion()!;
            await cierres.BloquearAsync(http.User.FindFirst("iss")!.Value, sid, ct);
            return await proveedor.CerrarSesionAsync(sid, http.User.FindFirst("sub")!.Value, ct)
                ? Results.NoContent() : ApiProblem.Result(http, 503);
        }).RequireAuthorization(policy => policy.AddAuthenticationSchemes(Scheme).RequireAuthenticatedUser())
          .WithName("CerrarSesion")
          .WithSummary("Cerrar únicamente la sesión actual y bloquear su acceso a los servicios")
          .Produces(204).Produces<ApiProblem>(400).Produces<ApiProblem>(401).Produces<ApiProblem>(503);

        var requiereEntrada = app.Configuration["GatewayKey"] is not null;
        app.MapGet(Path, async Task<IResult> (HttpContext http, AccesoInstitucional acceso,
            [FromHeader(Name = Entrada)] string? entrada, CancellationToken ct) =>
        {
            http.Response.Headers.CacheControl = "no-store";
            var actor = http.Sesion();
            if (requiereEntrada || entrada is not null)
            {
                const string prefijo = "institucion.";
                try
                {
                    var permitido = actor.EsPlataforma() ? entrada == "plataforma"
                        : entrada is { Length: <= 212 } && entrada.StartsWith(prefijo, StringComparison.Ordinal)
                            && await acceso.CoincideAsync(actor.TenantId, entrada[prefijo.Length..], ct);
                    if (!permitido) return ApiProblem.Result(http, 403);
                }
                catch (NpgsqlException) { return ApiProblem.Result(http, 503); }
            }
            return Results.Ok(actor);
        }).RequireAuthorization()
          .WithName("ConsultarSesion")
          .WithSummary("Consultar la membresía y los permisos efectivos de la sesión")
          .Produces<SesionAutorizada>()
          .Produces<ApiProblem>(401, "application/problem+json")
          .Produces<ApiProblem>(403, "application/problem+json")
          .Produces<ApiProblem>(503, "application/problem+json");
    }
}

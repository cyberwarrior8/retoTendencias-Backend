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

internal static class Identidad
{
    internal const string Scheme = "PaccOidc";
    internal const string Path = "/api/v1/sesion";

    internal static void AddIdentidad(this WebApplicationBuilder builder)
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
                policy.WithOrigins(origin).WithHeaders("Authorization", "Content-Type", "If-Match")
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
                    user.FindFirst("typ")?.Value != "Bearer" ||
                    string.IsNullOrWhiteSpace(user.FindFirst("sub")?.Value))
                    ctx.Fail("Token de acceso incompatible.");
                return Task.CompletedTask;
            };
        });
        builder.Services.AddSingleton(new MembresiasJson(options["MembershipsPath"]));
        builder.Services.AddScoped<IMembresias, Membresias>();
        builder.Services.AddScoped(sp =>
            new Usuarios(sp.GetRequiredService<BaseInstitucional>(), issuer ?? ""));
        builder.Services.AddScoped<IUsuarios>(sp => sp.GetRequiredService<Usuarios>());
        builder.Services.AddScoped<IRoles>(sp => sp.GetRequiredService<Usuarios>());
        builder.Services.AddScoped<AdministrarRoles>();
        builder.Services.AddScoped<AdministrarUsuarios>();
        builder.Services.AddHttpClient("usuarios-idp").RemoveAllLoggers()
            .ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false });
        builder.Services.AddScoped<IProveedorIdentidad>(sp =>
            new KeycloakUsuarios(sp.GetRequiredService<IHttpClientFactory>().CreateClient("usuarios-idp"),
                issuer ?? "", options["UsersSecret"], local));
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
        app.MapGet(Path, (HttpContext http) =>
        {
            http.Response.Headers.CacheControl = "no-store";
            return Results.Ok(http.Sesion());
        }).RequireAuthorization()
          .WithName("ConsultarSesion")
          .WithSummary("Consultar la membresía y los permisos efectivos de la sesión")
          .Produces<SesionAutorizada>()
          .Produces<ApiProblem>(401, "application/problem+json")
          .Produces<ApiProblem>(403, "application/problem+json")
          .Produces<ApiProblem>(503, "application/problem+json");
    }
}

namespace Microsoft.AspNetCore.Builder;

internal static class DirectoryCors
{
    // Solo el directorio público acepta consultas desde la pantalla del proveedor.
    public static void UseDirectoryCors(this WebApplication app)
    {
        if (!Uri.TryCreate(app.Configuration["Oidc:Issuer"], UriKind.Absolute, out var issuer))
        {
            app.UseCors();
            return;
        }
        var origin = issuer.GetLeftPart(UriPartial.Authority);
        bool FromTheme(HttpContext context) =>
            context.Request.Path == "/api/v1/acceso/institucion" &&
            string.Equals(context.Request.Headers.Origin, origin, StringComparison.Ordinal);
        app.UseWhen(FromTheme, branch => branch.UseCors(policy =>
            policy.WithOrigins(origin).WithMethods("POST").WithHeaders("Content-Type")));
        app.UseWhen(context => !FromTheme(context), branch => branch.UseCors());
    }
}

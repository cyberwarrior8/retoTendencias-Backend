using Pacc.Api.Bootstrap;
using Pacc.Api.Endpoints;

var builder = WebApplication.CreateBuilder(args);
builder.AddLocalHealth();
if (builder.Environment.IsDevelopment())
    builder.AddContractExample();

var app = builder.Build();
app.MapLocalHealth();
if (app.Environment.IsDevelopment())
{
    app.UseContractErrors();
    app.UseAuthentication();
    app.UseAuthorization();
    app.MapOpenApi();
    app.MapContractExample();
}
app.Run();

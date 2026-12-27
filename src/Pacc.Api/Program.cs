using Pacc.Api.Bootstrap;
using Pacc.Api.Endpoints;

var builder = WebApplication.CreateBuilder(args);
builder.AddLocalHealth();
builder.AddPersistencia();
builder.AddArchivos();
builder.AddAvisos();
builder.AddIdentidad();
if (builder.Environment.IsDevelopment())
    builder.AddContractExample();

var app = builder.Build();
app.UseContractErrors();
app.UseDirectoryCors();
app.UseAuthentication();
app.UseAuthorization();
app.MapLocalHealth();
app.MapSesion();
app.MapInstituciones();
app.MapUsuarios();
app.MapOrganizacion();
app.MapPeriodos();
app.MapConsolidaciones();
app.MapVersiones();
app.MapCabeceras();
app.MapTransiciones();
app.MapAvisos();
app.MapCatalogo();
app.MapPresupuesto();
app.MapAuditoria();
app.MapCompras();
app.MapReportes();
app.MapDocumentos();
if (app.Environment.IsDevelopment())
{
    app.MapDgcp();
    app.MapOpenApi();
    app.MapContractExample();
}
app.Run();

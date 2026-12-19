using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;
using Pacc.Application.Interoperability.Contracts;
using Pacc.Application.Planning.Contracts;

namespace Pacc.Infrastructure.Integrations.Dgcp;

// Formato académico local. Cada origen de un grupo aporta una fila para un trimestre.
internal sealed class PlantillaDgcp(VersionPlan plan, int anio, Guid publicacion, DateTimeOffset publicado)
{
    private const int MaximoBytes = 20_000_000;
    private const string Cantidad = @"\A[0-9]{1,14}(\.[0-9]{1,4})?\z";
    private const string Precio = @"\A[0-9]{1,16}(\.[0-9]{1,2})?\z";
    private const string Importe = @"\A[0-9]{1,16}\.[0-9]{2}\z";
    private const string Formato = "PACC-DGCP-ENSAYO-V1";
    private static readonly CultureInfo Invariante = CultureInfo.InvariantCulture;
    private static string Id(long valor) => valor.ToString(Invariante);
    private static string Utc(DateTimeOffset valor) => valor.UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss.ffffff'Z'", Invariante);

    private object Cabecera() => new
    {
        formato = Formato,
        simulacion = true,
        tenantId = Id(plan.TenantId),
        ejercicioId = Id(plan.EjercicioId),
        anio,
        periodoId = Id(plan.PeriodoId),
        versionId = Id(plan.VersionId),
        revisionPublicacion = 3,
        referenciaPublicacion = publicacion,
        publicado = Utc(publicado),
        corte = Utc(plan.Corte),
        criterios = plan.Criterios,
        moneda = plan.Moneda,
        total = plan.Total
    };

    private static object Fila(GrupoPlan grupo, OrigenPlan origen) => new
    {
        grupoId = Id(grupo.GrupoId),
        departamentoId = Id(grupo.DepartamentoId),
        rubro = grupo.Rubro,
        codigoUnspsc = grupo.CodigoUnspsc,
        codigoAuxiliar = grupo.CodigoAuxiliar,
        codigoUnidad = grupo.CodigoUnidad,
        requerimientoId = origen.RequerimientoId,
        revision = Id(origen.Revision),
        lineaId = origen.LineaId,
        codigoInsumo = origen.CodigoInsumo,
        revisionInsumo = Id(origen.RevisionInsumo),
        proyectoId = origen.ProyectoId?.ToString(Invariante),
        fuenteId = origen.FuenteId?.ToString(Invariante),
        trimestre = origen.Trimestre,
        cantidad = origen.Cantidad,
        precioUnitario = origen.PrecioUnitario,
        importe = origen.Importe
    };

    internal (byte[]? Archivo, int Filas, DiagnosticoDgcp? Error) Generar(string formato)
    {
        if (formato != Formato)
            return (null, 0, new("FORMATO_INCOMPATIBLE", "cabecera.formato"));
        using var buffer = new MemoryStream();
        using (var writer = new Utf8JsonWriter(buffer))
        {
            writer.WriteStartObject();
            writer.WritePropertyName("cabecera");
            JsonSerializer.Serialize(writer, Cabecera());
            writer.WriteStartArray("origenes");
            foreach (var grupo in plan.Grupos)
            {
                foreach (var origen in grupo.Origenes)
                {
                    JsonSerializer.Serialize(writer, Fila(grupo, origen));
                    if (writer.BytesCommitted + writer.BytesPending + 2 > MaximoBytes)
                        return (null, 0, new("LIMITE_BYTES", "archivo"));
                }
            }
            writer.WriteEndArray();
            writer.WriteEndObject();
        }
        var archivo = buffer.ToArray();
        using var lectura = JsonDocument.Parse(archivo);
        var fallo = Validar(lectura.RootElement);
        if (fallo is not null)
            return (null, 0, fallo);
        return (archivo, lectura.RootElement.GetProperty("origenes").GetArrayLength(), null);
    }

    private static bool Decimal(string valor, string patron, out decimal numero)
    {
        numero = 0;
        return Regex.IsMatch(valor, patron) && decimal.TryParse(valor, NumberStyles.AllowDecimalPoint, Invariante, out numero);
    }

    // Cada columna se comprueba contra la revisión sellada. Rechazar campos extra o repetidos,
    // incluso si el último valor coincidiera con el esperado.
    private static DiagnosticoDgcp? Cotejar(JsonElement dato, object modelo, string ruta)
    {
        if (dato.ValueKind != JsonValueKind.Object)
            return new("TIPO_INVALIDO", ruta);
        var original = JsonSerializer.SerializeToElement(modelo);
        foreach (var campo in original.EnumerateObject())
        {
            var clave = ruta + "." + campo.Name;
            if (!dato.TryGetProperty(campo.Name, out var valor) ||
                (valor.ValueKind == JsonValueKind.Null && campo.Name is not ("proyectoId" or "fuenteId")) ||
                (valor.ValueKind == JsonValueKind.String && string.IsNullOrWhiteSpace(valor.GetString())))
                return new("CAMPO_REQUERIDO", clave);
            if (valor.ValueKind != campo.Value.ValueKind)
                return new("TIPO_INVALIDO", clave);
            if (!JsonElement.DeepEquals(valor, campo.Value))
                return new(campo.Name == "formato" ? "FORMATO_INCOMPATIBLE" : "DATO_DISCREPANTE", clave);
        }
        return original.GetPropertyCount() == dato.GetPropertyCount() ? null : new("COLUMNAS_INVALIDAS", ruta);
    }

    internal DiagnosticoDgcp? Validar(JsonElement archivo)
    {
        if (archivo.ValueKind != JsonValueKind.Object || archivo.GetPropertyCount() != 2 ||
            !archivo.TryGetProperty("cabecera", out var cabecera) ||
            !archivo.TryGetProperty("origenes", out var filas) || filas.ValueKind != JsonValueKind.Array)
            return new("ESTRUCTURA_INVALIDA", "archivo");
        if (Cotejar(cabecera, Cabecera(), "cabecera") is { } error)
            return error;
        if (filas.GetArrayLength() == 0 || filas.GetArrayLength() != plan.Grupos.Sum(g => g.Origenes.Length))
            return new("FILAS_INVALIDAS", "origenes");

        var vistos = new HashSet<(string, Guid, int)>();
        decimal suma = 0;
        var contenidos = filas.EnumerateArray();
        var n = 0;
        foreach (var grupo in plan.Grupos)
        {
            decimal subtotal = 0;
            foreach (var origen in grupo.Origenes)
            {
                var ruta = $"origenes[{n++}]";
                contenidos.MoveNext();
                var fila = contenidos.Current;
                if (Cotejar(fila, Fila(grupo, origen), ruta) is { } fallo)
                    return fallo;
                if (origen.Trimestre != grupo.Trimestre || grupo.Trimestre is < 1 or > 4 || grupo.Moneda != plan.Moneda ||
                    !vistos.Add((origen.RequerimientoId, origen.LineaId, origen.Trimestre)))
                    return new("ORIGEN_INVALIDO", ruta);
                if (!Decimal(origen.Cantidad, Cantidad, out var cantidad) || cantidad <= 0 ||
                    !Decimal(origen.PrecioUnitario, Precio, out var precio) || precio <= 0 ||
                    !Decimal(origen.Importe, Importe, out var importe) ||
                    decimal.Round(cantidad * precio, 2, MidpointRounding.AwayFromZero) != importe)
                    return new("IMPORTE_INVALIDO", ruta + ".importe");
                subtotal += importe;
            }
            if (!Decimal(grupo.Importe, Importe, out var importeGrupo) || subtotal != importeGrupo)
                return new("SUBTOTAL_INVALIDO", "origenes");
            suma += subtotal;
        }
        return Decimal(plan.Total, Importe, out var total) && suma == total ? null : new("TOTAL_INVALIDO", "cabecera.total");
    }
}

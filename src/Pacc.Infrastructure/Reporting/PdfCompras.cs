using System.Text;
using Pacc.Application;
using Pacc.Application.Reporting.Contracts;
using PdfSharp;
using PdfSharp.Drawing;
using PdfSharp.Fonts;
using PdfSharp.Pdf;

namespace Pacc.Infrastructure.Reporting;

internal static class PdfCompras
{
    private static readonly object Inicio = new();
    private sealed class Fuente(byte[] contenido) : IFontResolver
    {
        public byte[] GetFont(string faceName) => contenido;
        public FontResolverInfo ResolveTypeface(string familyName, bool isBold, bool isItalic) => new("Pacc");
    }

    private static void Inicializar(string? fuente)
    {
        lock (Inicio)
        {
            if (GlobalFontSettings.FontResolver is not null)
                return;
            var ruta = fuente ?? (OperatingSystem.IsWindows()
                ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Fonts), "arial.ttf")
                : "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf");
            try
            {
                GlobalFontSettings.FontResolver = new Fuente(File.ReadAllBytes(ruta));
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
            {
                throw new FalloOperacion(503, "FUENTE_PDF_NO_DISPONIBLE");
            }
        }
    }

    internal static byte[] Escribir(ReporteCompras datos, (string, string)[] contexto, string? fuente, CancellationToken ct)
    {
        Inicializar(fuente);
        using var documento = new PdfDocument();
        using var recurso = typeof(PdfCompras).Assembly.GetManifestResourceStream("Pacc.Marca.09.v2.png")
            ?? throw new InvalidOperationException("Falta el recurso de marca de PACC.");
        using var marca = XImage.FromStream(recurso);
        documento.Info.Title = "Compras por etapa";
        XFont Letra(double tamano) => new("Pacc", tamano, XFontStyleEx.Regular, new XPdfFontOptions(PdfFontEncoding.Unicode));
        var titulo = Letra(18);
        var normal = Letra(10);
        var detalle = Letra(9);
        var azul = new XSolidBrush(XColor.FromArgb(23, 54, 88));
        var verde = new XSolidBrush(XColor.FromArgb(8, 108, 103));
        var fondo = new XSolidBrush(XColor.FromArgb(234, 245, 244));
        var gris = new XSolidBrush(XColor.FromArgb(64, 82, 103));
        XGraphics lienzo = null!;
        double y = 0;
        const int ancho = 762;

        IEnumerable<string> Lineas(string texto, XFont letra)
        {
            var actual = new StringBuilder();
            double usado = 0;
            foreach (var rune in texto.EnumerateRunes())
            {
                var c = Rune.IsControl(rune) ? " " : rune.ToString();
                var avance = lienzo.MeasureString(c, letra).Width;
                if (usado + avance > ancho)
                {
                    yield return actual.ToString();
                    actual.Clear();
                    usado = 0;
                }
                actual.Append(c);
                usado += avance;
            }
            if (actual.Length > 0)
                yield return actual.ToString();
        }

        string[] Agrupar(IEnumerable<(string, string)> campos, int limite)
        {
            var filas = new List<string>();
            var actual = "";
            foreach (var (nombre, valor) in campos)
            {
                var grupo = $"{nombre} {valor.ConGuion()}";
                var siguiente = actual.Length == 0 ? grupo : actual + "      " + grupo;
                if (actual.Length > 0 && lienzo.MeasureString(siguiente, normal).Width > limite)
                {
                    filas.Add(actual);
                    actual = grupo;
                }
                else
                    actual = siguiente;
            }
            if (actual.Length > 0)
                filas.Add(actual);
            return filas.ToArray();
        }

        void NuevaPagina()
        {
            lienzo?.Dispose();
            var pagina = documento.AddPage();
            pagina.Size = PageSize.A4;
            pagina.Orientation = PageOrientation.Landscape;
            lienzo = XGraphics.FromPdfPage(pagina);
            var resumen = Agrupar(contexto.Take(5), 720);
            var alto = 62 + Math.Max(0, resumen.Length - 1) * 14;
            lienzo.DrawRectangle(azul, 0, 0, pagina.Width.Point, alto);
            lienzo.DrawRoundedRectangle(XBrushes.White, 32, 11, 40, 40, 14, 14);
            lienzo.DrawImage(marca, 32, 11, 40, 40);
            lienzo.DrawString("PACC    Compras por etapa", titulo, XBrushes.White, 86, 28);
            for (var i = 0; i < resumen.Length; i++)
                lienzo.DrawString(resumen[i], normal, XBrushes.White, 87, 48 + i * 14);
            y = alto + 17;
            var alcance = string.Join("      ", contexto.Skip(5).Take(5).Select(d => $"{d.Item1} {d.Item2.ConGuion()}"));
            foreach (var linea in Lineas(alcance, detalle))
            {
                lienzo.DrawString(linea, detalle, gris, 33, y);
                y += 13;
            }
            var totales = Agrupar(contexto.Skip(10), ancho);
            var altoTotales = 24 + Math.Max(0, totales.Length - 1) * 14;
            lienzo.DrawRectangle(verde, 32, y - 5, 778, altoTotales);
            for (var i = 0; i < totales.Length; i++)
                lienzo.DrawString(totales[i], normal, XBrushes.White, 40, y + 11 + i * 14);
            y += altoTotales + 2;
            lienzo.DrawString("Importes por etapa en " + datos.Periodo.Moneda + "      No sumar etapas entre sí.",
                detalle, gris, 32, 574);
            lienzo.DrawString($"Página {documento.PageCount}", detalle, verde, 740, 574);
        }

        try
        {
            NuevaPagina();
            if (datos.Filas.Length == 0)
                lienzo.DrawString("Sin movimientos", normal, gris, 40, y + 25);
            int indice = 0;
            foreach (var fila in datos.Filas)
            {
                ct.ThrowIfCancellationRequested();
                var v = ArchivoCompras.Valores(fila, datos.Periodo.Moneda);
                var principal = $"{v[1]}      {v[2].ToUpperInvariant()}   {v[3]}      {v[17]} {v[18]}      Registro {v[0]}      Origen {v[4].ConGuion()}";
                var relacion = $"Solicitud {v[5]}    Expediente {v[6]}    Versión {v[7]}    Grupo {v[8]}      Departamento {v[9]}   {v[10]}      T{v[11]}    Proyectos {v[12].ConGuion()}";
                var clasificacion = $"Proveedor {v[13].ConGuion()}      Partida {v[14].ConGuion()}      Auxiliar {v[15]}      Rubro {v[16]}";
                var lineas = Lineas(principal, normal).Select(t => (t, normal, azul))
                    .Concat(Lineas(relacion, detalle).Select(t => (t, detalle, gris)))
                    .Concat(Lineas(clasificacion, detalle).Select(t => (t, detalle, gris))).ToList();
                if (y + 10 + lineas.Count * 13 > 558 && y > 160)
                    NuevaPagina();
                var relleno = indice++ % 2 == 0 ? fondo : XBrushes.White;
                for (int i = 0; i < lineas.Count; i++)
                {
                    if (y + 23 > 558)
                        NuevaPagina();
                    var (texto, letra, tinta) = lineas[i];
                    var alto = 13 + (i == 0 ? 5 : 0) + (i == lineas.Count - 1 ? 5 : 0);
                    lienzo.DrawRectangle(relleno, 32, y, 778, alto);
                    lienzo.DrawString(texto, letra, tinta, 40, y + (i == 0 ? 15 : 10));
                    y += alto;
                }
            }
        }
        finally
        {
            lienzo?.Dispose();
        }
        using var buffer = new MemoryStream();
        documento.Save(buffer, false);
        return buffer.ToArray();
    }

    private static string ConGuion(this string valor) => valor.Length == 0 ? "—" : valor;
}

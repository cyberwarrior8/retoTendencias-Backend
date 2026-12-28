"""BE-09-04 · RF-012 y AC-05. Conciliar cuatro descargas con el reporte autorizado."""
import codecs
import csv
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
import unittest
from urllib.parse import urlencode
from urllib.request import Request
from xml.etree import ElementTree
from zipfile import ZipFile

from escenario_aprobacion import A
from escenario_compras import COMPRAS
from escenario_consolidacion import SIMPLE
from escenario_ejecucion import documento
from escenario_operacional import COMPRAS_REPORTE, EscenarioOperacional
from escenario_reportes import AUDITOR, AUTORIDAD, AUTORIDAD_B, CONSULTOR
from test_envio import CONTEXT
from test_oidc import dev
from test_operacional import COMBINADO, DEPTO_11, TOTAL, totales
from pypdf import PdfReader

RUTA = COMPRAS_REPORTE + "/exportar"
PLANTILLA = "DIGECOG-DEMO-1"
TIPOS = {"csv": "text/csv", "digecog": "text/csv", "pdf": "application/pdf",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
CABECERA = ["Registro", "Fecha", "Tipo", "Número", "Origen", "Solicitud", "Expediente", "Versión", "Grupo",
            "Departamento", "Nombre", "Trimestre", "Proyectos", "Proveedor", "Partida", "Auxiliar", "Rubro",
            "Importe", "Moneda"]
ETAPAS = {"Orden": "orden", "Contrato": "contrato", "Recepción": "recepcion", "Factura": "factura", "Pago": "pago"}


def fila(r, moneda):
    proyectos = " ".join(str(p["proyectoId"]) for p in r["proyectos"])
    campos = [r["registroId"], r["fecha"], r["tipo"], r["numero"], r["origenId"], r["solicitudId"],
              r["expedienteId"], r["versionId"], r["grupoId"], r["departamentoId"], r["departamento"],
              r["trimestre"], proyectos, r["proveedor"], r["partida"], r["codigoAuxiliar"], r["rubro"],
              r["importe"], moneda]
    return ["" if x is None else str(x) for x in campos]


def literal(valor):
    return "'" + valor if valor.lstrip("\ufeff").startswith(("=", "+", "-", "@", "'", "＝")) else valor


def leer_libro(case, contenido):
    """Leer celdas por coordenada, incluso si el escritor omite las vacías."""
    with ZipFile(BytesIO(contenido)) as libro:
        def xml(ruta):
            return ElementTree.fromstring(libro.read("xl/" + ruta))

        hojas = xml("workbook.xml").findall(".//{*}sheet")
        case.assertEqual([h.get("name") for h in hojas], ["Contexto", "Compras"])
        textos = []
        if "xl/sharedStrings.xml" in libro.namelist():
            textos = ["".join(s.itertext()) for s in xml("sharedStrings.xml")]

        def hoja(indice, ancho):
            doc = xml(f"worksheets/sheet{indice}.xml")
            case.assertIsNone(doc.find(".//{*}f"), "Una celda contiene una fórmula")
            filas = []
            for row in doc.findall(".//{*}row"):
                valores = [""] * ancho
                for cell in row.findall("{*}c"):
                    ref = cell.get("r")
                    case.assertRegex(ref, r"^[A-Z]\d+$")
                    columna = ord(ref[0]) - ord("A")
                    tipo = cell.get("t")
                    valor = cell.findtext("{*}v", "")
                    if tipo == "s":
                        valor = textos[int(valor)]
                    elif tipo == "inlineStr":
                        valor = "".join(cell.itertext())
                    elif valor:
                        case.fail(f"La celda {ref} debe contener texto")
                    valores[columna] = valor
                filas.append(valores)
            return filas

        return hoja(1, 2), hoja(2, len(CABECERA))


class Exportaciones(EscenarioOperacional):
    def test_exportaciones(self):
        self.ejecutar("038_operacional", self.verificar)

    def test_pdf_importes_extensos(self):
        self.ejecutar("038_operacional", self.importes_extensos)

    def importes_extensos(self, db):
        # Aumentar los cinco techos de la muestra antes de tramitar la compra por la API.
        importe = "1234567890123456.78"
        for filtro in ("nivel='INSTITUCIONAL'", "nivel='DEPARTAMENTAL' AND departamento_id=11",
                       "nivel='PROYECTO' AND fuente_id IS NULL", "nivel='PARTICIPACION' AND departamento_id=11",
                       "nivel='PROYECTO' AND fuente_id IS NOT NULL"):
            db.sql(CONTEXT + f"""
                UPDATE pacc.techo SET monto=monto+{importe},revision=revision+1
                WHERE tenant_id=101 AND ejercicio_id={self.draft['ejercicioId']}
                    AND (proyecto_id IS NULL OR proyecto_id={self.proyecto_11}) AND {filtro}""")
        self.aprobar_presupuesto(self.aprobar_area(11, SIMPLE | {"precioUnitario": importe}))
        version = self.consolidar(self.nueva())["version"]
        self.perfil(AUTORIDAD, "autoridad")
        self.publicar_version(version["versionId"])
        cab = self.solicitud(self.oficina(self.lineas()))
        origen = None
        for etapa, numero in zip(ETAPAS.values(), ("OC-1", "CT-1", "REC-1", "FAC-1", "P-1")):
            cantidad = None if etapa in ("factura", "pago") else "1"
            origen = self.registrar(cab, documento(cab, etapa, numero, importe, cantidad, origen))["registroId"]
        reporte = self.compras()
        self.assertEqual(reporte["totales"], dict.fromkeys(ETAPAS.values(), importe))
        contenido = self.descargar(AUTORIDAD, "pdf", {"periodoId": self.periodo_a, "corte": reporte["corte"]})
        self.pdf(contenido, reporte)
        # El texto extraído también contiene lo que cae fuera de la página. Exigir filas distintas.
        lineas = PdfReader(BytesIO(contenido)).pages[0].extract_text().splitlines()
        posiciones = [next(n for n, linea in enumerate(lineas) if f"{etiqueta} {importe}" in linea)
                      for etiqueta in ETAPAS]
        self.assertLess(posiciones[0], posiciones[-1])

    def descargar(self, actor, formato, filtros):
        url = RUTA + "?" + urlencode(filtros | {"formato": formato})
        req = Request(self.base + url, headers={"Authorization": "Bearer " + self.tokens[actor]})
        with dev.HTTP.open(req, timeout=30) as respuesta:
            self.assertEqual(respuesta.status, 200)
            self.assertEqual(respuesta.headers.get_content_type(), TIPOS[formato])
            self.assertIn("attachment", respuesta.headers["Content-Disposition"])
            self.assertIn("no-store", respuesta.headers["Cache-Control"])
            self.assertEqual(respuesta.headers["X-Content-Type-Options"], "nosniff")
            return respuesta.read()

    def verificar(self, db):
        self.muestra(db)
        primera = self.compras(limite=2)
        corte = primera["corte"]
        self.assertEqual((len(primera["filas"]), primera["totalFilas"], primera["totales"]), (2, 18, TOTAL))
        self.rechazos(corte)

        # Altas posteriores de fechas anteriores a algunos pagos. El corte no debe desplazarse.
        cab = self.solicitud(self.oficina(self.lineas(), 11, 2))
        for n, proveedor in enumerate(("+Tienda", "-Tienda", "'Tienda", "\ufeff+Tienda", "＝Tienda"), 1):
            self.registrar(cab, documento(cab, "orden", f"OC-T{n}", "0.01", "0.01", proveedor=proveedor))
        self.conciliar(AUTORIDAD, 18, TOTAL, corte=corte, muestra=True)
        self.conciliar(AUDITOR, 6, COMBINADO, corte=corte, **self.combinacion())
        self.conciliar(CONSULTOR, 13, DEPTO_11, corte=corte)
        self.conciliar(AUTORIDAD_B, 4, totales("2.50", "0.00", "2.50", "2.50", "2.50"), periodoId=self.periodo_b)
        self.conciliar(AUTORIDAD, 0, totales(), periodoId=self.periodo_usd, moneda="USD")
        self.conciliar(AUTORIDAD, 23, TOTAL | {"orden": "27.59"})
        self.perfil(CONSULTOR, "planificador")
        self.request(CONSULTOR, 403, RUTA + "?" + urlencode(
            {"periodoId": self.periodo_a, "formato": "csv", "corte": corte}))

    def rechazos(self, corte):
        validos = {"periodoId": self.periodo_a, "corte": corte}
        for formato in TIPOS:
            ruta = RUTA + "?" + urlencode(validos | {"formato": formato})
            for actor in (COMPRAS, A):
                self.request(actor, 403, ruta)
            self.request(AUTORIDAD_B, 404, ruta)
            self.request(CONSULTOR, 404, ruta + "&departamentoId=12")
        csv_base = validos | {"formato": "csv"}
        for filtros in (validos, {"periodoId": self.periodo_a, "formato": "csv"}, csv_base | {"corte": "ayer"},
                        csv_base | {"formato": "docx"}, csv_base | {"moneda": "USD"},
                        csv_base | {"versionPlantilla": PLANTILLA},
                        validos | {"formato": "digecog", "versionPlantilla": "DIGECOG-DEMO-2"}):
            self.request(AUTORIDAD, 422, RUTA + "?" + urlencode(filtros))
        for campo, valor in (("periodoId", self.periodo_b), ("proyectoId", self.proyecto_b),
                             ("partidaId", self.partida_b)):
            self.request(AUTORIDAD, 404, RUTA + "?" + urlencode(csv_base | {campo: valor}))

    def conciliar(self, actor, cantidad, control, muestra=False, **filtros):
        filtros.setdefault("periodoId", self.periodo_a)
        reporte = self.compras(actor, limite=100, **filtros)
        self.assertEqual((reporte["totalFilas"], len(reporte["filas"]), reporte["totales"]),
                         (cantidad, cantidad, control))
        # Aunque el cliente conserve los parámetros de su segunda página se exporta la selección completa.
        consulta = filtros | {"corte": reporte["corte"], "pagina": 2, "limite": 2}
        archivos = {}
        for formato in TIPOS:
            with self.subTest(actor=actor, formato=formato, filas=cantidad):
                params = consulta.copy()
                if formato == "digecog" and muestra:
                    params["versionPlantilla"] = PLANTILLA
                contenido = self.descargar(actor, formato, params)
                if formato == "pdf":
                    self.pdf(contenido, reporte)
                else:
                    self.tabla(formato, contenido, reporte)
                nombre = "digecog.csv" if formato == "digecog" else "compras." + formato
                archivos[nombre] = contenido
        destino = os.getenv("PACC_MUESTRAS_EXPORTACION")
        if muestra and destino and len(archivos) == len(TIPOS):
            carpeta = Path(destino)
            carpeta.mkdir(parents=True, exist_ok=True)
            for nombre, datos in archivos.items():
                (carpeta / nombre).write_bytes(datos)
            (carpeta / "consulta.json").write_text(json.dumps(reporte, ensure_ascii=False, indent=2), encoding="utf8")

    def tabla(self, formato, contenido, reporte):
        moneda = reporte["periodo"]["moneda"]
        filas = [fila(r, moneda) for r in reporte["filas"]]
        cabecera = CABECERA
        if formato == "xlsx":
            contexto, tabla = leer_libro(self, contenido)
        else:
            self.assertTrue(contenido.startswith(codecs.BOM_UTF8))
            lineas = list(csv.reader(StringIO(contenido.decode("utf-8-sig"), newline=""), strict=True))
            fin = lineas.index([])
            contexto, tabla = lineas[:fin], lineas[fin + 1:]
            filas = [[literal(campo) for campo in row] for row in filas]
            if formato == "digecog":
                cabecera = ["Plantilla"] + CABECERA
                filas = [[PLANTILLA] + row for row in filas]
        self.assertEqual(tabla[0], cabecera)
        self.assertEqual(tabla[1:], filas)
        meta = dict(contexto)
        self.assertEqual(len(meta), len(contexto))
        esperado = {"Período": reporte["periodo"]["periodoId"], "Ejercicio": reporte["periodo"]["anio"],
                    "Corte": reporte["corte"], "Moneda": moneda, "Filas": len(filas),
                    "Versión del plan": reporte["versionId"], "Departamento": reporte["departamentoId"],
                    "Trimestre": reporte["trimestre"], "Proyecto": reporte["proyectoId"],
                    "Proveedor": reporte["proveedor"], "Partida": reporte["partidaId"]}
        esperado.update({etiqueta: reporte["totales"][etapa] for etiqueta, etapa in ETAPAS.items()})
        if formato == "digecog":
            esperado["Plantilla de ensayo"] = PLANTILLA
        for clave, valor in esperado.items():
            texto = "" if valor is None else str(valor)
            self.assertEqual(meta[clave], texto if formato == "xlsx" else literal(texto), clave)

    def pdf(self, contenido, reporte):
        pdf = PdfReader(BytesIO(contenido))
        self.assertTrue(pdf.pages)
        if len(reporte["filas"]) >= 18:
            self.assertGreater(len(pdf.pages), 1)
        paginas = []
        for indice, page in enumerate(pdf.pages, 1):
            elementos = page["/Resources"]["/XObject"]
            imagenes = [x.get_object() for x in elementos.values() if x.get_object()["/Subtype"] == "/Image"]
            self.assertEqual([(img["/Width"], img["/Height"]) for img in imagenes], [(256, 256)])
            contenido_pagina = page.extract_text()
            self.assertIn("PACC Compras por etapa", " ".join(contenido_pagina.split()))
            self.assertIn(f"Página {indice}", contenido_pagina)
            paginas.append(contenido_pagina)
        texto = "\n".join(paginas)
        compacto = " ".join(texto.split())
        self.assertIn(reporte["corte"], compacto)
        self.assertIn(reporte["periodo"]["moneda"], compacto)
        for etiqueta, etapa in ETAPAS.items():
            self.assertIn(f"{etiqueta} {reporte['totales'][etapa]}", compacto)
        if not reporte["filas"]:
            self.assertIn("Sin movimientos", compacto)
        numeros = re.findall(r"\b(?:OC|CT|REC|FAC|P)-(?:T)?\d+\b", texto)
        self.assertEqual(numeros, [r["numero"] for r in reporte["filas"]])
        for r in reporte["filas"]:
            [linea] = [x for x in texto.splitlines() if re.search(rf"\b{re.escape(r['numero'])}\b", x)]
            self.assertIn(r["fecha"], linea)
            self.assertRegex(linea, rf"(?<![\d.]){re.escape(r['importe'])}(?![\d.])")


if __name__ == "__main__":
    unittest.main()

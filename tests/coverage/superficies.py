"""Una categoría por archivo, incluidos servicios comunes y código generado."""
from pathlib import Path

FOLDERS = {
    "Approval": "Aprobaciones", "Audit": "Auditoría", "Budget": "Presupuesto",
    "Catalog": "Catálogo", "Documents": "Expedientes", "Identity": "Identidad y organización",
    "Interoperability": "DGCP", "Notifications": "Avisos", "Planning": "Planificación",
    "Procurement": "Compras", "Reporting": "Reportes y exportación", "Storage": "Expedientes",
    "Integrations": "DGCP", "Auth": "Identidad y organización", "obj": "Generador OpenAPI",
}

# Los endpoints y repositorios comparten carpetas técnicas.
FILES = {
    "Aprobaciones": "TransicionEndpoints Transiciones Seguimiento",
    "Auditoría": "AuditoriaEndpoints Bitacora",
    "Presupuesto": "PresupuestoEndpoints Presupuesto",
    "Catálogo": "CatalogoEndpoints Catalogo",
    "Expedientes": "DocumentoEndpoints Documentos Archivos",
    "Identidad y organización": ("Identidad InstitucionEndpoints OrganizacionEndpoints UsuarioEndpoints "
                                 "Instituciones Organizacion Usuarios"),
    "DGCP": "DgcpEndpoints GeneracionesDgcp",
    "Avisos": "AvisoEndpoints Avisos EnvioAvisos",
    "Planificación": ("CabeceraEndpoints ConsolidacionEndpoints ImportacionEndpoints PeriodoEndpoints "
                      "VersionEndpoints Cabeceras Consolidaciones Importaciones Lineas Periodos Publicaciones Versiones"),
    "Compras": "CompraEndpoints Ejecucion Procesos",
    "Reportes y exportación": "ReporteEndpoints Reportes",
}
BY_FILE = {name: group for group, names in FILES.items() for name in names.split()}


def surface(entry):
    path = Path(entry[1])
    return FOLDERS.get(path.parts[1], BY_FILE.get(path.stem, "Inicio, contrato y servicios comunes"))

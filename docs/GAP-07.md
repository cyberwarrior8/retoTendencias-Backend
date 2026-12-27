# GAP-07 · Muestra de los libros de referencia

RF-005, RF-009 y RF-011. Los [libros originales](https://github.com/Camelliafara/reto-skill/tree/c176ef2/orchestration/referencia/excel) se leyeron sin modificaciones. Se usó una sola fila inequívoca para el ensayo. La prueba crea los archivos en memoria para el ejercicio explícito del período de prueba. No toma totales de Excel.

| Libro y hoja | Origen | Tratamiento |
|---|---|---|
| PACC Tecnología 2026, Repositorio de Insumos | B6:E6 · 43211711, Escáner, Unidad, 2.6.1.3.01 Equipo Computacional | Identificador sintético ENS-ESCANER. 43211711 se utiliza como UNSPSC solo para el ensayo. UND es una abreviatura de prueba. Auxiliar con separadores intactos. |
| PACC Tecnología 2026, Repositorio de Insumos | B436:E436 y B760:E760 | 43231507 tiene auxiliares 2.2.5.9.01 y 2.6.8.3.01. Se separa hasta resolver la ambigüedad. |
| PACC Tecnología 2026, Licencias y Equipos Tecnologico | J9 vacío, B9 = 43231507 | Reproducir el precio ausente en E2 de la muestra PACC-REQ-V1 sin atribuir los datos de la licencia al escáner. |
| CLASIFICADOR CTA. PRES. VS CONTABILIDAD, Presupuesto vs Contabilidad (2 | A2:D2 y A82:D82 | 2.3.1.1.01 tiene cuentas 5.1.03.01.01 y 1.1.05.01.01.01. No asignar automáticamente ninguna cuenta. |

La fila 2 del catálogo PACC-CAT-V1 se replica en la 3 para el rechazo por código repetido. La corrección elimina la copia. El precio 10.01 y cantidades 0.5, 1.5, 0 y 0 son sintéticos. El detalle usa el mismo código por formulario (PUT), CSV y XLSX (hoja Lineas). Se espera 5.01, 15.02, 0.00, 0.00 y total 20.03. Comparar todas las columnas salvo la clave generada. Un reintento recupera el comprobante y no agrega líneas.

Ejecutar `python -B tests/Pacc.IntegrationTests/test_gap07.py` con la API de ensayo, PostgreSQL y Keycloak temporales. La prueba valida las plantillas convertidas. Queda pendiente la compatibilidad con una plantilla oficial sin transformar.

# Referencias comprensibles en el portal

Las lecturas incluyen etiquetas para que quien trabaja con una solicitud pueda reconocer su unidad y sus fechas sin salir del trámite. Son datos auxiliares y opcionales. Las claves completas siguen identificando las filas para consultar, autorizar, repetir una operación y auditarla.

| Lectura | Información adicional |
| --- | --- |
| Sesión y ficha de usuario | Código y nombre del departamento vinculado. La sesión solo incluye la unidad si su alcance está limitado a ella. |
| Cabecera de requerimiento | `contexto` con departamento, desde y hasta. Códigos y nombres de área, proyecto y fuente y nombre de la persona responsable si consta para la misma unidad. |
| Aprobaciones, correcciones y avisos | Contexto de la solicitud dentro de la visibilidad de la bandeja. En Avisos se enriquece la página después de aplicar el límite. |
| Consolidación, versión y comparación | Departamento del candidato o grupo, proyecto y fuente de cada aporte disponible. |
| Compras | Departamento y fechas del periodo en las líneas publicadas, con las claves del grupo y el número de versión originales. |

Las fechas son días civiles ISO, sin conversión de huso horario. Los nombres provienen del directorio al consultar y pueden cambiar. Una actualización del nombre de un proyecto no equivale a una modificación del plan. La comparación omite las etiquetas de los aportes y conserva sus identificadores, importes y cantidades. Un directorio incompleto permite usar las claves existentes.

Las consultas utilizan la conexión de la institución, el alcance original y la relación de cada clave con su institución y, cuando corresponde, con el ejercicio. No se publican correos adicionales ni identificadores de identidad a través de estas etiquetas. Los objetos de escritura y los permisos se mantienen. El servidor no acepta una etiqueta como autorización o como sustituta de la clave.

## Comprobación local

Con el gateway y los servicios en Release, usar la guía del repositorio para preparar el ensayo aislado. Ejecutar `python -B tests/Pacc.ContractTests/test_contract.py` y las siguientes suites en `tests/Pacc.IntegrationTests` con `python -B`.

- `test_cabeceras.py` y `test_usuarios.py` verifican lecturas, identidad, asignación, referencias y el rechazo de campos ajenos a la escritura.
- `test_area.py`, `test_resoluciones.py` y `test_avisos.py` recorren revisión, devolución, visibilidad y destinatarios.
- `test_consolidacion.py`, `test_versiones.py` y `test_procesos.py` contrastan los orígenes con el grupo y la línea publicada.

El [contrato](../contracts/openapi.v1.json) contiene ejemplos de creación y actualización de la cabecera. El portal puede desplegarse con el contrato anterior mientras incorpora las etiquetas, con la clave como respaldo si falta un dato.

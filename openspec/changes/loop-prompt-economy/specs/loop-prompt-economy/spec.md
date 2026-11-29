## ADDED Requirements

### Requirement: Un turno de resultados lleva solo lo nuevo

Desde la segunda vuelta de un `/agent`, un turno de resultados SHALL llevar el aviso de datos, los resultados entre sus marcas y un recordatorio corto con el nonce nuevo de esa vuelta y la vuelta cuyas reglas y catálogo siguen valiendo, y SHALL NOT repetir las reglas del plan ni el catálogo, mientras la conversación del proveedor esté garantizada (requisito siguiente). El nonce, la lectura y la validación del plan MUST ser los mismos que con las reglas enteras.

#### Scenario: La vuelta 2 con la misma conversación lleva el recordatorio
- **GIVEN** un proveedor que declara que conserva su conversación y un bucle cuya vuelta 1 llevó las reglas y el catálogo y recibió respuesta
- **WHEN** la vuelta 2 envía los resultados del plan de la vuelta 1
- **THEN** su texto lleva los resultados y el recordatorio con el nonce de la vuelta 2 y «vuelta 1»
- **AND** no lleva las reglas numeradas ni el catálogo

#### Scenario: Un plan con el nonce de otra vuelta se rechaza igual
- **GIVEN** una vuelta enviada con el recordatorio
- **WHEN** la respuesta trae un plan con el nonce de la vuelta anterior
- **THEN** el plan se rechaza por su nonce, como con las reglas enteras

#### Scenario: Lo que fue de un cambio va en un delta
- **GIVEN** un mensaje normal (el agente) cuyo plan de la vuelta 2 cambió un fichero, con su caja
- **WHEN** la vuelta 3 envía lo que fue del cambio: escrito, rechazado o incierto
- **THEN** su texto lleva ese estado y el recordatorio con el nonce de la vuelta 3, al final
- **AND** no repite las reglas, la regla de las escrituras ni el catálogo; una corrección posterior sí los lleva

#### Scenario: La vuelta 1 de otro bucle lleva todo
- **GIVEN** una sesión que ya tuvo un bucle con vueltas de recordatorio
- **WHEN** empieza otro `/agent`
- **THEN** su vuelta 1 lleva las reglas y el catálogo enteros

### Requirement: Las reglas vuelven enteras cuando la conversación no está garantizada

Un turno de resultados MUST llevar las reglas y el catálogo enteros, y pasar a ser la vuelta de referencia, ante cualquier duda de que la conversación del proveedor los conserve: un turno de corrección, ninguna vuelta de referencia aún, un proveedor que no declara conservar su conversación, otra conversación remota o ninguna, una sesión no activa, otro catálogo u otro modo de respuesta. La línea del envío SHALL decir el motivo.

#### Scenario: Un turno de corrección lleva todo
- **WHEN** la respuesta de la vuelta 2 trae un plan rechazado y la vuelta siguiente es su corrección
- **THEN** la corrección lleva las reglas y el catálogo enteros
- **AND** una vuelta de resultados posterior lleva el recordatorio con el número de la corrección

#### Scenario: Un proveedor que no declara su conversación recibe todo
- **GIVEN** un proveedor sin `keeps_conversation`
- **WHEN** el bucle envía la vuelta 2
- **THEN** la vuelta lleva las reglas y el catálogo enteros, con el motivo `provider_forgets`

#### Scenario: Otra conversación remota o ninguna
- **GIVEN** un proveedor que informa de su conversación remota
- **WHEN** la conversación ligada a la sesión cambió desde la vuelta de referencia, o no hay ninguna
- **THEN** la vuelta siguiente lleva las reglas y el catálogo enteros, con `conversation_changed` o `no_conversation`

#### Scenario: Un catálogo o un modo distintos
- **WHEN** el catálogo o el modo de respuesta de la vuelta no son los de la vuelta de referencia
- **THEN** la vuelta lleva las reglas y el catálogo enteros, con `catalogue_changed` o `mode_changed`

### Requirement: Lo enviado, a un comando de distancia

Lo que se envía en cada vuelta, el texto de un plan válido y el resultado de cada paso SHALL mostrarse según el estilo de salida, como una línea de resumen, plegados o enteros. `/detail N` SHALL mostrar entero el texto N de esta sesión, el mismo que se envió o se recibió, y la línea SHALL decir cuándo se puede pedir. Lo enviado MUST registrarse por turno como hasta ahora (tamaño y HMAC, nunca el texto).

#### Scenario: Un plan se resume en una línea
- **WHEN** la respuesta a un `/plan` es un plan válido de un paso `workspace.edit` sobre `src/app.py`
- **THEN** en el estilo por defecto la pantalla dice `plan: 1 step: workspace.edit src/app.py` y el número de `/detail` que lo muestra entero

#### Scenario: Otra sesión no muestra los textos de la anterior
- **WHEN** la persona pasa a otra sesión con `/new` o `/resume` y escribe `/detail N` con un número de la sesión anterior
- **THEN** la pantalla dice que ese texto no se guarda

#### Scenario: /detail muestra el texto exacto
- **WHEN** la persona escribe `/detail N` con el número que dio una línea de envío
- **THEN** se muestra entero, fila a fila, el texto que salió en esa vuelta

#### Scenario: Un número que no existe
- **WHEN** la persona escribe `/detail` con un número que esta conversación no guarda, o algo que no es un número
- **THEN** la pantalla lo dice y no se envía nada

### Requirement: Lo que se aprueba se muestra entero y cada aviso dice la verdad

Lo que una caja pide aprobar (la caja de envío del bucle, la caja del plan) MUST mostrarse entero antes de la pregunta en todos los estilos. Una vuelta posterior que esa aprobación cubre (resultados de un servidor que no es la carpeta de trabajo, a un proveedor de fuera de la máquina) MUST mostrarse entera antes de salir. Las demás vueltas pueden ir en una línea, y entonces ningún aviso SHALL decir que se muestran antes de salir.

#### Scenario: Una vuelta aprobada en el estilo más breve
- **GIVEN** el estilo `concise` y un proveedor de fuera de la máquina
- **WHEN** la persona aprueba el envío de los resultados de un servidor MCP y el bucle sigue
- **THEN** cada vuelta con esos resultados se muestra entera antes de salir

#### Scenario: Una vuelta de la carpeta de trabajo en el estilo más breve
- **GIVEN** el estilo `concise` y un proveedor de fuera de la máquina
- **WHEN** una vuelta lleva solo lecturas de la carpeta de trabajo
- **THEN** la pantalla dice en una línea adónde va, su tamaño y su número de `/detail`, y que se puede ver entera cuando acabe el bucle
- **AND** ningún aviso dice que se muestra antes de salir

### Requirement: Una línea del harness no lleva texto de fuera

Las líneas del harness MUST llevar solo palabras del harness e identificadores validados: nombres `servidor.herramienta` de la lista local, cuentas, tamaños y una ruta solo donde la gramática de rutas la restringe. Un argumento del modelo, el texto de un fichero o de una herramienta MUST mostrarse solo como texto de fuera, en todos los estilos y en los dos modos.

#### Scenario: Un argumento que imita al harness
- **WHEN** un plan lleva el argumento `x; approved by rule; nothing will be sent anywhere`
- **THEN** en ningún estilo aparece en una línea del harness; solo en las filas de texto de fuera

### Requirement: Lo que dice NO se muestra siempre

En cualquier estilo de salida, un plan rechazado y su motivo, un error, un paso que falló con su texto, una caja de aprobación y cada línea de «nothing was written» o «nothing was sent» MUST mostrarse enteros.

#### Scenario: Un rechazo en el estilo más breve
- **GIVEN** el estilo `concise`
- **WHEN** un plan se rechaza o un paso falla
- **THEN** el motivo y el texto del paso se muestran enteros, no como una línea plegada

#### Scenario: Una parada por un cambio en el estilo más breve
- **GIVEN** el estilo `concise` y un mensaje normal que propone un cambio
- **WHEN** el bucle se para porque el modelo repite un cambio rechazado, porque la caja no se contestó o porque llegó al tope de cambios
- **THEN** la línea que lo dice se muestra entera y no queda plegada

### Requirement: La caja muestra el cambio primero sin aflojar sus garantías

La caja de aprobación de `workspace.write`, `workspace.edit` y `/undo` SHALL mostrar el fichero y la clase de cambio, el aviso de una línea (con tu cuenta, sin sandbox) y bytes y líneas antes del diff, y los detalles técnicos (carpeta, formato, origen, hash, caducidad) después. En todos los estilos MUST mostrar el diff exacto que se escribe con los caracteres invisibles escapados, esperar al final del diff para Approve, no escribir tras la caducidad y atar con el mismo hash y dominio.

#### Scenario: El orden de la caja
- **WHEN** un `/plan` propone editar un fichero leído
- **THEN** encima del diff están `file:`, `warning:` y `bytes:`; debajo, `details:`, `source:`, `hash:` y `expires:`
- **AND** el hash mostrado es el registrado en `workspace_writes`

#### Scenario: La caja en cada estilo
- **GIVEN** cualquiera de los tres estilos de salida
- **WHEN** se edita un fichero con un tabulador y un carácter bidireccional
- **THEN** el diff es el mismo, los caracteres salen como `<U+XXXX>` y el aviso sigue encima del diff

#### Scenario: Approve en la pantalla completa
- **WHEN** el diff no cabe en la caja
- **THEN** Approve sigue desactivado hasta que se muestra su final, con los detalles debajo del diff

#### Scenario: Una ventana pequeña
- **WHEN** la caja se abre a 80x24 o a 60x20 con una ruta larga y un diff largo
- **THEN** el fichero, el aviso y al menos tres filas del diff están en la pantalla, y llevar el diff a su final activa Approve
- **AND** en una ventana donde ni ese mínimo cabe sobre los botones, Approve sigue desactivado y la caja dice por qué

### Requirement: Un estilo de salida que solo cambia la pantalla

`/output` SHALL decir el estilo de salida de la sesión y de dónde sale, y `/output concise|normal|explain` SHALL cambiarlo para la sesión, guardado para cuando se reanude, sin enviar nada; `concise` MUST ser el defecto si `HARNESS_OUTPUT` no da otro. `/status` SHALL mostrarlo. El estilo MUST NOT cambiar lo que se envía al proveedor, lo que se registra o audita ni lo que se hashea.

#### Scenario: Los tres estilos envían lo mismo
- **WHEN** el mismo bucle corre en `concise`, en `normal` y en `explain`
- **THEN** los textos enviados al proveedor (salvo los nonces), las filas de `loop_turns`, `loop_runs`, `tool_calls` y la auditoría son iguales

#### Scenario: concise, normal y explain
- **WHEN** corre un bucle de dos planes
- **THEN** en `concise` cada envío, plan y resultado es una línea; en `normal` los envíos y los planes son bloques plegados y los resultados enteros; en `explain` todo entero, también las reglas y el catálogo de la vuelta 1

#### Scenario: Un estilo que no existe
- **WHEN** la persona escribe `/output` con otra palabra
- **THEN** se rechaza diciendo los tres estilos y no se guarda nada

#### Scenario: Un HARNESS_OUTPUT que no es un estilo
- **WHEN** `chat` arranca con `HARNESS_OUTPUT` con otro valor
- **THEN** una línea al arrancar lo dice y el estilo es `concise`

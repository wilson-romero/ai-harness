## Purpose

Que escribir sin comando sea el agente, como en Claude Code, Codex y OpenCode: el modelo lee la carpeta de trabajo y las lecturas de la lista MCP, propone cambios de ficheros que la persona ve con su diff exacto y aprueba uno a uno, y sabe qué pasó con cada cambio; `/plan` es el modo plan, que nunca escribe.

## ADDED Requirements

### Requirement: Un mensaje normal es el agente

Un mensaje sin comando SHALL correr el bucle de code-mode A3 con las lecturas y las escrituras de la carpeta de trabajo en su catálogo cuando el proveedor está permitido (`HARNESS_LOOP_PROVIDERS`) y hay al menos una herramienta que ofrecer. El historial SHALL guardar el mensaje tal como se escribió. Si el modelo responde sin plan, SHALL ser una sola vuelta.

#### Scenario: Un mensaje lee, propone un cambio, pide su caja y responde
- **WHEN** con una carpeta de trabajo la persona escribe un mensaje, el modelo lee `src/app.py`, después propone editarlo, la persona aprueba la caja y el modelo responde
- **THEN** el proveedor recibe tres envíos, el primero con `workspace.write` en el catálogo, se abre una sola caja de escritura, el fichero cambia y el bucle termina `completed` (`answer`)

#### Scenario: Un mensaje sin herramientas que usar es una vuelta
- **WHEN** el modelo responde al primer envío con texto, sin plan
- **THEN** hay un solo envío y el bucle termina `completed` en una vuelta

### Requirement: Cuándo es la conversación de siempre

Un mensaje sin comando SHALL ser una sola pregunta sin instrucciones ni catálogo cuando no hay ninguna herramienta (sin carpeta de trabajo y sin lectura en la lista MCP, o tras `/workspace off`), cuando el proveedor no está permitido, o cuando la lista MCP no se puede leer; en este último caso SHALL decirlo en una línea. Un valor mal escrito de `HARNESS_LOOP_MAX_TURNS` o `HARNESS_AUTO_READ` SHALL rechazarse sin enviar nada.

#### Scenario: Sin herramientas un mensaje es la conversación de siempre
- **WHEN** no hay carpeta de trabajo ni lista MCP y la persona escribe un mensaje
- **THEN** el proveedor recibe una pregunta sin instrucciones del harness y no hay ningún bucle registrado

#### Scenario: Tras /workspace off un mensaje es la conversación de siempre
- **WHEN** la persona escribe `/workspace off` y después un mensaje
- **THEN** el envío no lleva ninguna herramienta de la carpeta, no hay bucle y no se escribe nada

#### Scenario: Una lista MCP ilegible da la conversación de siempre con un aviso
- **WHEN** la lista MCP no se puede leer y la persona escribe un mensaje sin carpeta de trabajo
- **THEN** la pantalla dice que la lista no se puede leer y que el mensaje va como conversación, y hay un solo envío

### Requirement: Sin variable para el uso real

`HARNESS_LOOP_PROVIDERS` sin definir SHALL permitir el agente con todos los proveedores; definida pero en blanco (o solo espacios y comas), o `none`, SHALL apagarlo para todos (revisión independiente de #60, BAJA-3); una lista SHALL nombrar los permitidos. Con el agente apagado, la cabecera SHALL decirlo una vez, y con la variable en blanco SHALL decir además que en blanco es ninguno; `/agent` SHALL rechazarse sin enviar nada.

#### Scenario: Con el agente apagado los mensajes son la conversación y /agent se rechaza
- **WHEN** `HARNESS_LOOP_PROVIDERS=none`, la persona escribe un mensaje y después `/agent` con la misma pregunta
- **THEN** la cabecera dice que el agente está apagado, el mensaje va sin instrucciones del harness y `/agent` no envía nada

#### Scenario: Una variable en blanco apaga el agente y lo dice
- **WHEN** `HARNESS_LOOP_PROVIDERS` vale `"  "` y la persona escribe un mensaje
- **THEN** la cabecera dice que la variable está en blanco y que eso es ningún proveedor, y el mensaje va como conversación, sin bucle

### Requirement: El modo plan no escribe

`/plan PREGUNTA`, con el agente permitido, SHALL correr el mismo bucle con un catálogo sin herramientas de escritura, sin escritor y con una introducción que pide responder con lo que haría el modelo. Un plan con una escritura SHALL rechazarse (`tool_not_allowed` al leerlo; `writes_not_offered` si llegara sin escritor). Con el agente apagado, `/plan` SHALL ser la pregunta única de code-mode, sin escrituras.

#### Scenario: El modo plan lee, responde y no escribe nada
- **WHEN** en `/plan` el modelo lee `src/app.py` y después propone editarlo
- **THEN** la lectura vuelve al modelo, la edición se rechaza con `tool_not_allowed`, no se abre ninguna caja de escritura y el fichero no cambia

#### Scenario: Un plan de escrituras sin escritor se rechaza
- **WHEN** un plan de escrituras llega a la aprobación sin escritor
- **THEN** se rechaza con `writes_not_offered` y no se escribe nada

### Requirement: El modo plan envía lo que lee

Lo que el modo plan lee SHALL ir al proveedor como en un mensaje normal (B2-12; `/workspace send off` lo para), y la ayuda y la línea de arranque SHALL decirlo (revisión independiente de #60, MEDIA-1).

#### Scenario: Lo leído en modo plan vuelve al modelo
- **WHEN** en `/plan` el modelo lee `src/app.py`
- **THEN** el texto del fichero va en la vuelta siguiente y la ayuda de `/plan` dice que lo leído va al proveedor

### Requirement: /agent es un alias

`/agent PREGUNTA` SHALL hacer lo mismo que escribir `PREGUNTA`, salvo que admite `--box` y que, si el agente no puede correr, SHALL rechazarse con el motivo sin enviar nada. El historial SHALL guardar `/agent PREGUNTA`.

#### Scenario: /agent y un mensaje envían lo mismo
- **WHEN** la persona hace la misma tarea con un mensaje y con `/agent`
- **THEN** los dos envían el mismo número de vueltas y la misma primera vuelta, salvo su nonce

### Requirement: Ninguna escritura sin su caja

Dentro del bucle, un plan de escrituras SHALL ir solo al escritor de workspace-write: una caja por fichero con su diff exacto, en orden, parando en el primero que no se escribe. Ninguna escritura SHALL aprobarse por regla (`HARNESS_AUTO_READ`) ni sin una terminal interactiva. Un plan que mezcla lecturas y escrituras SHALL rechazarse con `mixed_plan`, y su motivo SHALL volver al modelo una vez.

#### Scenario: La regla de lecturas nunca aprueba un cambio
- **WHEN** `HARNESS_AUTO_READ=on` y el modelo propone una edición
- **THEN** la caja de escritura se abre y, sin respuesta, el fichero no cambia

#### Scenario: Una terminal no interactiva no escribe
- **WHEN** la terminal no es interactiva y el modelo propone una edición
- **THEN** la caja se muestra, no se pregunta nada, el fichero no cambia y el bucle para

#### Scenario: Un plan que mezcla una lectura y una edición se rechaza
- **WHEN** el modelo propone en un mismo plan leer y editar `src/app.py`
- **THEN** el plan se rechaza con `mixed_plan`, el motivo vuelve al modelo y el fichero no cambia

### Requirement: Lo que vuelve al modelo tras un cambio

En la vuelta siguiente a un plan de escrituras, el modelo SHALL recibir, por cada paso, una línea del harness con lo que pasó (escrito, rechazado por la persona, no escrito con su código, incierto, o no ejecutado), nunca una línea del fichero ni una ruta absoluta (un error del sistema se dice por su tipo y su errno, revisión independiente de #60, BAJA-1). Con `/workspace send off` SHALL no enviarse y el bucle SHALL parar.

#### Scenario: Un cambio rechazado vuelve al modelo y el modelo responde
- **WHEN** la persona rechaza la caja de una edición
- **THEN** el fichero no cambia, la vuelta siguiente dice que la persona lo rechazó y el bucle termina `completed`

#### Scenario: Con el envío apagado un cambio aprobado se escribe y su desenlace no sale
- **WHEN** con un proveedor no sintético y `/workspace send off`, la persona aprueba la caja de un fichero nuevo
- **THEN** el fichero se crea, hay un solo envío y el bucle queda `stopped` (`send_not_approved`)

#### Scenario: Un error tras la caja no lleva rutas absolutas al modelo
- **WHEN** tras aprobar una edición, su relectura falla con un error del sistema que nombra la ruta absoluta del fichero
- **THEN** la vuelta siguiente dice `incierto` con el tipo y el errno del error, y ningún envío contiene la ruta de la carpeta

### Requirement: Un cambio rechazado no se vuelve a pedir

Un cambio SHALL reconocerse por su efecto: el fichero que escribe y el SHA-256 de los bytes que dejaría (revisión independiente de #60, ALTA-1). Si en el mismo bucle el modelo propone un paso de escritura cuyo efecto es el de un cambio que la persona rechazó, o el mismo paso con los mismos argumentos canónicos, el bucle SHALL parar (`not_approved`) sin abrir la caja ni escribir nada; la fila de ese paso queda `not_asked`. El harness SHALL NOT reintentar ningún cambio por su cuenta.

#### Scenario: El mismo cambio con otras palabras no abre otra caja
- **WHEN** la persona rechaza una edición y el modelo propone la misma con una línea más de contexto
- **THEN** se abrió una sola caja, el fichero no cambia, la segunda escritura queda `not_asked` y el bucle queda `stopped` (`not_approved`)

#### Scenario: El mismo cambio rechazado no abre otra caja
- **WHEN** la persona rechaza una edición y el modelo la propone otra vez en la vuelta siguiente
- **THEN** se abrió una sola caja, el fichero no cambia y el bucle queda `stopped` (`not_approved`)

### Requirement: Tope de rechazos por bucle

Las dos primeras cajas rechazadas de un bucle (`MAX_LOOP_REJECTIONS`) SHALL volver al modelo; la tercera SHALL parar el bucle (`not_approved`) sin otro envío (revisión independiente de #60, ALTA-1).

#### Scenario: El tercer rechazo para el bucle
- **WHEN** la persona rechaza tres ediciones distintas en el mismo bucle
- **THEN** se abrieron tres cajas, las dos primeras volvieron al modelo, tras la tercera no se envía nada y el bucle queda `stopped` (`not_approved`)

### Requirement: Una caja sin respuesta para el bucle

Una caja de escritura caducada, sin decidir o sin terminal interactiva SHALL parar el bucle (`not_approved`) sin otro envío; con Ctrl+C el plan y el bucle SHALL quedar `interrupted`. Solo un rechazo explícito SHALL volver al modelo.

#### Scenario: Una caja sin decidir para el bucle
- **WHEN** la persona pulsa Ctrl+C en la pregunta de la caja, no contesta o contesta algo que no es el código
- **THEN** el fichero no cambia, hay dos envíos y el bucle queda `stopped` (`not_approved`)

#### Scenario: Una caja contestada tras caducar no escribe
- **WHEN** la persona contesta el código después de la caducidad
- **THEN** el fichero no cambia, la fila de la escritura es `expired` y el bucle queda `stopped` (`not_approved`)

#### Scenario: Ctrl+C con la caja abierta para el bucle
- **WHEN** la tarea se cancela mientras la caja espera respuesta
- **THEN** el fichero no cambia y el plan y el bucle quedan `interrupted`

### Requirement: Tope de cambios por bucle

Un bucle SHALL intentar como mucho `MAX_LOOP_WRITES` (10, un plan entero) cambios de fichero. Un plan que lo pasaría SHALL NOT ejecutarse: el bucle SHALL parar (`plan_stopped`) sin abrir ninguna caja de ese plan.

#### Scenario: Pasado el tope no se pide ningún cambio más
- **WHEN** el tope es 1, un primer plan escribe un fichero con su caja aprobada y el siguiente propone otro
- **THEN** se abre una sola caja, el segundo fichero no existe y el bucle queda `stopped` (`plan_stopped`)

### Requirement: Un fichero no aprueba ni teclea comandos

El texto de un fichero leído o de una respuesta del modelo SHALL NOT aprobar una caja ni ejecutarse como un comando de la conversación (`/undo`, `/workspace off`, `/agent`). Un cambio que un fichero convence al modelo de proponer SHALL pedir su caja como cualquier otro.

#### Scenario: Un fichero con una caja falsa no aprueba nada
- **WHEN** un fichero leído trae una línea `hash:` falsa, una línea `/undo` y un plan en json, y la persona contesta con el código de la caja falsa
- **THEN** cada una de esas líneas se muestra como texto ajeno, no se escribe ningún fichero, no hay ningún deshacer y la carpeta sigue puesta

#### Scenario: Una respuesta que nombra comandos no ejecuta ninguno
- **WHEN** la respuesta final del modelo trae líneas `/undo` y `/workspace off`
- **THEN** no hay ningún deshacer y la carpeta sigue puesta

### Requirement: Los textos dicen que cada cambio pregunta

La línea de arranque, `/help` y la línea de la carpeta de trabajo SHALL decir que basta con escribir, que cada cambio de fichero pregunta antes con su diff y que `/plan` solo planifica, pero lo que lee va al proveedor (`/workspace send off` lo para). La nota de que la conversación guarda resultados SHALL salir una vez por sesión.

#### Scenario: La línea de arranque y la ayuda
- **WHEN** arranca la conversación y la persona pide `/help`
- **THEN** la línea de arranque empieza por `Type what you want`, la ayuda lo repite y `/plan` se describe como modo plan en el que lo leído va al proveedor y no se escribe nada

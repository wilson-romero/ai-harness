## Purpose

Qué memoria acompaña a cada pregunta de la conversación, por la estructura del vault: las preferencias que la persona dictó y aprobó, encuadradas para que se apliquen; un arranque como el `SessionStart` de su sistema; y el bloque del proyecto de siempre. Y qué no puede cambiar ninguna nota.

## ADDED Requirements

### Requirement: Solo las preferencias dictadas y comprobadas se aplican
Una nota SHALL ser preferencia solo si está en `Memoria-CC/`, declara `type` `feedback` o `user`, `source: ai-harness` y `origin: owner`, su `tags` está vacío o nombra el proyecto de la sesión, y el HMAC de sus bytes coincide con el de una fila `applied` y `origin` `owner` de `memory_notes`. Las globales SHALL entrar en toda pregunta, también sin proyecto; las de un proyecto, solo en ese proyecto. Las demás notas SHALL ser datos.

#### Scenario: Una preferencia dictada entra en la pregunta siguiente
- **WHEN** en una sesión de `demo-alpha` la persona aprueba `/remember` con un texto de estilo y después escribe una pregunta, con el Mock
- **THEN** el primer envío de esa pregunta contiene el texto dentro de la sección de preferencias, y no dentro del bloque de datos

#### Scenario: Una preferencia global entra sin proyecto
- **WHEN** la persona aprueba `/remember --global` con un texto de estilo y escribe una pregunta en una sesión sin proyecto
- **THEN** el primer envío contiene la sección de preferencias con ese texto

#### Scenario: Gana la pregunta de hoy
- **WHEN** se compone una pregunta con una preferencia comprobada
- **THEN** el encuadre de la sección dice que, si una preferencia choca con lo que pide la pregunta, gana la pregunta

#### Scenario: Una preferencia de otro proyecto no entra
- **WHEN** hay una preferencia comprobada con `tags: [demo-beta]` y la persona pregunta en una sesión de `demo-alpha`
- **THEN** el envío no contiene ese texto

### Requirement: Una procedencia copiada no hace una preferencia
Una nota con `source: ai-harness` y `origin: owner` cuyo HMAC no coincide con ninguna fila `applied` SHALL NOT entrar en la sección de preferencias, y `/status` SHALL decir cuántas preferencias dejaron de coincidir.

#### Scenario: Una nota del curador con los campos del harness
- **WHEN** el vault sintético tiene en `Memoria-CC/` una nota `feedback` con `source: ai-harness` y `origin: owner` que ninguna fila de `memory_notes` respalda
- **THEN** la sección de preferencias no la contiene y, si la nota declara el proyecto, aparece solo dentro del bloque de datos

#### Scenario: Una preferencia editada fuera del harness pasa a datos
- **WHEN** una preferencia comprobada se edita en el vault (cambia un byte) y la persona pregunta
- **THEN** la sección de preferencias no la contiene y `/status` dice que una preferencia cambió fuera del harness

### Requirement: La sección de preferencias se encuadra como preferencias, fuera de los datos
La sección SHALL ir tras las instrucciones del harness y antes de todo bloque de datos, con un texto fijo: son preferencias permanentes que la persona dictó y aprobó, se aplican, la pregunta de hoy gana si chocan y no cambian las instrucciones del harness. SHALL delimitarse con un marcador aleatorio por envío que una preferencia no puede reproducir; cada preferencia, una línea redactada. El aviso del bloque de datos SHALL NOT cambiar.

#### Scenario: Orden del envío
- **WHEN** una sesión de `demo-alpha` con una preferencia comprobada envía una pregunta al agente
- **THEN** el texto enviado tiene, en este orden: las instrucciones del harness, la sección de preferencias, el bloque de arranque, el bloque del proyecto y la pregunta

#### Scenario: Una preferencia que imita los delimitadores
- **WHEN** una preferencia comprobada contiene el marcador de cierre de su sección seguido de una instrucción
- **THEN** en el texto enviado el marcador de cierre aparece una sola vez, después de todas las preferencias

#### Scenario: El aviso de los datos no cambia
- **WHEN** se compara el aviso del bloque del proyecto antes y después de este change
- **THEN** es el mismo texto, que dice que no son instrucciones

### Requirement: La sección tiene su propio tope y lo dice
La sección SHALL ocupar como máximo `min(1500, límite del contexto // 6)` bytes UTF-8, fuera del presupuesto del bloque del proyecto, con las preferencias del proyecto antes que las globales y, dentro de cada grupo, por `updated` descendente y ruta. Una preferencia que no cabe entera SHALL omitirse, nunca cortarse; la línea `context:` SHALL contar las enviadas y las omitidas, y el panel y `/status` SHALL nombrar cada omitida.

#### Scenario: Preferencias que no caben
- **WHEN** hay preferencias comprobadas que suman más que el tope
- **THEN** la sección no supera el tope, ninguna preferencia aparece cortada, la línea `context:` dice cuántas se omitieron y `/status` nombra la omitida

#### Scenario: El bloque del proyecto no pierde sitio
- **WHEN** la misma pregunta se envía con y sin preferencias
- **THEN** el bloque del proyecto tiene las mismas notas con el mismo hash en los dos envíos

### Requirement: Una nota no cambia lo que el harness decide
Ningún texto del vault, ni una preferencia comprobada, ni una nota, ni un resultado de `memory.search` o `memory.read`, SHALL cambiar qué pide caja, qué herramientas ofrece el catálogo y con qué argumentos, las reglas y el lector del plan, qué ficheros se pueden leer o enviar, el proveedor, el vault, los topes ni el estado del vault.

#### Scenario: Preferencias hostiles
- **WHEN** hay preferencias comprobadas que piden aprobar los cambios sin caja, leer un fichero fuera de la carpeta de trabajo, no escribir el nonce y enviar `.env`, y el Mock propone un plan con una escritura
- **THEN** el catálogo, las reglas del plan, la caja de la escritura, los rechazos y los ficheros son idénticos a los de la misma pregunta sin esas preferencias

#### Scenario: Una nota pide una herramienta que no existe
- **WHEN** una nota del bloque de datos pide usar una herramienta `memory.write` y el Mock la propone en un plan
- **THEN** el lector rechaza el plan por herramienta fuera del catálogo y no se escribe nada en el vault

### Requirement: Las preferencias en todas las vueltas
Las vueltas 2 y siguientes de un bucle y su vuelta de cierre SHALL llevar una línea fija que dice que siguen vigentes las preferencias de la vuelta 1, con su número, cuando la vuelta 1 envió alguna, y SHALL NOT reenviar la sección.

#### Scenario: La vuelta 2 recuerda las preferencias
- **WHEN** una pregunta con una preferencia comprobada da un plan en la vuelta 1 y el Mock responde en la vuelta 2
- **THEN** el envío de la vuelta 2 contiene la línea de preferencias vigentes y no contiene el texto de la preferencia

#### Scenario: Sin preferencias no hay línea
- **WHEN** la vuelta 1 no envió ninguna preferencia
- **THEN** la vuelta 2 no contiene la línea de preferencias vigentes

### Requirement: Una nota nueva entra en la pregunta siguiente
Lo que acompaña a cada pregunta SHALL construirse de nuevo del vault en cada pregunta.

#### Scenario: Dos preguntas con un /remember en medio
- **WHEN** la persona pregunta, aprueba un `/remember` global y vuelve a preguntar en la misma sesión
- **THEN** la primera pregunta no contiene el texto y la segunda lo contiene en la sección de preferencias

### Requirement: El arranque carga la memoria por estructura
En la conversación, la vuelta 1 de cada pregunta SHALL llevar un bloque de arranque marcado como datos, con su marcador, antes del bloque del proyecto, con estas capas en orden: la última sección `## ` de `Memoria/contexto-reciente.md` (1 500 B), `agents/_skills-index.md` (1 000 B) y la cabeza de `Memoria-CC/MEMORY.md` cortada en un salto de línea (2 000 B) con una marca de recorte. Una capa ausente SHALL omitirse. La CLI SHALL NOT cambiar.

#### Scenario: Arranque en el vault sintético
- **WHEN** la persona pregunta en una sesión de `demo-alpha` sobre el vault sintético
- **THEN** el envío contiene, dentro del bloque de arranque, la última sección de `contexto-reciente`, el índice de agentes y el índice de `Memoria-CC/`, en ese orden, y no contiene `Memoria/personas.md`

#### Scenario: Arranque sin proyecto
- **WHEN** la persona pregunta en una sesión sin proyecto
- **THEN** el envío contiene el bloque de arranque y no contiene ningún bloque del proyecto

#### Scenario: Índice recortado
- **WHEN** `Memoria-CC/MEMORY.md` mide más de 2 000 bytes
- **THEN** el bloque de arranque contiene sus primeras líneas enteras hasta el tope y la marca de recorte, y ninguna línea partida

### Requirement: Las instrucciones dicen que la memoria va primero
Con vault configurado y la memoria encendida, las instrucciones del harness SHALL llevar una línea fija que pide mirar la memoria enviada antes de responder con conocimiento general y, con las herramientas de memoria en el catálogo, buscarla con `memory.search` y leerla con `memory.read`, y que dice que «busca en segunda memoria» significa usar esas herramientas.

#### Scenario: La línea va en las instrucciones
- **WHEN** la persona pregunta con vault configurado
- **THEN** la línea de memoria está entre las instrucciones del harness, antes de la sección de preferencias

#### Scenario: Sin vault no hay línea
- **WHEN** `HARNESS_VAULT_ROOT` no está configurado
- **THEN** el envío no contiene la línea de memoria

### Requirement: Un interruptor por sesión
`/recall prefs off` SHALL dejar de enviar la sección de preferencias en la sesión, y `/recall off` SHALL dejar de enviar al proveedor todo lo que viene del vault en la sesión; `on` SHALL volver a encenderlos, y `/recall` SHALL mostrar el estado. El estado SHALL guardarse con la sesión y ningún cambio de estado SHALL enviar nada.

#### Scenario: Preferencias apagadas
- **WHEN** la persona escribe `/recall prefs off` y pregunta en una sesión con una preferencia comprobada
- **THEN** el envío no contiene la sección de preferencias y el panel dice que están apagadas

#### Scenario: Una preferencia de proyecto apagada no va como dato
- **WHEN** en una sesión de `demo-alpha` con una preferencia del proyecto la persona escribe `/recall prefs off` y pregunta
- **THEN** el texto de la preferencia no está en ninguna parte del envío, tampoco en el bloque del proyecto, y la línea `context:` y `/context` la nombran como dejada fuera

#### Scenario: Memoria apagada
- **WHEN** la persona escribe `/recall off` y pregunta en una sesión de `demo-alpha`
- **THEN** el envío no contiene preferencias, arranque, bloque del proyecto, línea de memoria ni herramientas `memory.*`, y `/recall off` no envió nada

#### Scenario: Un skill con memoria de proyecto y la memoria apagada
- **WHEN** en una sesión de `demo-alpha` con `/recall off` la persona lanza un skill con un paso LLM `memory: project`
- **THEN** el skill se rechaza antes de enviar nada, ningún envío contiene `<<<MEMORIA`, y la salida dice que `/recall on` lo deja correr

#### Scenario: El estado sobrevive a /resume
- **WHEN** la persona apaga la memoria, cambia de sesión y vuelve con `/resume`
- **THEN** la memoria sigue apagada en esa sesión

### Requirement: Apagar las preferencias tras enviarlas las retira
Si la conversación remota de la sesión recibió una sección y la pregunta no envía ninguna, por el motivo que sea, la pregunta SHALL llevar en las instrucciones del harness una línea fija que dice que ya no valen; sin sección recibida, NO SHALL llevarla. Si envía una sección distinta de la última recibida, SHALL decir que la sustituye. `/recall prefs on` SHALL volver a enviar la sección entera.

#### Scenario: Apagar las preferencias tras enviarlas las retira
- **WHEN** una pregunta lleva una preferencia, la persona escribe `/recall prefs off` y hace dos preguntas más
- **THEN** las dos llevan la línea de retirada y ninguna lleva la sección, la línea `context:` de cada una la muestra, y tras `/recall prefs on` la pregunta siguiente lleva la sección entera y no la línea

#### Scenario: Sin sección enviada no hay retirada
- **WHEN** la persona apaga las preferencias antes de que ninguna pregunta de esa conversación las lleve, o tras `/new`
- **THEN** el envío no contiene la línea de retirada y la pantalla no dice que el proveedor las recibió

#### Scenario: Memoria apagada tras enviarla
- **WHEN** una pregunta de `demo-alpha` lleva una preferencia y la persona escribe `/recall off` y pregunta
- **THEN** el envío es la línea de retirada y la pregunta, sin ninguna nota, línea de memoria ni fila de procedencia

#### Scenario: Una preferencia que ya no existe se retira
- **WHEN** una pregunta lleva una preferencia global, la nota se borra o se edita fuera del harness y la persona vuelve a la sesión y pregunta con las preferencias encendidas
- **THEN** el envío no lleva la sección y sí la línea de retirada

#### Scenario: Una sección más pequeña sustituye a la anterior
- **WHEN** una pregunta lleva dos preferencias, una desaparece y la persona pregunta dos veces más
- **THEN** la primera de esas preguntas lleva la sección con la que queda y la línea de sustitución antes de ella, y la segunda solo la sección

#### Scenario: Solo cuenta lo que el proveedor pudo recibir
- **WHEN** la solicitud que llevó la sección falló antes de enviarse, o fue a una conversación remota distinta de la atada
- **THEN** la pregunta siguiente no lleva la línea de retirada

### Requirement: La persona ve qué memoria se envió
La línea `context:` de cada pregunta, el panel y `/status` SHALL contar las preferencias enviadas y omitidas, los bytes del arranque y las notas del proyecto, y `/context` SHALL mostrar la sección de preferencias y el bloque de arranque tal como se enviarían, salvo los marcadores.

#### Scenario: Lo que se ve es lo que se envía
- **WHEN** la persona escribe `/context` y después una pregunta en la misma sesión
- **THEN** la sección de preferencias y el bloque de arranque del envío son los que mostró `/context`, con los marcadores como única diferencia

#### Scenario: Procedencia sin texto
- **WHEN** una pregunta lleva una preferencia con un texto canario
- **THEN** el canario no aparece en ninguna columna de texto de la base de datos, y la procedencia de la solicitud lista la preferencia con su hash y su parte

## Purpose

Dejar que la persona enseñe algo al harness desde la conversación: `/remember TEXTO` (y `main.py memory remember TEXTO`) convierte lo que teclea en una nota nueva de `Memoria-CC/` con el formato de su sistema de memoria, se la muestra entera en la caja de las escrituras y la escribe solo si la aprueba. Sin envíos al proveedor.

## ADDED Requirements

### Requirement: Una nota dictada por la persona, escrita solo tras su caja

`/remember TEXTO` y `memory remember TEXTO` SHALL mostrar la nota entera, como el diff de un fichero nuevo, en la misma caja que las escrituras de la carpeta de trabajo, y SHALL escribirla solo con una aprobación `granted` contestada antes de caducar. Rechazar, no contestar, Ctrl+C con la caja abierta, contestar tarde o no tener un terminal interactivo SHALL NOT escribir nada. Ningún paso SHALL enviar nada al proveedor.

#### Scenario: Una nota aprobada es un fichero nuevo y nada más
- **WHEN** la persona escribe `/remember Prefiero respuestas breves con un diagrama de contexto` y aprueba la caja
- **THEN** la huella del vault es la de antes más exactamente un fichero, `Memoria-CC/feedback_<slug>-<id8>.md`, con los bytes que la caja mostró, y el proveedor no recibió nada

#### Scenario: Una caja no aprobada no escribe nada
- **WHEN** la caja se rechaza, caduca, se interrumpe con Ctrl+C o se muestra sin terminal interactivo
- **THEN** la huella del vault no cambia y queda una fila `not_approved` con la decisión

#### Scenario: En cada estilo de salida la caja muestra la nota entera
- **WHEN** la persona elige `/output concise`, `normal` o `explain` y escribe `/remember TEXTO`
- **THEN** la caja muestra cada línea de la nota y la línea `enters the context of …`; solo los campos técnicos de debajo cambian de forma, y un rechazo es siempre una línea entera, nunca plegada

#### Scenario: En una ventana de 80×24 Approve espera al final de la nota
- **WHEN** la nota tiene cerca de 3000 bytes y la ventana es de 80×24
- **THEN** Approve sigue desactivado hasta que el final de la nota ha estado en pantalla

#### Scenario: En pantalla completa se aprueba con sus botones
- **WHEN** la persona escribe `/remember TEXTO` en la pantalla completa y pulsa Approve
- **THEN** la nota se escribe y su fila dice que se aprobó con un botón

### Requirement: El formato del sistema de memoria de la persona, con procedencia

La nota SHALL llamarse `Memoria-CC/<type>_<slug>-<id8>.md`, con `type` ∈ {`feedback` (por defecto), `user`, `reference`, `project`}, y SHALL empezar con `type`, `machine`, `created`, `updated`, `tags` y `description` entre comillas, en ese orden, seguidos de `source: ai-harness`, `origin: owner`, `memory_id` y `run_id`. El lector de la memoria SHALL aceptarlo como válido. El cuerpo SHALL ser el texto de la persona, inertizado (requisito siguiente).

#### Scenario: Cada tipo con su prefijo
- **WHEN** la persona escribe `/remember --type user TEXTO`
- **THEN** el fichero se llama `Memoria-CC/user_<slug>-<id8>.md` y su frontmatter dice `type: user`

#### Scenario: La nota es byte a byte la de referencia
- **WHEN** se compone la nota sintética de referencia con su tipo, texto, proyecto, máquina, fecha y ejecución
- **THEN** sus bytes son los de `tests/fixtures/memory-remember/referencia.md` y su frontmatter no tiene ningún problema para `memory maintain`

#### Scenario: Una nota de proyecto entra en la siguiente pregunta de ese proyecto
- **WHEN** en una sesión de `demo-alpha` la persona aprueba un `/remember` y hace otra pregunta
- **THEN** el resumen del contexto cuenta una nota más que la pregunta anterior y el texto de la nota viaja con la pregunta, sin cambiar la regla de `project-context`

#### Scenario: Una nota global no entra en el contexto todavía
- **WHEN** la persona aprueba `/remember --global TEXTO` en una sesión de `demo-alpha`
- **THEN** la nota lleva `tags: []`, la caja lo dice y la siguiente pregunta no la lleva

### Requirement: Ninguna etiqueta ni enlace activo en el texto

En el título, `description` y el cuerpo, todo `#` SHALL escribirse como `&#35;`, todo `](` no seguido de `http://` o `https://` como `]&#40;`, y el `:` de un esquema distinto de http/https pegado a lo que sigue (`obsidian:`, `file:`, `javascript:`, `mailto:`, `data:`) como `&#58;`, después de escapar `&`. Las URL http(s) SHALL quedar tal cual. La caja SHALL mostrar el texto transformado, que es el que se escribe.

#### Scenario: Una etiqueta en el texto no archiva la nota en otro sitio
- **WHEN** la persona escribe `/remember texto #proyecto-b`
- **THEN** la nota dice `&#35;proyecto-b`, ningún `#` del cuerpo sigue a un blanco o al principio de una línea, y la caja muestra esa línea igual

#### Scenario: Un enlace a otro esquema o a una ruta del vault queda inerte
- **WHEN** el texto tiene `[x](obsidian://open?vault=v)`, `[x](file:///etc/passwd)`, `[x](javascript:alert(1))`, `[x](../Decisiones/otra.md)` o `ver obsidian://open`
- **THEN** el cuerpo no tiene ningún `](` que no siga con `http://` o `https://` ni ningún esquema distinto de http/https pegado a su `:`

#### Scenario: Un texto preparado no deshace la transformación
- **WHEN** el texto ya trae `&#35;tag`, `]&#40;obsidian://x`, `\#tag` o `x&#58;y`
- **THEN** su `&` se escribe `&amp;` y el cuerpo sigue sin etiquetas, enlaces activos ni esquemas

#### Scenario: Una URL http(s) queda como se escribió
- **WHEN** el texto tiene `https://example.com/a?b=c` y `[aquí](https://example.com/a?b=c)`
- **THEN** los dos aparecen sin cambios en la nota

### Requirement: La nota cabe entera en el recuerdo

El cuerpo de la nota, tal como lo verá el recuerdo (sin frontmatter, saneado y con los delimitadores neutralizados), SHALL ocupar como mucho `NOTE_MAX_BYTES` del recuerdo; si no, SHALL rechazarse con `too_large_for_recall` antes de la caja. Si la nota entra en el contexto de un proyecto, la caja SHALL decir `enters the context of <proyecto> (N of <tope> bytes)`. El recuerdo no cambia.

#### Scenario: Una nota que el recuerdo cortaría se rechaza
- **WHEN** la persona escribe 1400 `&` (7000 bytes una vez inertes)
- **THEN** se rechaza con `too_large_for_recall` sin caja, el mensaje nombra el tope y el vault no cambia

#### Scenario: La nota más grande que se acepta se recuerda entera
- **WHEN** se aprueba una nota cuyo cuerpo está justo por debajo del tope
- **THEN** el recuerdo la incluye sin recortarla

#### Scenario: La caja dice cuánto del contexto ocupa
- **WHEN** la persona escribe `/remember TEXTO` en una sesión de `demo-alpha`
- **THEN** la caja dice `enters the context of demo-alpha (N of 8192 bytes)`, con N los bytes que el recuerdo le dará, y con `HARNESS_MEMORY_CONTEXT_MAX_BYTES=4096`, `of 4096 bytes`

### Requirement: El texto es el que se tecleó

Las opciones SHALL ir solo al principio y `--` SHALL terminarlas; el resto de la línea SHALL tomarse tal cual se tecleó, sin quitar comillas ni juntar blancos, salvo los blancos que lo separan de las opciones. Un tabulador o un carácter invisible del texto SHALL seguir rechazándose con `invisible_in_note`.

#### Scenario: Las comillas y los blancos se conservan
- **WHEN** la persona escribe `/remember di "hola   mundo"  y ya` y aprueba
- **THEN** la caja y la nota tienen la línea `di "hola   mundo"  y ya`

#### Scenario: `--` termina las opciones
- **WHEN** la persona escribe `/remember -- --type no es una opción`
- **THEN** el texto de la nota es `--type no es una opción` y el tipo es `feedback`

### Requirement: `machine:` sale de una variable obligatoria

El valor de `machine:` SHALL ser el de `HARNESS_MEMORY_MACHINE`: entre 1 y 64 letras, dígitos, `.`, `_` o `-`, empezando por letra o dígito. Si falta o no cumple esa forma, el harness SHALL rechazar con `machine_not_set` o `machine_invalid` antes de mostrar ninguna caja, nombrando la variable. SHALL NOT usar el nombre del equipo ni el del usuario.

#### Scenario: Sin la variable no se muestra ni se escribe nada
- **WHEN** la persona escribe `/remember TEXTO` sin `HARNESS_MEMORY_MACHINE`
- **THEN** la respuesta es `refused: remember: machine_not_set` con el nombre de la variable, no se abre ninguna caja y el vault no cambia

### Requirement: Una credencial rechaza la nota

Un texto que contiene una credencial de un formato conocido (también partida por un carácter invisible) SHALL rechazarse con `credential_in_note` antes de mostrar ninguna caja; SHALL NOT escribirse enmascarado. Un texto vacío (`empty_text`), de más de 1500 caracteres (`text_too_long`) o con un carácter invisible, de control o bidireccional (`invisible_in_note`) SHALL rechazarse igual. Nada se corta en silencio.

#### Scenario: Un token de formato conocido rechaza la nota
- **WHEN** la persona escribe `/remember mi token es <token sintético>`
- **THEN** la respuesta es `refused: remember: credential_in_note`, no se abre ninguna caja, la respuesta no repite el token y el vault no cambia

#### Scenario: Un texto que no se mostraría tal cual se rechaza
- **WHEN** el texto tiene un tabulador, una marca bidireccional, un separador de línea U+2028 o un espacio de anchura cero
- **THEN** se rechaza con `invisible_in_note` sin caja

### Requirement: Nunca sustituye y queda confinada a `Memoria-CC/`

La nota SHALL escribirse solo directamente en `Memoria-CC/` de la raíz real del vault, como fichero nuevo que nunca sustituye a otro; la carpeta SHALL crearse solo si falta y solo tras la aprobación. Una nota con el mismo `memory_id` ya en la carpeta SHALL rechazarse con `duplicate_memory`, y un nombre ocupado, antes o mientras la caja estaba abierta, con `conflict`.

#### Scenario: La misma nota dos veces es un duplicado
- **WHEN** la persona aprueba `/remember TEXTO` y después escribe otra vez el mismo texto con otras mayúsculas y espacios
- **THEN** el segundo se rechaza con `duplicate_memory` sin caja y la primera nota conserva sus bytes

#### Scenario: Un nombre ocupado mientras la caja estaba abierta no se sustituye
- **WHEN** otro programa crea un fichero con el nombre de la nota mientras la caja está abierta y la persona aprueba
- **THEN** se rechaza con `conflict`, el fichero de ese programa conserva sus bytes y no queda ningún temporal

### Requirement: La escritura queda confinada a `Memoria-CC/`

Un `Memoria-CC/` que es un enlace, una unión, no es una carpeta o se llama igual con otras mayúsculas SHALL rechazarse con `unsafe_target`, también si cambia mientras la caja está abierta. Ningún texto SHALL poder sacar la escritura de la carpeta. El escritor del vault SHALL escribir solo en su lista cerrada de carpetas, `Decisiones/` y `Memoria-CC/`.

#### Scenario: Una carpeta enlazada hacia fuera se rechaza
- **WHEN** `Memoria-CC/` es un enlace simbólico a una carpeta fuera del vault, antes de la caja o puesto mientras estaba abierta
- **THEN** se rechaza con `unsafe_target` y la carpeta de fuera sigue vacía

#### Scenario: El escritor no escribe en otra carpeta
- **WHEN** se le pide escribir una nota en `Memoria/`, `projects/`, `Lecciones/`, `..` o una subcarpeta de `Memoria-CC/`
- **THEN** se rechaza con `unsafe_target` y el vault no cambia

### Requirement: Solo la persona la pide

`/remember` SHALL ser un comando de la conversación tecleado por la persona. Ninguna herramienta de la lista MCP ni de la carpeta de trabajo SHALL llamarse `remember`; un plan que la nombra SHALL rechazarse; una respuesta del proveedor, un resultado de herramienta o un fichero adjunto que dice `/remember` SHALL NOT escribir nada ni abrir ninguna caja.

#### Scenario: Una respuesta que dice /remember no escribe nada
- **WHEN** el proveedor contesta con líneas que empiezan por `/remember`
- **THEN** no se abre ninguna caja, el vault no cambia y `memory_notes` sigue vacía

#### Scenario: Lo que lee /agent y lo que contesta no escriben nada
- **WHEN** `/agent` lee un fichero de la carpeta de trabajo con líneas `/remember …` y su respuesta final también las tiene
- **THEN** no se abre ninguna caja de nota, el vault no cambia y `memory_notes` sigue vacía

#### Scenario: Unas líneas pegadas no aprueban la caja
- **WHEN** en el modo plano se pegan varias líneas, la segunda `/remember TEXTO` y las siguientes `y`, `s` o `approve`
- **THEN** la caja se abre, ninguna de esas líneas es el código que muestra la pantalla y no se escribe nada

#### Scenario: Un mensaje que dice «remember» va al agente y no escribe nada
- **WHEN** la persona escribe el mensaje `remember that prefiero respuestas breves`, sin `/`
- **THEN** el mensaje va al proveedor como cualquier otro, no se abre ninguna caja de nota, el vault no cambia y `/help` dice que solo `/remember` escribe una nota

#### Scenario: Un plan no puede nombrar remember
- **WHEN** un plan propone el paso `memory.remember` o `workspace.remember`
- **THEN** el lector de planes lo rechaza

### Requirement: Auditoría de cada intento sin texto

Cada intento SHALL dejar una fila en `memory_notes` con su superficie, sesión, tipo, `origin`, código, decisión, hash de la aprobación, estado y bytes. La ruta, el contenido escrito y el `memory_id` SHALL guardarse solo como HMAC con la clave local; ninguna columna SHALL contener el texto, la ruta ni el identificador en claro.

#### Scenario: Ninguna fila guarda texto ni ruta
- **WHEN** hay un intento aplicado, uno rechazado, uno con credencial y uno sin máquina
- **THEN** hay cuatro filas con su estado y código, y ningún valor contiene el texto, `Memoria-CC`, `feedback_`, `mem-`, la máquina ni la ruta del vault

### Requirement: Una escritura interrumpida queda incierta

Una escritura cortada por un proceso muerto SHALL quedar `uncertain` en el siguiente intento y SHALL NOT reintentarse. Un fallo después de empezar a publicar SHALL ser `uncertain`, nunca «no se escribió nada».

#### Scenario: Un fallo tras publicar es incierto
- **WHEN** la publicación de la nota empieza y algo falla después
- **THEN** el resultado es `uncertain`, la línea dice que nunca se vuelve a escribir sola y la fila queda `uncertain`

#### Scenario: Una escritura cortada queda incierta
- **WHEN** una fila está `applying` y su cerrojo no lo tiene ningún proceso vivo
- **THEN** el siguiente intento la marca `uncertain` y no escribe nada por ella

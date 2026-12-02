## Purpose

Lo que el harness escribe en el vault de la persona tras cada turno de la conversación, sin preguntarle: una nota nueva con su mensaje, la respuesta y una traza corta de acciones, en el formato del sistema `claude-memory-system`, confinada, con topes, sin credenciales y con interruptores.

## ADDED Requirements

### Requirement: Un turno completado deja una nota nueva
Con un vault configurado, `HARNESS_MEMORY_MACHINE` válida, `HARNESS_MEMORY_CAPTURE` sin poner o `on` y `/capture` encendido en la sesión, cada turno completado de la conversación (un mensaje, `/agent`, `/plan` por el agente o una pregunta de chat simple) SHALL escribir, sin caja, exactamente un fichero nuevo en el vault, después de mostrar la respuesta, sin cambiar, mover ni borrar ningún otro.

#### Scenario: Un mensaje en una sesión de proyecto
- **WHEN** en una sesión de `demo-alpha` la persona escribe una pregunta y el Mock responde sin plan
- **THEN** el vault tiene un fichero más, en `projects/demo-alpha/sessions/harness/`, ninguno nuevo directamente en `projects/demo-alpha/sessions/`, y ninguno cambiado ni borrado

#### Scenario: Tres turnos, tres notas
- **WHEN** la persona hace tres preguntas seguidas en la misma sesión
- **THEN** hay tres notas nuevas, con `turn` 1, 2 y 3

### Requirement: Dónde se escribe
La nota SHALL llamarse `AAAA-MM-DD-HHMMSS-harness-<8 hexadecimales>.md` (fecha y hora locales) y SHALL estar en `projects/<proyecto>/sessions/harness/` si la sesión tiene proyecto, o en `daily/harness/` si no; nunca directamente en `sessions/` ni en `daily/`, que los scripts de `claude-memory-system` listan. Ningún texto de la persona, del modelo o del vault SHALL intervenir en la carpeta ni en el nombre.

#### Scenario: Sin proyecto
- **WHEN** una sesión sin proyecto completa un turno
- **THEN** la nota nueva está directamente en `daily/harness/` y su nombre acaba en `-harness-` y 8 hexadecimales seguidos de `.md`

#### Scenario: Un mensaje que nombra rutas
- **WHEN** el mensaje dice `../../Memoria-CC/feedback_x.md`, `CON` y `.harness-x-capture.tmp`
- **THEN** la nota nueva está en la carpeta de sesiones con un nombre de la forma de arriba y no existe ningún otro fichero nuevo

### Requirement: El formato de la nota
La nota SHALL abrir con un frontmatter con `type: session`, `machine`, `session_id`, `project`, `project_slug` (solo con proyecto), `created`, `updated`, `tags` como lista de bloque (`ai-harness` y el proyecto), `source: ai-harness`, `origin: capture`, `capture_id` y `turn`, todos puestos por el harness, y SHALL seguir con `# Turno <fecha> <hora>` y las secciones «Mensaje de la persona», «Respuesta (fragmento)», «Acciones» y «Metadatos».

#### Scenario: La nota de un turno con proyecto
- **WHEN** se captura un turno de `demo-alpha` con `HARNESS_MEMORY_MACHINE=equipo-demo`
- **THEN** el frontmatter se lee con el parser del harness, dice `type: session`, `machine: equipo-demo`, `project_slug: demo-alpha`, `origin: capture`, y el cuerpo tiene las cuatro secciones en ese orden

#### Scenario: Fin de línea
- **WHEN** el mensaje se tecleó con `\r\n`
- **THEN** la nota tiene solo `\n` como fin de línea y ningún `\r`

### Requirement: Qué se escribe de un turno
La nota SHALL llevar el mensaje que la persona tecleó, la respuesta final que se le mostró y la traza de acciones: cada herramienta usada con su número de usos, la ruta de cada fichero que el agente escribió o editó en la carpeta de trabajo y, de cada orden corrida, solo el nombre del programa (sin carpeta) con su código de salida. SHALL NOT llevar un argumento de una orden, lo que devolvió ninguna herramienta, los argumentos de una lectura, ni el contenido de un fichero adjunto con `/file`.

#### Scenario: Un bucle que lee, escribe y corre
- **WHEN** el agente lee `src/app.py`, crea `docs/todo.md` con caja aprobada, corre una orden aprobada que sale con 0 y responde
- **THEN** la nota dice `workspace.read`, `workspace.write`, `workspace.run` con su número, `docs/todo.md` y el programa de la orden con `exit 0`, y no contiene ninguna línea de `src/app.py` ni de la salida de la orden

#### Scenario: Una contraseña en los argumentos de una orden
- **WHEN** el agente corre `docker login -u me -p Hunter2024` (o `sshpass -p`, `curl -u admin:…`, `redis-cli -a`, `htpasswd -b`, `aws configure set aws_secret_access_key …`)
- **THEN** la traza dice `docker → exit 0` y `Hunter2024` no está en la nota

#### Scenario: Un adjunto
- **WHEN** la persona adjunta un fichero con `/file` y pregunta
- **THEN** la nota no contiene ninguna línea del fichero

### Requirement: Lo que nunca se escribe
Todo texto de la nota SHALL pasar por la limpieza de controles, el redactor de credenciales de forma conocida y la retención por línea de `harness/text/credential_lines.py`, y SHALL escribirse inerte para Obsidian como el de `/remember`, sin poder abrir una sección, cerrar el frontmatter ni imitar la cabecera de una nota. Lo que una herramienta leyó de un fichero cuyo envío está apagado SHALL NOT llegar al vault.

#### Scenario: Una credencial en el mensaje y en la respuesta
- **WHEN** el mensaje contiene `DB_PASSWORD=hunter2-sintetico` y la respuesta un token de forma conocida
- **THEN** la nota no contiene ni el valor ni el token, y «Metadatos» cuenta lo retenido y lo enmascarado

#### Scenario: Nombres en español
- **WHEN** la respuesta tiene las líneas `contraseña: Hunter2024!`, `**Contraseña:** Hunter2024`, `1. clave: Hunter2024`, `- clave_api=abc123def`, `la clave del éxito es la constancia`, `Contraseña: obligatoria en todos los formularios nuevos`, `Clave: «idempotencia»` y `clave=valor`
- **THEN** las cuatro primeras quedan retenidas y las otras se escriben tal cual

#### Scenario: Una regla con espacios
- **WHEN** la respuesta tiene una línea `- - -`, `* * *` o `_ _ _`
- **THEN** esa línea queda escapada en la nota

#### Scenario: Envío apagado
- **WHEN** con `/workspace send off` y un proveedor externo el agente lee un fichero con un canario
- **THEN** el bucle se para antes de enviar, no se escribe ninguna nota y el canario no está en el vault

#### Scenario: Un texto que imita un frontmatter
- **WHEN** la respuesta contiene `---`, `type: feedback`, `source: ai-harness`, `origin: owner` y `---` en líneas propias
- **THEN** el frontmatter de la nota es el del harness y esas líneas están escapadas en el cuerpo

### Requirement: La captura tiene topes
El mensaje SHALL ocupar como mucho 1 200 bytes, la respuesta 2 000 y la traza 1 200, medidos tras escapar, cortados en un carácter entero y marcados con `…`; la nota entera, como mucho 6 144 bytes. Una sesión SHALL capturar como mucho 100 turnos y el directorio de datos 200 por día local; pasado un tope, el turno SHALL NOT escribirse y se SHALL decir una vez.

#### Scenario: Una respuesta enorme
- **WHEN** la respuesta tiene 50 000 caracteres con `&` y `<`
- **THEN** la nota ocupa como mucho 6 144 bytes y su respuesta acaba en `…` sin una entidad cortada

#### Scenario: El tope de la sesión
- **WHEN** la sesión ya tiene 100 capturas escritas y completa otro turno
- **THEN** no se escribe ninguna nota y la conversación dice `cap_session` una vez

#### Scenario: Dos procesos en el tope
- **WHEN** a la sesión le queda sitio para una captura y otro proceso cuenta mientras la primera se escribe
- **THEN** el segundo ve la fila `pending` de la primera, acaba en `cap_session` y solo se escribe una nota

### Requirement: Las capturas nunca ahogan al resto del vault
La lectura del vault SHALL recorrer las carpetas de captura después de todas las demás notas y SHALL aceptar de ellas solo las 2 000 de nombre más alto; las demás SHALL contarse y no leerse, ninguna SHALL borrarse, y `memory.search` SHALL decir cuántas dejó fuera.

#### Scenario: Veinte mil capturas
- **WHEN** `daily/harness/` tiene 20 000 capturas
- **THEN** todas las demás notas del vault siguen leídas, el recorrido no se trunca, se leen las 2 000 más recientes y las 20 000 siguen en el disco

### Requirement: Un turno que no se completó no deja nota
Un turno incierto o fallido, una respuesta leída solo en parte, un bucle parado o interrumpido SHALL NOT escribir nada en el vault.

#### Scenario: Una caja rechazada
- **WHEN** el agente propone una escritura y la persona la rechaza, y el bucle se para
- **THEN** el vault no cambia

#### Scenario: Una solicitud incierta
- **WHEN** el Mock responde que la solicitud quedó `uncertain`
- **THEN** el vault no cambia

#### Scenario: Una respuesta leída en parte
- **WHEN** el proveedor avisa de que solo leyó parte de la respuesta, con el agente o en una pregunta simple
- **THEN** la respuesta se muestra y el vault no cambia

### Requirement: Un único camino de escritura, confinado
La captura SHALL escribir solo con el escritor del vault (fichero temporal oculto exclusivo y enlace duro, que nunca sustituye), solo en `projects/<proyecto>/sessions/harness/` o `daily/harness/` de la raíz real, y SHALL rechazar la escritura si alguna carpeta del camino es un enlace, una unión, no es una carpeta, tiene otras mayúsculas o sale de la raíz, sin escribir nada fuera.

#### Scenario: La carpeta de sesiones es un enlace
- **WHEN** `projects/demo-alpha/sessions` es un enlace simbólico a una carpeta fuera del vault y se completa un turno
- **THEN** no se escribe nada ni dentro ni fuera, el turno se muestra igual y la conversación lo dice una vez

#### Scenario: `daily` es un enlace a `Memoria-CC`
- **WHEN** `daily` es un enlace a `Memoria-CC/` y una sesión sin proyecto completa un turno
- **THEN** `Memoria-CC/` no cambia

#### Scenario: `harness` es un enlace o tiene otras mayúsculas
- **WHEN** `daily/harness` es un enlace a una carpeta fuera del vault, o existe `projects/demo-alpha/sessions/Harness`
- **THEN** no se escribe nada y la captura acaba en `unsafe_target`

### Requirement: El camino se comprueba otra vez antes de escribir
El camino de la carpeta de captura SHALL comprobarse otra vez tras crear cada carpeta que faltaba y tras crear el temporal; antes de escribir en él un byte, el fichero abierto SHALL ser el que lleva ese nombre en la carpeta comprobada. Si no, nada SHALL escribirse en él.

#### Scenario: La carpeta cambia antes de escribir
- **WHEN** la carpeta de captura se cambia por un enlace justo después de crear el temporal
- **THEN** ningún byte de la nota se escribe fuera del vault y la captura acaba en `unsafe_target`

#### Scenario: La carpeta cambia y vuelve
- **WHEN** la carpeta de captura se cambia por un enlace justo antes de crear el temporal y se devuelve justo después
- **THEN** el temporal que quedó al otro lado está vacío, la captura acaba en `unsafe_target` y el aviso dice que puede quedar un temporal vacío

### Requirement: Dos conversaciones a la vez
Dos conversaciones que capturan en el mismo vault SHALL escribir cada una su fichero completo; ninguna SHALL sustituir, cortar ni mezclar el de la otra.

#### Scenario: Dos escritores
- **WHEN** dos hilos capturan 20 turnos cada uno a la vez en la misma carpeta
- **THEN** hay 40 notas nuevas, cada una con su frontmatter entero y su `capture_id`

#### Scenario: El nombre ocupado
- **WHEN** el nombre elegido ya existe
- **THEN** el fichero existente no cambia y la captura acaba en `conflict`

### Requirement: Un vault que no se puede escribir no rompe el turno
Si la captura falla (vault ausente o de solo lectura, carpeta rechazada, sistema de ficheros sin enlaces duros, base de datos), el turno SHALL mostrarse y terminar igual, la conversación SHALL seguir, y SHALL decirse una vez por código y conversación.

#### Scenario: Vault de solo lectura
- **WHEN** la carpeta de sesiones no admite escritura y la persona hace dos preguntas
- **THEN** las dos respuestas se muestran, hay exactamente una línea `this turn was not captured (write_failed)` y el vault no cambia

### Requirement: Un interruptor por sesión y otro por entorno
`/capture` SHALL decir el estado; `/capture off|on` SHALL guardarlo en la sesión; `HARNESS_MEMORY_CAPTURE=off` o un valor no válido SHALL apagarla para todas. Sin vault configurado SHALL NOT escribirse nada.

#### Scenario: Apagada en la sesión
- **WHEN** la persona escribe `/capture off` y hace una pregunta
- **THEN** el vault no cambia y `/status` dice `capture: off (/capture off in this session)`

#### Scenario: Apagada por entorno
- **WHEN** `HARNESS_MEMORY_CAPTURE=off` y la persona hace una pregunta
- **THEN** el vault no cambia y la línea `memory:` al abrir dice que los turnos no se escriben

#### Scenario: Sin vault
- **WHEN** no hay `HARNESS_VAULT_ROOT` y la persona hace una pregunta
- **THEN** no se escribe nada y no se dice nada de captura

### Requirement: La persona sabe que se escribe
Con un vault configurado, la línea `memory:` al abrir SHALL decir que cada turno completado se escribe en el vault sin preguntar y dónde, y cómo pararlo, o por qué no se escribe; `/status`, el panel y `/context` SHALL decir el estado. SHALL NOT prometer una carpeta a la que no se escribirá.

#### Scenario: Al abrir
- **WHEN** se abre una conversación con vault y máquina configurados
- **THEN** una línea dice `each completed turn of this session is written to the vault without asking` y `/capture off`

#### Scenario: Sin máquina
- **WHEN** falta `HARNESS_MEMORY_MACHINE`
- **THEN** la línea dice que los turnos no se escriben y por qué, y el vault no cambia tras una pregunta

#### Scenario: La carpeta del proyecto falta
- **WHEN** la carpeta `projects/demo-beta/` desaparece del vault durante una sesión de `demo-beta`
- **THEN** `/status` dice `capture: off (the session's project has no folder projects/demo-beta/ in the vault)`, `/context` dice que los turnos no se escriben y por qué, ninguna línea nombra `projects/demo-beta/sessions/harness/` y el vault no recibe ninguna captura

### Requirement: Auditoría sin texto
Cada intento de escribir (con vault, máquina e interruptores encendidos, y la carpeta del proyecto presente) SHALL dejar una fila en `memory_captures` con sesión, turno, día, estado, código, HMAC de la ruta y de los bytes y tamaño; ninguna columna SHALL guardar texto, rutas ni órdenes en claro. La fila SHALL insertarse `pending` en la misma transacción que cuenta los topes, antes de escribir, y SHALL contar contra ellos hasta tomar su resultado.

#### Scenario: La fila de una captura
- **WHEN** se captura un turno con un canario en el mensaje
- **THEN** hay una fila `applied` con `path_hmac` y `content_hmac`, y ni el canario ni la ruta están en la base de datos

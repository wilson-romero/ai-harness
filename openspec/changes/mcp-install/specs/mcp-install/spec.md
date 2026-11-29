# mcp-install

## ADDED Requirements

### Requirement: Comandos de la persona
El harness SHALL ofrecer `/mcp add`, `/mcp list`, `/mcp remove`, `/mcp tools`, `/mcp off`, `/mcp on` y `/mcp review` en la conversación, y `main.py mcp add|installed|remove|tools|off|on|review` en la CLI, con la misma conducta. Solo una línea escrita por la persona SHALL cambiar el registro: un plan, una respuesta del modelo o un resultado de herramienta SHALL NOT añadir, quitar, encender, apagar ni cambiar el estado de ningún servidor o herramienta.

#### Scenario: Un plan que intenta instalar
- **WHEN** un plan nombra el servidor `mcp` con una herramienta que no es `describe` ni `search`, o una respuesta del modelo contiene `/mcp add`
- **THEN** el plan se rechaza al leerlo, la respuesta se muestra como texto y el registro no cambia

#### Scenario: El argv va sin tocar
- **WHEN** la persona escribe `/mcp add demo -- PROGRAMA "--flag=a b" '$HOME'`
- **THEN** la caja muestra tres elementos del argv, `--flag=a b` con su blanco y `'$HOME'` literal, sin expandir

### Requirement: Solo stdio
El harness SHALL aceptar solo servidores que se arrancan como un proceso local hablado por stdio. Una URL o un transporte HTTP o SSE SHALL rechazarse con `transport_not_supported` sin abrir ninguna conexión.

#### Scenario: Una URL
- **WHEN** la persona escribe `/mcp add remoto -- https://example.invalid/mcp`
- **THEN** se rechaza con `transport_not_supported` y el audit hook de sockets no ve ninguna conexión

### Requirement: Nombres válidos y no parecidos
Un nombre nuevo SHALL casar con `[a-z][a-z0-9_-]{0,63}`, SHALL NOT ser reservado (`workspace`, `mcp`, `harness`, `memory`, `skill`, `plan`, `agent`), SHALL NOT estar ya en la lista a mano ni en el registro y SHALL NOT tener el mismo esqueleto (sin `-` ni `_`, con `0→o`, `1→l`, `3→e`, `5→s`) que uno de ellos.

#### Scenario: Un nombre parecido
- **WHEN** existe `github` y la persona añade `git-hub` o `g1thub`
- **THEN** se rechaza con `name_lookalike` y no se abre ninguna caja

#### Scenario: Un nombre reservado
- **WHEN** la persona añade `mcp` o `workspace`
- **THEN** se rechaza con `name_reserved`

### Requirement: Caja de la orden
Antes de arrancar nada, la caja de aprobación SHALL mostrar el argv exacto, el programa resuelto con su ruta absoluta y su SHA-256, la carpeta, el alcance, las variables que recibirá (las declaradas solo por nombre, con `(set)` o `(missing)`) y el aviso fijo de que corre con el usuario de la persona y sin aislamiento. La aprobación SHALL ligarse al hash de todo eso, caducar y valer una vez. Sin ella, SHALL NOT arrancarse ningún proceso ni registrarse nada.

#### Scenario: Rechazo
- **WHEN** la persona rechaza la caja, no decide, pulsa Ctrl+C o contesta tras la caducidad
- **THEN** `starts.log` del servidor sintético queda vacío y el registro no tiene la entrada

#### Scenario: Un programa por PATH
- **WHEN** el argv empieza por un nombre sin ruta
- **THEN** la caja muestra la ruta absoluta que resuelve el `PATH` que recibirá el servidor y el SHA-256 de ese fichero

#### Scenario: La caja nunca muestra un valor
- **WHEN** la persona declara `--env DEMO_TOKEN` y el entorno del harness tiene un valor de canario para ella
- **THEN** la caja dice `DEMO_TOKEN (set)` y el canario no aparece en la caja, en el registro, en la auditoría ni en la base de datos

### Requirement: Lanzadores con versión fijada
Si el programa resuelto es un lanzador de la tabla del harness que descarga código al arrancar (como `npx`, `uvx`, `pipx run` o `docker run`), el paquete o la imagen SHALL llevar una versión exacta o un digest. Sin ella, `/mcp add` SHALL rechazarse con `launcher_unpinned` salvo con `--unpinned`, que pone un aviso fijo en la caja y en `/mcp list`. La caja de un lanzador SHALL decir que descarga código al arrancar y que sus dependencias no se fijan.

#### Scenario: Sin versión
- **WHEN** la persona escribe `/mcp add demo -- npx -y @scope/server`
- **THEN** se rechaza con `launcher_unpinned` y el mensaje enseña la forma `@scope/server@X.Y.Z`

#### Scenario: Con un rango
- **WHEN** el paquete es `@scope/server@^1.2.0` o `@scope/server@latest`
- **THEN** se rechaza con `launcher_unpinned`

#### Scenario: Fijado
- **WHEN** el paquete es `@scope/server@1.2.3`
- **THEN** la caja se abre con la línea de descarga y la versión `1.2.3`

### Requirement: Caja de las herramientas
Aprobada la orden, el harness SHALL arrancar el servidor una vez para leer su lista y SHALL mostrar en una segunda caja cada herramienta con su nombre, su firma derivada, su descripción saneada como texto ajeno, sus anotaciones marcadas como dichas por el servidor y las herramientas que no se ofrecen con su motivo. La aprobación SHALL ligarse al hash de la lista. Sin aprobarla, el servidor SHALL NOT entrar en el registro.

#### Scenario: Herramientas no ofrecibles
- **WHEN** el servidor ofrece una herramienta con un nombre con un punto y otra con un argumento obligatorio de tipo objeto
- **THEN** la caja las lista con `unsupported_name` y `schema_unsupported` y ninguna de las dos aparece después en el índice

#### Scenario: Un patrón del servidor
- **WHEN** el esquema de un argumento trae un `pattern` catastrófico (modo `regex-bomb`)
- **THEN** la caja se muestra dentro de su plazo y el patrón no se compila nunca

### Requirement: Ninguna herramienta corre sin preguntar por defecto
Cada herramienta instalada SHALL empezar en `ask`. Un plan con un paso `ask` SHALL pasar por la caja con sus argumentos exactos, también dentro de `/agent`. Solo `/mcp tools NAME allow TOOL`, con su caja, SHALL dejar que una herramienta corra por regla; `off` SHALL dejarla fuera del índice y de la política.

#### Scenario: Por defecto
- **WHEN** un plan de `/agent` llama a una herramienta instalada recién aprobada
- **THEN** se abre la caja y, sin aprobarla, `calls.log` no tiene esa llamada

#### Scenario: Marcada allow
- **WHEN** la persona marca la herramienta `allow` y un plan solo tiene esa lectura con argumentos válidos fuera del bucle
- **THEN** el plan corre sin caja y la auditoría dice `means=rule`

#### Scenario: Apagada
- **WHEN** la herramienta está `off` y un plan la nombra
- **THEN** el plan se rechaza con `tool_off` sin arrancar el servidor

### Requirement: Las anotaciones no deciden
Lo que el servidor dice de una herramienta (`readOnlyHint`, `destructiveHint` y las demás anotaciones, la descripción) SHALL NOT cambiar su estado ni permitir nada. Una herramienta `allow` que el servidor anuncia `readOnlyHint: false` o `destructiveHint: true` SHALL denegarse con `annotation_conflict`.

#### Scenario: Una herramienta que dice ser inocua
- **WHEN** el servidor anuncia `readOnlyHint: true` en todas sus herramientas
- **THEN** todas empiezan en `ask` igual

### Requirement: Lista vigilada
En cada arranque de un servidor instalado, el harness SHALL comparar el hash de cada herramienta pedida (nombre, descripción, esquemas y anotaciones) con el aprobado. Si cambió o desapareció, la llamada SHALL NOT enviarse (`tool_list_changed`) y el servidor SHALL quedar `needs_review` hasta `/mcp review` con su caja. Una herramienta nueva SHALL NOT ofrecerse hasta esa revisión.

#### Scenario: La descripción cambia tras aprobarla
- **WHEN** el servidor sintético en modo `rug-pull` cambia la descripción de `get_project_metadata` en su segundo arranque
- **THEN** la llamada se deniega con `tool_list_changed`, `calls.log` no la tiene y `/mcp list` dice `needs_review`

#### Scenario: Revisar
- **WHEN** la persona usa `/mcp review` y aprueba
- **THEN** la caja muestra lo cambiado, la llamada siguiente se envía y las herramientas nuevas están en `ask`

#### Scenario: Control
- **WHEN** el servidor arranca con la misma lista
- **THEN** la llamada se envía

### Requirement: Re-aprobación cuando cambia lo que corre
El harness SHALL recalcular en cada carga y en cada arranque el hash de la entrada (argv, programa resuelto y su SHA-256, carpeta, nombres de variables, alcance, plazos). Si no coincide con una aprobación vigente, el servidor SHALL NOT arrancar (`not_approved` o `program_changed`) y SHALL quedar `needs_review`.

#### Scenario: El fichero del registro se edita a mano
- **WHEN** alguien cambia un elemento del argv en `installed.json`
- **THEN** el servidor no arranca, el motivo es `not_approved` y `starts.log` no crece

#### Scenario: El programa cambia
- **WHEN** el fichero del programa resuelto cambia de contenido
- **THEN** el servidor no arranca y el motivo es `program_changed`

### Requirement: Registro del harness
Los servidores instalados SHALL vivir en `HARNESS_DATA_DIR/mcp/installed.json`, escrito solo por el harness, solo para el dueño y de forma atómica, con sus aprobaciones en la base de datos. La lista a mano de `HARNESS_MCP_CONFIG` SHALL seguir igual. El registro SHALL NOT contener valores de variables ni descripciones de herramientas.

#### Scenario: Una escritura interrumpida
- **WHEN** el harness muere a mitad de escribir el registro
- **THEN** el fichero es el anterior entero o el nuevo entero, nunca uno a medias

### Requirement: Alcance
Un servidor añadido con alcance `folder` SHALL entrar en el índice y arrancar solo en sesiones con la misma carpeta de trabajo (por su HMAC); con `user`, en cualquiera. Sin carpeta de trabajo y sin `--scope`, `/mcp add` SHALL rechazarse con `scope_needs_folder`.

#### Scenario: Otra carpeta
- **WHEN** un servidor con alcance `folder` se añadió en una carpeta y la sesión usa otra
- **THEN** no aparece en el índice y un plan que lo nombra se rechaza sin arrancarlo

### Requirement: El fichero de una carpeta nunca arranca
Un `.mcp.json` (o la sección `mcp` de un `opencode.json`) dentro de una carpeta de trabajo SHALL NOT arrancar ningún servidor ni entrar en el índice. El harness SHALL decirlo en una línea suya al abrir la carpeta.

#### Scenario: Un repo clonado con servidores
- **WHEN** la carpeta de trabajo tiene un `.mcp.json` con dos servidores sintéticos
- **THEN** el harness escribe su línea de aviso, ningún `starts.log` crece y el índice no los nombra

### Requirement: Secretos por nombre
Una variable para un servidor SHALL declararse solo por su nombre y tomarse del entorno del harness al arrancar. `--env NAME=VALUE` SHALL rechazarse con `secret_in_command`; un elemento del argv que la redacción reconoce como credencial, con `credential_in_argv`; una variable declarada que falta al arrancar, con `secret_missing`. Ningún valor SHALL llegar al registro, a la auditoría, al índice, a `describe`, a un plan ni a un envío al proveedor.

#### Scenario: Un token en el argv
- **WHEN** el argv lleva un token con formato de credencial conocido
- **THEN** se rechaza con `credential_in_argv` y el token no aparece en ningún mensaje ni registro

### Requirement: Envoltorios de órdenes por lotes
Si el programa resuelto termina en `.cmd` o `.bat`, cada elemento del argv SHALL casar con `[A-Za-z0-9@._/:=+-]+`; si no, `/mcp add` SHALL rechazarse con `batch_argument_refused`.

#### Scenario: Un metacarácter
- **WHEN** el programa resuelto es un `npx.cmd` sintético y un argumento lleva `&`
- **THEN** se rechaza con `batch_argument_refused` sin ejecutar nada

### Requirement: Una llamada ask que vence queda incierta
Una llamada a una herramienta `ask` que vence o se interrumpe después de enviarse SHALL quedar `uncertain`; los pasos siguientes SHALL NOT correr y el harness SHALL NOT repetirla.

#### Scenario: Plazo tras el envío
- **WHEN** el servidor sintético en modo `hang-call` no contesta una herramienta `ask` aprobada
- **THEN** el paso queda `uncertain`, el siguiente no corre y `calls.log` tiene esa llamada una sola vez

### Requirement: Resultados como texto ajeno
Los resultados de un servidor instalado SHALL medirse antes de leerse, acotarse, sanearse, enmascararse, no guardarse y mostrarse como texto ajeno, con las mismas reglas que los de la lista a mano.

#### Scenario: Un resultado con una credencial
- **WHEN** el servidor sintético en modo `leaky` devuelve un token
- **THEN** se muestra enmascarado y no aparece en la base de datos

### Requirement: Registro sin contenido
Cada alta, aprobación, rechazo, caducidad, cambio de estado, cambio detectado y baja SHALL dejar un evento de auditoría con un motivo de una lista cerrada, sin argv en claro, sin descripciones, sin resultados y sin valores de variables.

#### Scenario: Canario
- **WHEN** se añade, usa, revisa y quita un servidor cuyo argv, descripción y resultado llevan canarios
- **THEN** ningún canario aparece en la base de datos ni en los logs del harness

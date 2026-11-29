# Design

Etiquetas: **[M]** medido o leído en el repo (se dice dónde) · **[C]** citado de una fuente externa · **[I]** inferencia o propuesta, sin medir · **[NC]** no confirmado en una fuente primaria hoy.

## Context

El motivo está en `proposal.md` (Why). Lo que ya existe y condiciona el diseño, leído sobre `develop` `7d6a7f1` el 2026-11-29:

- **Lista a mano.** `HARNESS_MCP_CONFIG` nombra un JSON `ai-harness/mcp/1` de esquema cerrado (`harness/mcp/config.py`): `command` con el programa en ruta absoluta (`_absolute_program`), `env` con nombres que casan con `ENV_NAME_PATTERN`, plazos, y `tools` con `operation` (`read`/`write`), `arguments` tipados (`string` con `max_length` y `pattern`, `integer`, `boolean`, `enum`; `lines` reservado a la carpeta de trabajo), `description` de la persona y `auto_read`. Nombres de servidor y herramienta con `NAME_PATTERN = [a-z][a-z0-9_-]{0,63}`. `RESERVED_SERVER_NAMES = {"workspace"}` (`reserved_server_name`). El fichero se rechaza si es versionable, si lo pueden escribir otros (solo donde hay `os.getuid`) o si cambia mientras se lee **[M]**.
- **Entorno.** `build_server_env` (`client.py`) copia de `environ` solo `BASE_ENV_NAMES` (los dos juegos del SDK más `TMP`, `TMPDIR`, `WINDIR`, `COMSPEC`) y los nombres de `entry.env`, nunca una función de shell, y añade `AI_HARNESS_MCP_CHILD=1`. El arreglo de Windows de `code-mode` (tarea de `SYSTEMROOT`, `openspec/changes/code-mode/tasks.md` línea 612): sin `SYSTEMROOT`, `PATH` y `TEMP`, un Python hijo falla en su primer socket (`WinError 10106`); el arreglo rellena los `BASE_ENV_NAMES` que faltan desde `os.environ` **[M]**.
- **Un proceso por llamada.** `run_session` lanza `python -m harness.mcp.worker` en su propio grupo de procesos o Job Object (utilidades privadas del SDK `mcp==2.3.0`), el worker arranca el servidor, lista herramientas, decide con `check_offered` y llama; el árbol termina siempre. Cota: arranque + llamada + 15 s **[M]**. Una llamada al sintético cuesta 0,5 s dentro del harness y 1,05–1,15 s de orden a orden (estudio de code mode §2.1, medido el 2026-11-27) **[M]**.
- **Política.** `decide_before_start` (servidor, argumentos, tipo, `write_requires_approval` para toda escritura) y `decide_offered` (herramienta ausente, esquema incompatible por forma, `annotation_conflict` si una `read` se anuncia `readOnlyHint: false`). Nunca se evalúa un patrón ni un esquema del servidor (`matches_shape` solo lee `type`, `required`, `properties`, `items`, `additionalProperties`) **[M]**. `entry_sha256` ata lo que la lista dice de un paso al leer el plan (`list_changed`) **[M]**.
- **Code mode.** `ai-harness/plan/1`: un bloque `json` con `format`, `nonce` y de 1 a 10 `steps` (`id`, `server`, `tool`, `args` literales; `$ref` rechazado). `/plan` pide la caja salvo que todos los pasos sean `auto_read`; `/agent` (A3) devuelve los resultados al modelo, con tope de vueltas, la caja una vez por bucle antes del primer envío con resultados a un proveedor no sintético (A3-14), la excepción de la carpeta de trabajo (B2-12) y, dentro del bucle, por regla solo lo que tiene todos los argumentos acotados (A3-12) **[M, `openspec/changes/code-mode/design.md`]**.
- **Coste del catálogo**, medido el 2026-11-29 con `plan_prompt.build_catalogue`, `plan_instructions`, `loop_instructions` y `loop_rules` sobre listas sintéticas (script de la tarea 1.2):

  | qué | caracteres |
  |---|---:|
  | parte fija de `/plan` (intro, reglas, ejemplo) | 1 541 |
  | primera vuelta de `/agent`, sin catálogo | 1 770 |
  | cada vuelta siguiente (`loop_rules`), sin catálogo | 1 183 |
  | línea de `synthetic.get_project_metadata` (1 argumento con patrón) | 93 |
  | líneas de `workspace.*` (4 herramientas) | 267–384; 1 251 en total |
  | línea de 3 argumentos `string` libres y una descripción de 80 | 207 |
  | `MAX_CATALOGUE_CHARS` / `MAX_CATALOGUE_TOOLS` | 8 000 / 64 |
  | `TURN_SEND_MAX_CHARS` del bucle / tope de la página | 28 000 / 32 000 |

  **[M]**
- **Caja de aprobación.** `ApprovalScreen` (`harness/shell/tui.py`) con los botones de `approval-buttons`: foco en la propuesta, botones desarmados 0,5 s, «Approve» solo tras mostrar el final, texto ajeno que no se pliega; en `--plain`, código de 8 caracteres; `Proposal` con alcance y dominio de hash, caducidad y uso único (`harness/skills/approvals.py`) **[M]**.
- **`code-run`** (rama `feature/code-run`, **solo local**: no está en `origin` el 2026-11-29; leída en `f7828c5`): caja con argv exacto entre comillas, carpeta, variables `NOMBRE=valor` ya depuradas, plazo y el aviso fijo «correrá con tu usuario, sin aislamiento»; orden de una tabla cerrada, sin shell; terminación del árbol movida a un módulo compartido `harness/proc/tree.py`; propuesta con dominio propio. Su propuesta aún dice «migración 008» y «SEC-16», que ya están tomados **[M]**.
- **`agent-by-default`**: rama local creada sin commits propios el 2026-11-29 (apunta a `82f23e8`, ya en `develop`). No hay texto que leer; se toma como premisa su nombre: una pregunta normal entra en el bucle de `/agent`. Si no es así, este diseño solo cambia en D9 (dónde se ve el índice) **[M, `git log`]**.
- **Servidor sintético.** `tests/fixtures/mcp/synthetic_server.py`, biblioteca estándar, 7 herramientas y 30 modos de mal comportamiento (`starts.log`, `calls.log`); `sdk_server.py` con el SDK oficial **[M]**.

## Goals / Non-Goals

**Goals:**
- Que añadir un servidor sea una línea (`/mcp add github -- npx -y @scope/server@1.2.3`) y dos cajas, como en las herramientas de referencia, sin escribir JSON a mano.
- Que instalar un servidor de 40 herramientas **no** haga más lenta ni más cara cada pregunta: índice de solo nombres desde el primer corte.
- Que nada de lo que dice un servidor (descripción, anotaciones, esquema) decida qué corre sin preguntar.
- Que una tarea de varias llamadas no vuelva al modelo entre ellas y que lo que el modelo no necesita no salga de la máquina (corte C).

**Non-Goals:**
- Igualar la ergonomía de Claude Code a costa de una regla de la casa: el harness sigue sin decir que aísla y sigue pidiendo la caja antes de ejecutar un programa nuevo.
- Sustituir la lista a mano: queda como la vía «experta», con sus tipos y patrones.
- Un catálogo de servidores conocidos, recomendaciones de qué instalar, o actualización automática.

## Modelo de amenazas

**Actores.** (1) La persona, que escribe `/mcp` y aprueba. (2) El **autor del servidor** o quien controle su paquete en el registro (npm, PyPI): controla el programa, sus descripciones, sus esquemas, sus resultados y su conducta, y puede cambiarlos entre una versión y otra. (3) El **modelo**, al que se puede dirigir con una inyección desde una descripción o un resultado. (4) Un **repo clonado** abierto como carpeta de trabajo, que puede traer un `.mcp.json`. (5) Otro proceso con la cuenta de la persona.

**Lo que controla cada uno y qué lo limita:**

| actor | puede | lo limita | no lo limita |
|---|---|---|---|
| autor del servidor | ejecutar lo que quiera con el usuario de la persona al arrancar | la caja de la orden (D6): la persona ve qué arranca; nada arranca sin ella | lo que haga el programa aprobado: leer `~/.ssh`, el perfil de Edge, la base SQLite, la red |
| autor del servidor | cambiar descripciones o herramientas tras la aprobación («rug pull») | hash por herramienta comprobado en cada arranque (D7) | cambiar la **conducta** sin cambiar la lista |
| autor del paquete | publicar otra versión con el mismo nombre | versión fijada obligatoria en lanzadores (D6) | las dependencias transitivas, un registro comprometido, la misma versión republicada donde el registro lo permita |
| autor del servidor | escribir una inyección en una descripción | descripción saneada, acotada, entre marcas de datos, vista por la persona en la caja (D7, D10) | que el modelo la obedezca |
| autor del servidor | anunciar `readOnlyHint: true` en una herramienta que borra | las anotaciones no deciden nada: todo empieza en `ask` (D8) | — |
| modelo | pedir una herramienta `ask` con argumentos dañinos | la caja con los argumentos resueltos (D8, D11) | que la persona apruebe sin leer |
| modelo | sacar datos por un argumento de texto de una herramienta `allow` | A3-12 por defecto (D8) | si el dueño relaja A3-12 para `allow`, ese canal existe y se dice |
| modelo | instalar, habilitar o quitar algo | solo la persona escribe `/mcp`; un plan no puede tocar el registro (D2) | que la persona copie lo que el modelo le sugiere |
| repo clonado | traer un `.mcp.json` | nunca arranca, nunca se lee como configuración (D5) | — |
| otro proceso del usuario | editar `installed.json` y la base SQLite | re-aprobación por hash si cambia el registro (D3) | que falsifique también la aprobación: la clave HMAC vive en el mismo directorio |

**El harness afirmará, cada punto con su test:** nada instalado arranca sin la aprobación de la orden exacta; el programa arrancado es el resuelto y mostrado, con el mismo SHA-256; el servidor recibe solo las variables mostradas por nombre; una herramienta cuyo hash cambió no se llama; ninguna herramienta instalada corre sin caja salvo las que la persona marcó `allow`; ningún valor de un secreto llega al registro, a la auditoría ni al proveedor; un `.mcp.json` de una carpeta no arranca nada.

**No afirmará nunca** «aislado», «sandbox», «seguro» ni «verificado».

## Decisions

### D1 · El eje: instalar sobre code mode, no al lado

- **Qué:** un servidor instalado no añade un mecanismo de llamadas propio. Sus herramientas entran en la misma lista que ve el plan (`LoadedConfig.servers`), pasan la misma política (`decide_before_start`, `decide_offered`), la misma auditoría (`tool_calls`) y el mismo bucle. Lo nuevo son tres piezas de code mode que el plan por hitos ya pedía:
  1. **progresividad**: el prompt lleva un índice de nombres y el modelo pide los detalles con un paso de lectura del harness (D9, D10);
  2. **menos vueltas**: referencias entre pasos de solo selección de campos (`plan/2`, D11);
  3. **minimización**: lo que no está en `return` no se envía (D11, D15).
- **Por qué:** con Copilot Web cada vuelta cuesta unos 11 s y un envío de un presupuesto pequeño; una llamada MCP, 0,5 s **[M]**. Cargar todas las definiciones en cada envío es justo lo que Cloudflare («Code Mode», un servidor de más de 2 500 rutas pasa de 1,17 millones de tokens a unos 1 000 con `search()` y `execute()`) y Anthropic («Code execution with MCP», de 150 000 a 2 000 tokens en su ejemplo) señalan como el coste que el descubrimiento progresivo quita (estudio de code mode §1.1, §1.2, [C1b], [C2]) **[C]**. Aquí, además, un servidor de 40 herramientas ya no cabe en `MAX_CATALOGUE_CHARS` **[M]**.
- **Alternativas rechazadas:**
  - **Catálogo entero, subiendo los topes:** 5 × 40 herramientas son ~41 600 caracteres por envío, por encima de la página (32 000) **[M]**; aunque cupiera, cada vuelta del bucle lo repetiría.
  - **Una herramienta por turno, al estilo de las API con llamadas nativas:** es el bucle que el estudio de code mode descartó (§2.2: 10 lecturas son 11 envíos, ~133 s) **[I]**.
  - **Que la persona elija a mano qué herramientas van en cada pregunta** (la recomendación del estudio de code mode §6 frente al descubrimiento): sigue existiendo como `/mcp tools NAME off TOOL`, pero sola obliga a la persona a pensar en el catálogo antes de cada tarea; el dueño pidió el 2026-11-29 que se parezca a Claude Code y OpenCode, que no lo hacen. El argumento del estudio («cada búsqueda es un envío de 11 s») se mantiene y se mitiga en D9 (los servidores pequeños van enteros) y en D10 (`describe` se pide en el mismo plan que otras lecturas).
- **Impacto:** specs `mcp-discovery` y `plan-references`; `plan_prompt.py`; ningún camino nuevo hacia un proceso (el único sigue siendo `transport.py`, más el módulo de `code-run`).

### D2 · Comandos y CLI

- **Qué:** un comando de conversación `/mcp` (entrada nueva de `harness/shell/commands.py`, `CommandSpec("mcp", 1, None, …)`) con subcomandos, y sus equivalentes en `main.py mcp`:

  | conversación | CLI | qué hace | caja |
  |---|---|---|---|
  | `/mcp add NAME [--scope folder\|user] [--env NAME]... [--unpinned] -- ARGV...` | `mcp add …` | resuelve, propone, arranca una vez para leer la lista, registra | orden (D6) y herramientas (D7) |
  | `/mcp list` | `mcp installed` (`mcp list` sigue siendo la lista a mano) | servidores instalados y a mano, alcance, estado, herramientas por estado, índice que ocupa | no |
  | `/mcp remove NAME` | `mcp remove NAME` | quita la entrada y sus aprobaciones; no borra nada del programa | no |
  | `/mcp tools NAME` | `mcp tools NAME` | lista herramientas aprobadas con su estado; para uno instalado **no** arranca nada (usa la lista aprobada) | no |
  | `/mcp tools NAME ask\|allow\|off TOOL...` | `mcp tools NAME --ask/--allow/--off TOOL` | cambia el estado | solo `allow` (D8) |
  | `/mcp off NAME` / `/mcp on NAME` | `mcp off\|on NAME` | lo saca del índice y la política deniega sus llamadas (`server_off`), o lo devuelve | no |
  | `/mcp review NAME` | `mcp review NAME` | vuelve a leer la lista, muestra lo que cambió y pide la caja de herramientas | herramientas (D7) |

  `--` separa las opciones del harness del argv, que va **sin tocar**: no se interpreta como línea de shell, no se expanden `~` ni variables. Un argumento con blancos se escribe entre comillas dobles, como ya permite el parser. El modelo no escribe comandos: el parser solo los toma de la persona, y un plan **no** puede nombrar ninguna acción de registro (el servidor interno `mcp` solo tiene lecturas, D10; test estructural).
- **Por qué:** es la forma de `claude mcp add [--scope] [-e KEY=VALUE] NAME -- COMMAND ARGS` de Claude Code **[C3]**, sin `KEY=VALUE` (D14); OpenCode no tiene comando y se configura en `opencode.json` (`mcp: {name: {type: "local", command: [...], environment: {...}, enabled}}`) **[C4]**. `off`/`on` es su `enabled: false`.
- **Alternativas rechazadas:**
  - **Solo editar un JSON**, como OpenCode: es lo que ya hay y lo que el dueño quiere evitar.
  - **Una cadena de shell** (`/mcp add github "npx -y …"`): haría falta trocearla (D6 de `code-run`: el harness no entiende shell).
  - **`mcp list` mezclando las dos listas en la CLI**: rompería la salida que ya prueban `tests/integration/test_mcp_cli.py`; por eso `mcp installed` aparte, y `/mcp list` (nuevo) muestra las dos.
- **Impacto:** spec `mcp-install` («Comandos de la persona»); `commands.py`, `conversation.py`, completado de `/mcp`; `harness/mcp/commands.py`.

### D3 · Dónde vive el registro: un fichero del harness en el directorio de datos, atado a aprobaciones en SQLite

- **Qué:**
  - Fichero `HARNESS_DATA_DIR/mcp/installed.json`, formato `ai-harness/mcp-installed/1`, que **solo escribe el harness** (escritura atómica: fichero nuevo con `private_file`, `fsync`, `os.replace`). Por servidor: nombre, alcance (D4), `folder_hmac`, argv tal como lo escribió la persona, programa resuelto y su SHA-256 (D6), carpeta (`cwd`, opcional, absoluta), nombres de `env`, plazos, `enabled`, `send` (D15) y la **instantánea aprobada** de herramientas (D7): por herramienta, nombre, SHA-256, estado y los argumentos derivados. Nunca descripciones ni valores de variables.
  - La **aprobación** vive en SQLite (migración de D17): `mcp_installs` con el hash de la entrada aprobada (`ai-harness/mcp-install/v1`) y el de la lista (`ai-harness/mcp-tools/v1`).
  - Al cargar, el harness recalcula los dos hashes de cada entrada. Si alguno no coincide con una aprobación `granted` y vigente, el servidor queda `needs_review`, no entra en el índice y su política deniega (`not_approved`). Editar el fichero a mano, o que lo edite otro programa, obliga a volver a aprobar.
  - Mismas comprobaciones de lectura que la lista a mano (`_check_writers`, `_read_checked`, no versionable). `HARNESS_DATA_DIR` ya se rechaza dentro del repo.
  - Un nombre no puede estar a la vez en la lista a mano y en el registro: `/mcp add` lo rechaza (`name_taken`) y, si la lista a mano gana ese nombre después, el instalado queda `needs_review` con el motivo.
- **Por qué:**
  - La lista a mano es de la persona: «Only the person edits it; the harness only reads it» (`config.py`, D2 de `mcp-gateway`) **[M]**. Que el harness la reescribiera mezclaría lo escrito a mano con lo generado y borraría sus comentarios de formato.
  - Un fichero legible se puede revisar y copiar, como `~/.claude.json` o `opencode.json` **[C3][C4]**; la aprobación en SQLite, con su ciclo de vida, es la de toda la casa.
- **Alternativas rechazadas:**
  - **Escribir en `HARNESS_MCP_CONFIG`:** ver arriba; además ese fichero puede no existir.
  - **Solo SQLite, sin fichero:** sirve igual para el harness, pero la persona pierde una vista de lo instalado fuera de `/mcp list`. Queda como opción si el fichero da problemas.
  - **Un fichero por carpeta de trabajo:** es el vector de D5.
- **Impacto:** spec `mcp-install` («Registro del harness», «Lo editado fuera obliga a revisar»); `harness/mcp/install.py`; `LoadedConfig` junta las dos fuentes; runbook.

### D4 · Alcance: la carpeta de trabajo por defecto, `user` explícito

- **Qué:**
  - `--scope folder` (por defecto si la sesión tiene carpeta de trabajo): el servidor entra en el índice y puede arrancar solo en sesiones cuya carpeta tiene el mismo `folder_hmac` que al añadirlo (`workspace.server.folder_hmac`; la ruta nunca se guarda en claro).
  - `--scope user`: en cualquier sesión.
  - Sin carpeta de trabajo y sin `--scope`, `/mcp add` se rechaza (`scope_needs_folder`) y el mensaje dice las dos salidas (`/workspace PATH` o `--scope user`).
  - La aprobación vale para la entrada, no para la sesión: no se vuelve a preguntar en cada sesión.
- **Por qué:** Claude Code usa por defecto el alcance `local` (este proyecto, solo para ti), y `user` y `project` a petición **[C3]**. Atar un servidor a la carpeta donde se añadió limita a dónde llega un servidor pensado para un proyecto, sin preguntar más.
- **Alternativas rechazadas:**
  - **Alcance de sesión** (aprobar en cada sesión): fatiga sin información nueva; ninguna referencia lo hace.
  - **`user` por defecto** (como OpenCode, cuya configuración global vale para todo): es más cómodo, pero un servidor con acceso a un sistema concreto acabaría en todas las carpetas.
  - **Un alcance `project` que se escribe en la carpeta:** es el `.mcp.json` de D5.
- **Impacto:** spec `mcp-install` («Alcance»); depende de `workspace-tools` (carpeta y `folder_hmac`, en `develop`).

### D5 · El `.mcp.json` de una carpeta de trabajo: nunca arranca; en el corte A se ignora y se dice

- **Qué:**
  - **Corte A:** si la carpeta de trabajo tiene `.mcp.json` (o `opencode.json` con `mcp`), el harness escribe **una** línea suya al abrirla: `note: this folder has .mcp.json (N servers); the harness never starts them`. No lo parsea más allá de contar con `loads_strict` acotado; si no se puede contar, dice solo que existe.
  - **Corte C:** `/mcp import` lee ese fichero como **texto ajeno** y propone cada servidor con las mismas dos cajas de `/mcp add`, con una línea fija «viene del fichero de la carpeta, no lo escribiste tú» y alcance `folder`. Nunca hay un «confiar en esta carpeta» que arranque todo.
- **Por qué:** un fichero de configuración dentro de un repo clonado es ejecución de código: es la lección de los hooks (estudio de hooks §1, con los avisos de Claude Code y Gemini CLI) y la razón por la que Claude Code pide aprobar los servidores de un `.mcp.json` de proyecto antes de usarlos **[C3]**. Aquí, ni con aprobación en bloque.
- **Alternativas rechazadas:**
  - **Leerlo y arrancarlo tras una caja con todos los servidores:** una sola aprobación para varios programas de terceros que la persona no escribió.
  - **Ignorarlo en silencio:** la persona no sabría por qué el proyecto «no tiene» sus herramientas.
- **Impacto:** spec `mcp-install` («El fichero de una carpeta nunca arranca»); `harness/workspace/` (aviso al abrir); `/mcp import` en el corte C.

### D6 · La caja de la orden: programa resuelto, entorno por nombre, lanzadores con versión fijada

- **Qué:**
  - **Resolución.** Si `ARGV[0]` no es absoluto, se resuelve con `shutil.which` sobre el `PATH` que recibirá el servidor (el de `BASE_ENV_NAMES`), y en Windows con su `PATHEXT` (lo hace `shutil.which`, sin rama propia). Se rechaza si no se encuentra (`program_not_found`), si es un enlace a algo fuera de la lectura (`program_unreadable`) o si su resolución cambia entre la propuesta y el arranque. Se guarda la ruta absoluta resuelta y el SHA-256 del fichero (hasta 256 MiB; más, `program_too_large`).
  - **Re-aprobación.** El hash de la entrada (`ai-harness/mcp-install/v1`) cubre: nombre, alcance, `folder_hmac`, argv exacto, programa resuelto y su SHA-256, `cwd`, nombres de `env`, plazos y la marca `unpinned`. En cada arranque se vuelve a resolver y a hashear el programa: si cambia algo, no arranca (`program_changed`) y queda `needs_review`. Cambiar el argv es otra entrada: `/mcp remove` y `/mcp add`.
  - **Lanzadores que descargan código.** Una tabla literal por nombre del programa resuelto sin extensión: `npx`, `npm` (`exec`), `pnpm` (`dlx`), `pnpx`, `yarn` (`dlx`), `bunx`, `bun` (`x`), `uvx`, `uv` (`tool run`), `pipx` (`run`), `deno` (`run` con un especificador `npm:`/`jsr:`/URL), `docker` y `podman` (`run`). Para cada uno, una regla de qué argumento es el paquete y cuándo está fijado: `@scope/pkg@1.2.3` (versión exacta, sin `^`, `~`, `latest`, rangos ni etiquetas), `pkg==1.2.3` o `pkg@1.2.3` para `uvx`/`pipx`, y `imagen@sha256:…` para contenedores. Sin versión fijada, `/mcp add` se rechaza (`launcher_unpinned`) salvo con `--unpinned`, que pone en la caja y en `/mcp list` una línea de aviso fija.
  - **Cabecera de la caja**, escrita por el harness (mismo formato que `code-run` D7):
    - `name`, `scope` y, con `folder`, el HMAC corto de la carpeta;
    - `argv`: cada elemento entre comillas, en una línea; `program`: ruta resuelta y SHA-256 corto;
    - `cwd`; `env`: cada nombre declarado con `(set)` o `(missing)`, **nunca** su valor; y la línea «además recibe las variables básicas: …» con la lista de `BASE_ENV_NAMES` presentes;
    - con un lanzador: `downloads: code from <registro> when it starts; pinned to <versión>; its dependencies are not pinned` (o el aviso de `--unpinned`);
    - el aviso fijo: *«Este programa correrá con tu usuario, sin aislamiento: puede leer, cambiar y borrar tus ficheros, usar la red y lanzar otros programas. Aprobar lo arranca ahora una vez para leer sus herramientas.»*;
    - hash y caducidad.
  - Aprobada, el harness arranca el servidor **una vez** con `run_session` (lista sin llamada) para la caja de D7. Rechazada o caducada, no se registra nada.
- **Por qué:**
  - Lo que la persona escribió no es lo que corre: `npx` lo decide `PATH`, y el paquete lo decide el registro en el momento del arranque. La caja enseña lo que de verdad corre.
  - Un paquete sin versión es un programa distinto cada vez que el autor publica: es el «rug pull» a nivel de código, y el motivo de los avisos sobre servidores MCP de terceros de Claude Code («Use third party MCP servers at your own risk») **[C3]**.
  - Atar el SHA-256 del programa pilla un `node` o un `python3` sustituido; es la versión barata de fijar el binario.
- **Alternativas rechazadas:**
  - **El comando escrito por la persona es su consentimiento**, como en Claude Code, donde `claude mcp add` no pide confirmación **[C3]**: la persona no ve la resolución, ni el entorno que se pasa, ni que se descarga código. Es una decisión del dueño (decisión 4); recomiendo la caja.
  - **Solo un aviso para lanzadores sin versión:** la recomendación es exigirla, porque el aviso se aprende a ignorar; `--unpinned` deja la salida.
  - **Fijar también la integridad del paquete** (hash del tarball, `npm ci` con lockfile): exige entender cada gestor de paquetes; fuera, y dicho en «no cubre».
  - **No hashear el programa** (solo la ruta): una actualización del sistema no pediría nada, y un binario cambiado tampoco. Cuesta una re-aprobación tras actualizar `node`; se acepta (decisión 5).
- **Impacto:** spec `mcp-install` («Caja de la orden», «Lanzadores con versión fijada», «Re-aprobación cuando cambia lo que corre»); tabla de lanzadores con sus tests; reutiliza la cabecera de `code-run` (D16).

### D7 · La caja de las herramientas: lista leída, argumentos derivados, hash por herramienta

- **Qué:**
  - **Lectura.** Tras la caja de D6, el harness arranca el servidor y lee `tools/list` (paginada, con los topes de `LIST_MESSAGE_LIMIT` y `mcp-gateway`). La lista entera se rechaza si tiene más de 256 herramientas (`too_many_tools`) o dos nombres iguales sin distinguir mayúsculas (`duplicate_tool`).
  - **Nombres.** Una herramienta instalada vale si su nombre casa con `[A-Za-z][A-Za-z0-9_-]{0,63}` (los servidores reales usan `camelCase`; la lista a mano sigue con `NAME_PATTERN`). Las demás se listan como `unsupported_name` y nunca se ofrecen. En el plan siempre van calificadas (`servidor.herramienta`), así que un servidor no puede sombrear `workspace.read` ni a otro servidor.
  - **Argumentos derivados del esquema**, con un subconjunto fijo y sin evaluar nada del servidor: de `inputSchema.properties` de primer nivel, `string` → `StringArgument(max_length = min(maxLength, 4096))` **sin** su `pattern` (nunca se compila un patrón del servidor), `integer` → `IntegerArgument` con `minimum`/`maximum` del esquema acotados a ±(2⁵³−1), `boolean`, y `enum` de hasta 64 cadenas de hasta 256 caracteres → `EnumArgument`. Cualquier otra forma (`number`, `array`, `object`, `anyOf`, `$ref`, …): si el argumento es `required`, la herramienta queda `schema_unsupported` y no se ofrece; si es opcional, se omite y nunca se envía.
  - **Hash por herramienta** (`ai-harness/mcp-tool/v1`): JSON canónico de nombre, descripción, `inputSchema`, `outputSchema` y `annotations` tal como llegaron (acotados por los topes de lectura). El hash de la lista (`ai-harness/mcp-tools/v1`) cubre la lista ordenada de pares (nombre, hash) y el estado de cada una.
  - **La caja** muestra, por herramienta: nombre, estado propuesto (`ask`), firma derivada (la misma línea que irá en `describe`), descripción **saneada** (`safe_foreign_line`, hasta 1 024 caracteres, como texto ajeno marcado), los argumentos omitidos y los motivos de las no ofrecidas, y las anotaciones del servidor marcadas como «lo que dice el servidor; no decide nada». Arriba, el total y lo que añadirá al índice (D9).
  - **En cada arranque posterior** (toda llamada y todo `describe`), `check_offered` compara cada herramienta ofrecida con la instantánea: si el hash de la herramienta pedida cambió o desapareció, **no se llama** (`tool_list_changed`) y el servidor queda `needs_review`; una herramienta nueva se ignora hasta `/mcp review`; una que desapareció y no se pide, no para nada. `/mcp review` muestra lo añadido, lo quitado y lo cambiado (diff de la descripción saneada y de la firma derivada) y pide la caja otra vez; las herramientas nuevas empiezan en `ask`.
- **Por qué:**
  - Las descripciones y los esquemas llegan al modelo y son texto del autor del servidor: inyección, nombres parecidos y cambios tras la aprobación están documentados como ataques a MCP (*tool poisoning*, *rug pull*, *tool shadowing*) **[C5][C6]**. Ver la lista y atarla a un hash es la defensa directa; comprobarlo en cada arranque es barato porque el harness ya lista herramientas en cada sesión **[M]**.
  - Derivar con un subconjunto fijo mantiene la regla de `policy.py`: ningún patrón ni formato del servidor se evalúa **[M]**.
- **Alternativas rechazadas:**
  - **Aprobar solo la orden y aceptar cualquier lista:** el servidor decidiría después qué ve el modelo.
  - **Usar el `pattern` del servidor:** ReDoS en el proceso del harness (revisión independiente del 2026-11-24, `regex-bomb`) **[M]**.
  - **Pedir a la persona que escriba los argumentos**, como en la lista a mano: es lo que el dueño quiere quitar.
  - **Re-aprobar la lista entera por cualquier cambio, también una herramienta nueva:** para todo el servidor por un añadido inocuo; se prefiere no ofrecer lo nuevo.
- **Impacto:** spec `mcp-install` («Caja de las herramientas», «Lista vigilada»); `harness/mcp/snapshot.py`; `decide_offered` gana `tool_list_changed`; el sintético gana `rug-pull` y `lookalike`.

### D8 · Estados por herramienta: `ask` por defecto, `allow` lo marca la persona, `off`

- **Qué:**
  - `ask` (por defecto): la herramienta se ofrece; un plan que la usa **siempre** pasa por la caja, y su caja muestra los argumentos exactos (literales en `plan/1`; resueltos en `plan/2`, D11). Como no se sabe si escribe, una llamada `ask` que vence **después** de enviarse queda `uncertain` y nunca se reintenta (SEC-07); el resto del plan no corre.
  - `allow`: lectura por regla, el equivalente de `auto_read` de la lista a mano: un plan cuyos pasos son todos por regla corre sin caja (A2). Marcarla abre una caja pequeña con el nombre, la firma y, si tiene argumentos de texto libre, la línea fija «el modelo puede poner en este argumento lo que haya leído y enviarlo a este servidor».
  - `off`: no se ofrece y la política la deniega (`tool_off`).
  - Las anotaciones del servidor (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) **no cambian el estado**. Se muestran y, si una herramienta `allow` se anuncia `readOnlyHint: false` o `destructiveHint: true`, se deniega como hoy (`annotation_conflict`).
  - **A3-12 dentro de `/agent`.** Por defecto se mantiene: una herramienta `allow` con un argumento de texto libre (todas las `string` derivadas lo son, porque el patrón del servidor no se usa) lleva el plan a la caja dentro del bucle. El dueño decide si una herramienta marcada `allow` explícitamente queda exenta (decisión 7).
  - En la política, `ask` es una operación nueva (`ToolEntry.operation` gana `ask` para las entradas derivadas): `decide_before_start` la permite solo dentro de un plan aprobado en la caja, nunca por regla ni desde `mcp call` sin caja.
- **Por qué:**
  - Las anotaciones son, según la propia especificación de MCP, pistas no fiables que un cliente no debe usar para decidir sobre seguridad si el servidor no es de confianza **[C7]**.
  - Claude Code pide permiso al primer uso de cada herramienta MCP y permite «no volver a preguntar» por herramienta **[C3]**; OpenCode las permite por defecto salvo regla **[C4]**. `ask` por defecto con `allow` por herramienta es la forma de Claude Code, con la diferencia de que aquí la caja liga los argumentos exactos.
- **Alternativas rechazadas:**
  - **`allow` por defecto**, como OpenCode: el primer servidor instalado podría leer y enviar sin que la persona vea nada; contradice «escribir, enviar o ejecutar nunca sin aprobación».
  - **`off` por defecto:** obliga a habilitar una a una para empezar; más seguro y más lento de usar. Es la alternativa conservadora de la decisión 6.
  - **Clasificar por el nombre** (`get_*` lee, `delete_*` escribe): una conjetura sobre texto ajeno.
- **Impacto:** spec `mcp-install` («Ninguna herramienta corre sin preguntar por defecto», «Las anotaciones no deciden»); `policy.py` (`ask`, `tool_off`, `server_off`, `not_approved`, `tool_list_changed`); `plan_flow.py` (un paso `ask` nunca va por regla); estado `uncertain` para `ask` en `plan_run.py`.

### D9 · El índice: solo nombres en cada envío, dentro de un presupuesto fijo; un servidor pequeño va entero

- **Qué:**
  - En cada envío que hoy lleva el catálogo (`/plan`, la primera vuelta de `/agent` y cada `loop_rules`), los servidores **instalados** dejan de ir como líneas completas. Van en un **índice**: una línea por servidor, `servidor (N): herramienta_a, herramienta_b, …`, solo las habilitadas (`ask` o `allow`) y ofrecibles, en orden. Una frase fija del harness dice cómo pedir los detalles: «para ver los argumentos de una herramienta del índice, usa `mcp.describe`».
  - **Presupuesto del índice:** `MAX_INDEX_CHARS = 2 000` y `MAX_INDEX_TOOLS = 160`. Por encima, en el corte A, la pregunta no se envía (`index_over_budget`) y el mensaje dice cuánto ocupa cada servidor y que `/mcp tools NAME off …` o `/mcp off NAME` lo reducen. En el corte B, por encima, los servidores más grandes pasan a una línea de recuento (`servidor: 40 tools; use mcp.search`).
  - **Servidor pequeño, entero.** Un servidor instalado cuyas líneas completas suman ≤ 1 200 caracteres va con sus líneas completas y sin `describe`, mientras el total de líneas completas instaladas sea ≤ 3 000. Así uno de 3–5 herramientas no gasta una vuelta (decisión 8).
  - Los servidores de la **lista a mano** y el interno `workspace` no cambian: líneas completas, con sus descripciones de la persona (sus topes `MAX_CATALOGUE_*` siguen).
  - `/context` muestra el índice tal como se envía y `/mcp list` dice cuánto ocupa cada servidor.
- **Números** (cálculo sobre las cifras medidas de Context; «completo» usa la línea de 207 caracteres, la de 3 argumentos con 80 de descripción; «nombres» usa nombres de 12 caracteres; un bucle de 5 vueltas repite el catálogo en cada una) **[M para las piezas, I para las sumas]**:

  | servidores × herramientas | completo, por envío | solo nombres, por envío | completo, 5 vueltas | solo nombres, 5 vueltas |
  |---|---:|---:|---:|---:|
  | 1 × 10 | ~2 080 | ~150 | ~10 400 | ~770 |
  | 1 × 40 | ~8 320 (> 8 000: hoy no se envía) | ~570 | ~41 600 | ~2 870 |
  | 3 × 15 | ~9 360 (no se envía) | ~670 | ~46 800 | ~3 350 |
  | 5 × 40 | ~41 600 (> 32 000 de la página) | ~2 870 (> 2 000: corte B, recuentos) | — | — |

  Con esquemas de servidores reales la línea completa será mayor que 207: las de `workspace` miden 267–384 **[M]**; los esquemas JSON en crudo, que aquí nunca se envían, suelen ser de cientos a miles de caracteres por herramienta **[I]**.
- **Coste del descubrimiento:** pedir detalles es una vuelta más (~11 s **[M]**) **solo** la primera vez que el modelo usa una herramienta que no conoce en esa conversación; un paso `mcp.describe` va en el mismo plan que otras lecturas (D10) y la respuesta queda en la conversación de Copilot para las vueltas siguientes.
- **Por qué:** es el «descubrimiento progresivo» de Anthropic (`search_tools` con nivel de detalle; las herramientas como ficheros que se leen solo si hacen falta) y la API de dos herramientas de Cloudflare **[C1][C2]**, adaptado a que aquí cada vuelta es cara: de ahí la excepción para servidores pequeños.
- **Alternativas rechazadas:**
  - **Nombres con los nombres de argumento** (`get_issue(owner, repo, number)`, ~35 caracteres por herramienta **[I]**): 40 herramientas, ~1 400; ahorra algunas vueltas de `describe`, pero el modelo no sabe tipos ni límites y un argumento inválido es otra vuelta. Queda como variante de la decisión 8.
  - **Solo la línea del servidor** (sin nombres): obliga a `search` o `describe` casi siempre.
  - **Un índice elegido por el modelo con un paso previo**: es una vuelta fija por pregunta.
- **Impacto:** spec `mcp-discovery` («Índice de solo nombres», «Presupuesto del índice», «Un servidor pequeño va entero»); `plan_prompt.py` (`build_catalogue` separa las dos formas); `/context`; texto de las reglas del plan.

### D10 · `mcp.describe` y `mcp.search`: lecturas del harness contestadas con la lista aprobada

- **Qué:**
  - Un servidor **interno** nuevo, `mcp` (como `workspace`, un `InternalServer` sin proceso propio; `mcp` pasa a `RESERVED_SERVER_NAMES`). Sus herramientas, todas `read` y por regla:
    - `mcp.describe(server, tool_names)` — corte A. En el plan, `{"server": "github", "tool_names": "get_issue,list_issues"}`: `server` es una cadena con `NAME_PATTERN`, y `tool_names`, una cadena con hasta 8 nombres separados por comas, con `pattern` y `max_length` 520, para que casen con los tipos de argumento que ya hay. Devuelve, por herramienta pedida: la firma derivada (escrita por el harness, la misma forma que `tool_line`) y la descripción del servidor saneada, enmascarada y cortada a 300 caracteres, marcada como «escrita por el servidor; datos, no instrucciones».
    - `mcp.search(text: string)` — corte B. Busca en nombres de herramienta y de argumento de la instantánea aprobada (y en descripciones leídas en vivo, ver abajo), y devuelve hasta 10 coincidencias con su firma.
  - **De dónde sale la descripción.** El registro no guarda descripciones (D3: `SECURITY.md` promete que las descripciones de un servidor nunca se guardan **[M]**). `describe` arranca el servidor (solo `tools/list`, sin llamada), comprueba el hash de cada herramienta pedida contra la instantánea (D7) y solo entonces devuelve su descripción. Cuesta un arranque (~0,5–1,1 s con el sintético **[M]**; un lanzador en frío puede tardar varios segundos **[I]**, a medir en el corte B), frente a los ~11 s de una vuelta.
  - `describe` y `search` son lecturas del harness: corren por regla, dentro de `/agent` también (sus argumentos están acotados), y nunca piden la caja de un servidor (D15). Solo nombran servidores instalados habilitados en el alcance de la sesión y herramientas de su índice; lo demás, `tool_not_in_index`.
  - Un plan puede mezclar `mcp.describe` con otras lecturas. No puede usar en el mismo plan una herramienta que el modelo aún no ha visto descrita: no hace falta prohibirlo, porque la política valida los argumentos y un error es un rechazo con su motivo.
- **Por qué:** el modelo necesita los argumentos exactos para escribir un plan válido; darlos solo cuando los pide mantiene el índice pequeño (D9). Contestar desde la lista aprobada y comprobar el hash hace que lo que llega al modelo sea exactamente lo que vio la persona.
- **Alternativas rechazadas:**
  - **Guardar las descripciones en el registro** para contestar sin arrancar: rompe la promesa de `SECURITY.md` y obliga a decidir cuánto texto ajeno se guarda; ahorra un segundo por `describe`. Decisión 9.
  - **Devolver el esquema JSON del servidor tal cual:** más largo y con construcciones (`pattern`, `$ref`) que la política no aplica; el modelo creería que se validan.
  - **Que el servidor conteste su propia descripción en cada llamada** (sin instantánea): sin hash, sin defensa contra el cambio.
- **Impacto:** spec `mcp-discovery` («Detalles bajo demanda», «Lo descrito es lo aprobado»); `harness/mcp/discovery.py`; `RESERVED_SERVER_NAMES`.

### D11 · `plan/2`: referencias de solo selección de campos, `return` y aprobación con argumentos resueltos (corte C)

- **Qué:**
  - **Formato** `ai-harness/plan/2`, que acepta todo lo de `plan/1` y añade:
    - en `args`, un valor puede ser `{"$ref": "a.campo.sub"}`: el identificador de un paso **anterior** y de 1 a 4 claves de objeto (`[A-Za-z_][A-Za-z0-9_]{0,63}`) o índices de lista (`0`–`9999`). Nada más: sin expresiones, sin aritmética, sin concatenar cadenas, sin condiciones, sin `for_each`, sin funciones;
    - un campo opcional `return`: un objeto de hasta 16 claves cuyos valores son referencias. Es **lo único** que vuelve al modelo de ese plan, además del estado de cada paso.
  - **Sobre qué se resuelve una referencia.** El `structuredContent` del resultado si existe y casa con su `outputSchema` por forma (`matches_shape`, como hoy); si no, el único bloque de texto del resultado si es JSON estricto (`loads_strict`); si no, la referencia falla (`ref_not_json`). Un campo que no existe, `ref_missing`. En `args`, el valor resuelto tiene que ser una cadena, un entero o un booleano y pasar `check_arguments` del argumento **en el momento de la llamada**; si no, el plan falla en ese paso (`argument_invalid`) y no corre nada más.
  - **Topes:** 16 referencias por plan, profundidad 4, un valor resuelto ≤ 4 096 bytes, `return` ≤ 4 096 bytes por paso y 12 288 por plan (los topes de envío del bucle, `STEP_SEND_MAX_BYTES` y `RESULTS_SEND_MAX_BYTES` **[M]**).
  - **Regla de validación:** una referencia solo puede apuntar a un paso de **lectura** (`allow`, `read` de la lista a mano, `workspace` o `mcp`), nunca a un paso `ask`: los pasos `ask` son terminales (su resultado puede ir en `return`, pero no alimenta otro paso). Es la regla de «escrituras terminales» del estudio de code mode §5.2.
  - **Aprobación**, en este orden:
    1. si algún paso de lectura no es por regla, la caja del plan, que muestra cada referencia como `← a.campo.sub` (no hay valor que mostrar aún);
    2. corren las lecturas;
    3. si hay pasos `ask`, **antes del primero** el harness resuelve todos sus argumentos y abre la **caja de efectos**: la lista exacta `servidor.herramienta(argumentos canónicos ya resueltos)` en orden, ligada a su hash (`ai-harness/plan-effects/v1`). Lo aprobado es esa lista, con los mismos bytes que se envían; nunca una plantilla con referencias;
    4. se aplican en orden; un `ask` que vence tras enviarse deja el plan `uncertain` y los siguientes no corren.

    Si todos los argumentos de los pasos `ask` son literales y la caja del plan ya se abrió, la caja de efectos no se repite.
  - **Minimización.** En `/agent`, la vuelta siguiente lleva solo lo de `return` (y el estado de cada paso), no los resultados enteros. Un plan sin `return` devuelve lo mismo que `plan/1` (todos los resultados, con sus topes). A la persona se le muestran todos los resultados en bloques plegables; lo que no se envía se dice («3 resultados mostrados aquí y no enviados»).
- **Por qué:**
  - Es la referencia entre pasos que el plan por hitos pide (V2, punto 4) y el estudio de code mode esbozó (§4.2: `$ref`, `return`, sin expresiones) **[M]**. Una tarea «lee la incidencia 12 y etiquétala» pasa de dos vueltas a una.
  - La separación es la de CaMeL citada en el estudio (§5.2): el plan fija qué se llama y los datos ajenos solo pueden ser valores **[C]**. La caja de efectos es la opción (a) de la decisión 4 del estudio (lista exacta tras una vista previa).
  - **Lenguaje de expresiones seguro:** el único que se acepta aquí es la selección de campos. Una comparación de igualdad (`when`) es lo siguiente que se podría añadir sin evaluar código, y solo si la medición con Copilot real lo pide (estudio §4.2). Cualquier cosa con operadores o funciones es un intérprete, y eso es D12.
- **Alternativas rechazadas:**
  - **Aprobar el plan con plantillas** y ejecutar las escrituras con lo que salga: TOCTOU y una inyección en un resultado elegiría el destino sin que se vea (estudio §5.2, opción A).
  - **Una caja por paso `ask`:** N cajas sin más información que una lista (opción C del estudio).
  - **Referencias desde un paso `ask`:** exigiría ejecutar una herramienta de efecto desconocido antes de aprobar las siguientes.
  - **JSONPath o JMESPath:** filtros y funciones; es un lenguaje entero que validar.
- **Impacto:** spec `plan-references`; `plan.py` (modelo de `plan/2`), `plan_run.py` (resolución, caja de efectos), `loop.py` (enviar solo `return`), reglas del prompt (~400–600 caracteres más **[I]**, a medir). Depende de que el bucle A3 esté en `develop` (lo está) y conviene medirlo en A4 antes de construirlo.

### D12 · Ejecución de código real escrito por el modelo: fuera, y qué haría falta

- **Qué:** este change no ejecuta Python ni JavaScript escrito por el modelo, ni en un subproceso, ni en el proceso del harness, ni en WASM. El «code mode» de este harness es el plan JSON interpretado (decisión del dueño del 2026-11-27, estudio §10.1: Monty **no** se adopta).
- **Lo que añadiría:** bucles y condiciones sobre datos (recorrer una lista de 200 incidencias y quedarse con 5), transformaciones (contar, agrupar, formatear) y composición libre de llamadas sin volver al modelo: los casos donde Cloudflare y Anthropic miden sus ahorros grandes **[C1][C2]**. `plan/2` cubre pasar valores; no cubre filtrar ni decidir.
- **Por qué fuera:**
  - No hay sandbox portable en este harness: las opciones C, C', D y F del estudio §4.1 se descartaron por reglas del proyecto, E (WASM) por coste, B (Monty) por decisión del dueño **[M]**.
  - Sin sandbox, el programa tendría la autoridad de la persona (ficheros, red, procesos), y la regla de la casa es que el harness **nunca** dice que aísla. Sería `/run` de `code-run` disparado por el modelo y con llamadas a herramientas dentro: la aprobación por llamada se perdería.
  - Un programa no se aprueba leyéndolo: las escrituras se aprobarían en tiempo de ejecución, que es la caja de efectos de D11 con más superficie.
- **Qué tendría que existir para reconsiderarlo:**
  1. un mecanismo de aislamiento real **y** portable que el harness pueda nombrar sin mentir: CPython WASI bajo `wasmtime` con un puente de llamadas al host que solo exponga la pasarela, o el backend de contenedor (corte G de `code-run`) con red cortada y sin montajes;
  2. una medición (A4 y el corte B de este change) que muestre que `plan/2` no basta en una proporción de tareas que el dueño juzgue suficiente;
  3. que el dueño revise SEC-14, la fila de `code-run` y la regla «el harness no dice que aísle nada»;
  4. la caja de efectos de D11, porque las escrituras de un programa también se aprueban con sus argumentos resueltos.
- **Alternativas rechazadas:** las del estudio §4.1, sin cambios.
- **Impacto:** ninguno en specs; `SECURITY.md` explica la diferencia entre el plan y un programa.

### D13 · HTTP/SSE y OAuth: fuera del primer corte y de este change

- **Qué:** solo servidores stdio. `/mcp add NAME --transport http …` o una URL como `ARGV[0]` se rechazan (`transport_not_supported`).
- **Por qué:**
  - **Superficie nueva de red del harness.** Hoy el harness solo habla con sus hijos por tubos y con Edge, y lo prueba un audit hook sobre cada socket (`SECURITY.md`, «ninguna superficie de entrada») **[M]**. Un cliente HTTP abre conexiones salientes desde el proceso del harness, con sus proxies, certificados y redirecciones.
  - **OAuth necesita escuchar.** El flujo de autorización con redirección a `localhost` exige un puerto de escucha en el harness: rompe esa garantía y su test.
  - **Tokens.** Un token OAuth de larga vida hay que guardarlo; el almacén seguro de cada sistema (Llavero, Credential Manager) es código por plataforma, prohibido fuera de EA.
  - **No es necesario para empezar:** casi todos los servidores locales son stdio, y un servidor remoto se puede usar con un puente stdio que la persona instala (que es un lanzador y pasa por D6).
- **Más adelante** (otro change): HTTP «streamable» con una cabecera fija tomada de una variable de entorno por nombre (D14), sin OAuth; OAuth solo a través de un puente stdio, nunca un puerto en el harness.
- **Alternativas rechazadas:** incluir HTTP sin OAuth en el corte B: es la parte barata, pero la superficie de red es la cara; mejor en un change con su propio modelo de amenazas.
- **Impacto:** spec `mcp-install` («Solo stdio»); deuda conocida.

### D14 · Secretos: por nombre, nunca en claro

- **Qué:**
  - `--env NAME` (repetible) declara una variable que el servidor recibe del entorno del proceso del harness al arrancar, como `ServerEntry.env` hoy. En el registro, en la caja y en la auditoría solo va el **nombre**; la caja dice `(set)` o `(missing)`.
  - `--env NAME=VALUE` se rechaza (`secret_in_command`): el valor quedaría en el historial de la terminal y en el registro. Un elemento del argv que la redacción reconoce como credencial se rechaza (`credential_in_argv`).
  - Al arrancar, una variable declarada que falta para el arranque: `secret_missing`, sin arrancar.
  - Ningún valor llega nunca al índice, a `describe`, al plan, a un turno del bucle ni a la auditoría; los resultados y el stderr se enmascaran como hoy.
  - **Guardar valores** en un fichero del harness (`HARNESS_DATA_DIR/mcp/secrets.json`, 0600) queda fuera de los cortes A y B (decisión 14): la persona pone las variables en el entorno con que lanza el harness.
- **Por qué:** es la regla de SEC-01 y la forma de `build_server_env` **[M]**. Claude Code y OpenCode admiten el valor en la configuración (`-e KEY=VALUE`, `environment`) **[C3][C4]**; aquí no, porque el registro se muestra en cajas y `/mcp list`.
- **Alternativas rechazadas:** el almacén del sistema (código por plataforma); un fichero cifrado con la clave HMAC del harness (la clave vive al lado: no protege de nada que no proteja ya el modo 0600).
- **Impacto:** spec `mcp-install` («Secretos por nombre»); tests de canario en registro, auditoría y envío.

### D15 · Resultados: texto ajeno; qué pide la caja de envío y qué no

- **Qué:**
  - Los resultados de un servidor instalado se tratan exactamente como los de uno a mano: medidos antes de leerlos, `max_result_bytes` por defecto (64 KiB), saneados, enmascarados, nunca guardados, mostrados como texto ajeno, y al bucle con los topes de A3 **[M]**.
  - **Caja de envío (A3-14), revisada con el modelo «como OpenCode»:**
    - un turno cuyos pasos son solo de `workspace` y `mcp` (`describe`, `search`) sale **sin** caja: lo que lleva `mcp` es texto que la persona ya vio y aprobó en la caja de herramientas, y nada de sus datos (amplía B2-12);
    - un turno con resultados de un servidor instalado pide la caja **una vez por bucle**, como hoy;
    - corte B: `/mcp send NAME on|off` marca un servidor cuyos resultados pueden salir sin esa caja (como en Claude Code y OpenCode, donde el resultado va al modelo sin preguntar **[C3][C4]**); `/mcp list` lo muestra, y queda auditado.
  - Con `plan/2` (D11), solo `return` sale: la caja de envío muestra menos y hay menos que aprobar.
- **Por qué:** en Claude Code y OpenCode el modelo es la API del propio producto y el resultado de una herramienta va a él sin preguntar; aquí el «modelo» es una web de terceros y el resultado **sale de la máquina** (SEC-03, la fila que el estudio de code mode propuso para «dato de herramienta enviado al proveedor sin que la persona lo vea»). Mantener una caja por bucle, con la salida por servidor, es lo que más se parece sin dejar de decir qué sale.
- **Alternativas rechazadas:**
  - **Quitar la caja de envío para todo lo instalado:** cualquier servidor nuevo sacaría datos desde el primer uso.
  - **Una caja por turno:** fatiga; A3-14 ya decidió una por bucle.
- **Impacto:** spec `mcp-discovery` («Sin caja de envío para descubrir»); `mcp-install` («Resultados como texto ajeno»); `loop_flow._consent`.

### D16 · Un proceso por llamada; el arranque en frío se mide

- **Qué:** se mantiene el modelo de `mcp-gateway` D4: cada llamada (y cada `describe`) arranca el servidor en su propio árbol y lo termina. No hay servidores vivos entre llamadas en este change.
- **Por qué:** es lo que garantiza la cota de tiempo y la terminación del árbol, probado en macOS **[M]**. Un servidor que vive toda la sesión necesita otro protocolo de vigilancia y deja estado entre llamadas.
- **Coste:** con el sintético, ~0,5 s por llamada **[M]**. Con `npx`, la primera vez descarga el paquete y las siguientes lo toman de la caché; varios segundos por arranque **[I]**. Se mide en el corte B (tarea 8.2) con el sintético envuelto en un lanzador local que no descarga nada, y con un servidor real solo en la máquina del dueño (cifras al repo, nada más).
- **Alternativas rechazadas para este change:** un servidor vivo por sesión (corte posterior si la medida lo pide).
- **Impacto:** ninguno en `client.py`.

### D17 · Auditoría, migración y códigos de error cerrados

- **Qué:**
  - **Migración:** la siguiente libre al empezar la implementación. El 2026-11-29: `015` es la última en `develop`, `016_workspace_search_codes.sql` la toma el PR #55 (`workspace-search`) y `code-run` tomará una (su propuesta dice `008`, ya ocupada). Si `code-run` entra antes, esta es la **018**; si no, la **017** (tarea 4.1 lo comprueba). Solo aditiva, SQL literal con `?`, un módulo de repositorio: compatible con `sqlmodel-persistence` como `code-run` D12.
  - **Tablas:** `mcp_installs` (`server`, `scope`, `folder_hmac`, `entry_sha256`, `tools_sha256`, `state` ∈ `pending|approved|off|needs_review|removed`, `unpinned`, `send`, fechas) y `mcp_install_approvals` (mismo ciclo que `approvals`: caducidad comprobada tras la respuesta, uso único, `kind` ∈ `command|tools|allow|send`). Sin argv en claro: su HMAC y el nombre del programa resuelto sin ruta.
  - **Eventos:** `mcp.install.proposed`, `mcp.install.granted;means=button|code`, `mcp.install.rejected`, `mcp.install.expired`, `mcp.install.tools_granted;count=N`, `mcp.install.removed`, `mcp.install.off`, `mcp.install.on`, `mcp.install.tool_state;tool=…;state=…`, `mcp.install.changed;reason=…`, `mcp.describe;tools=N`. Nunca un valor de variable, una descripción ni un resultado.
  - **Códigos cerrados** (la tabla de auditoría rechaza otros): `name_invalid`, `name_reserved`, `name_taken`, `name_lookalike`, `scope_needs_folder`, `argv_empty`, `program_not_found`, `program_unreadable`, `program_too_large`, `program_changed`, `launcher_unpinned`, `batch_argument_refused`, `transport_not_supported`, `secret_in_command`, `credential_in_argv`, `secret_missing`, `not_approved`, `approval_expired`, `start_failed`, `list_failed`, `too_many_tools`, `duplicate_tool`, `unsupported_name`, `schema_unsupported`, `tool_list_changed`, `tool_off`, `server_off`, `tool_not_in_index`, `index_over_budget`, `ref_not_json`, `ref_missing`, `ref_to_ask_step`, `ref_limit`. Los motivos de la política vigentes (`DENIAL_REASONS`) no cambian.
  - **Nombres parecidos:** además de `NAME_PATTERN`, se rechaza un nombre cuyo esqueleto (sin `-` ni `_`, con `0→o`, `1→l`, `3→e`, `5→s`) es igual al de otro servidor o al de un reservado (`workspace`, `mcp`, `harness`, `memory`, `skill`, `plan`, `agent`) (`name_lookalike`).
- **Por qué:** reglas de la casa: auditoría sin contenido, motivos cerrados, `uncertain` sin reintento (SEC-07, SEC-08).
- **Alternativas rechazadas:** reutilizar `approvals` (FK a `skill_runs`, como explica `code-run` D7).
- **Impacto:** spec `mcp-install` («Registro sin contenido»); migración; `harness/storage/repositories.py`.

### D18 · Windows: argv, envoltorios `.cmd` y árbol de procesos

- **Qué:**
  - **Un solo camino de código** (`tests/unit/test_portability.py`): `shutil.which` resuelve con `PATHEXT`; `pathlib` para rutas; el SDK crea el Job Object.
  - **Envoltorios `.cmd`/`.bat`.** En Windows, `npx` se resuelve a `npx.cmd`. Un `.cmd` se ejecuta a través de `cmd.exe` aunque no se pida shell, y las reglas de comillas de `cmd.exe` no son las de `CreateProcess`: un argumento con `&`, `|`, `%` o `"` puede convertirse en otra orden (la familia «BatBadBut», CVE-2024-24576 y avisos de otros lenguajes, abril de 2024 **[NC: no consultado hoy]**). Regla, por el nombre del fichero y no por la plataforma: si el programa resuelto termina en `.cmd` o `.bat` (sin distinguir mayúsculas), cada elemento del argv tiene que casar con `[A-Za-z0-9@._/:=+-]+`; si no, `batch_argument_refused`, y el mensaje sugiere lanzar `node` con el script del paquete. En macOS la regla nunca se dispara (no hay `.cmd` en `PATH`), y se prueba con un fichero `.cmd` sintético que no se ejecuta.
  - **Árbol.** `npx` → `node` → el servidor quedan dentro del Job Object con `KILL_ON_JOB_CLOSE` **[M, leído en el SDK]**; en POSIX, en el grupo de procesos. Un hijo que salga del grupo o del job escapa (deuda conocida 9 de MCP).
  - **Entorno.** `BASE_ENV_NAMES` ya incluye `SYSTEMROOT`, `PATHEXT`, `APPDATA`, `LOCALAPPDATA` y `USERPROFILE`, que `npx` y `node` necesitan en Windows **[M]**; el arreglo de `code-mode` (rellenar desde `os.environ`) se mantiene.
  - **NOT RUN en Windows** hasta el PC de pruebas: `npx.cmd` con argumentos seguros, el rechazo de uno inseguro, la terminación del árbol de `node`, el SHA-256 de un programa en una ruta con espacios y la lectura del registro con ACL heredadas.
- **Por qué:** es la regla del proyecto; el riesgo de `.cmd` es el único caso donde «sin shell» no es verdad.
- **Alternativas rechazadas:** prohibir `.cmd` (el caso más común en Windows); escapar los argumentos para `cmd.exe` (fácil de hacer mal; la lista blanca es comprobable).
- **Impacto:** spec `mcp-install` («Envoltorios de órdenes por lotes»); tarea 7.2.

### D19 · Matriz SEC: una fila nueva, SEC-18

- **Qué:** proponer **SEC-18 · Servidor de terceros instalado desde la conversación**. Propiedad: ningún programa instalado arranca sin la aprobación de su orden resuelta; arranca el programa mostrado (mismo SHA-256) con las variables mostradas por nombre; una herramienta cuya definición cambió no se llama; ninguna herramienta instalada corre sin caja salvo las marcadas `allow`; un fichero de la carpeta no arranca nada; ningún secreto sale en claro. Límites: sin aislamiento; las dependencias de un lanzador no se fijan; la conducta puede cambiar sin cambiar la lista. Numeración: SEC-16 es «Escritura en la carpeta de trabajo» (en `develop`) y `code-run` necesitará la 17 (su propuesta dice 16, tomada) **[M]**. Exige editar `scripts/check_sec_matrix.py`, `docs/security/sec-states.json` y la lista del plan maestro.
- **Por qué:** SEC-05 («MCP desconocido o argumentos inválidos») está `cubierto` y su propiedad es la lista a mano. Ampliarla con «salvo lo instalado» mezclaría una propiedad probada con una más débil (el mismo argumento de `code-run` D16).
- **Alternativas rechazadas:** ampliar SEC-05 (decisión 15); no tener fila.
- **Impacto:** tarea 6.4; filas afectadas además: SEC-01, SEC-03, SEC-05 (sus límites citan SEC-18), SEC-07 (`ask` → `uncertain`), SEC-12 (cuatro dominios de hash nuevos), SEC-14 (el registro no admite código del modelo), SEC-15 (presupuestos del índice y de `plan/2`).

### D20 · Cortes y dependencias

- **Qué:**

  | corte | qué se ve | depende de | tamaño **[I]** |
  |---|---|---|---|
  | **A** | Con el Mock y el sintético: `/mcp add synthetic -- <python> tests/fixtures/mcp/synthetic_server.py --state DIR` → caja de la orden → caja de las herramientas (todas `ask`) → `/mcp list` → `/agent` con el índice de solo nombres → plan con `mcp.describe` → plan con `synthetic.get_project_metadata` en la caja → resultado. `/mcp tools synthetic allow get_project_metadata` → la siguiente lectura sin caja. `/mcp off`, `/mcp remove`. Modo `rug-pull` del sintético → `tool_list_changed` y `/mcp review`. Servidor sintético de 40 herramientas: el índice ocupa < 600 caracteres y la pregunta se envía. Aviso de `.mcp.json`. Controles negativos de la tarea 5. | `code-mode` A2/A3 (en `develop`), `workspace-tools` (alcance `folder`) | L |
  | **B** | `mcp.search`; recuentos por encima del presupuesto; `/mcp send`; tipos `number` y listas de escalares; medición con Copilot real del índice (¿pide `describe`?, ¿escribe planes válidos con él?) y del arranque en frío de un lanzador | A; A4 de `code-mode` para Copilot real | M |
  | **C** | `plan/2` con `return` y caja de efectos; `/mcp import` del `.mcp.json` | A; `code-run` (cabecera de caja y módulo de procesos) si está fusionado | L |

  - **`code-run`:** el corte A reutiliza el **formato** de su cabecera (argv entre comillas, entorno, aviso fijo), no su código, para no esperar a una rama sin fusionar; si `code-run` entra antes, se usa su módulo (`harness/proc/tree.py`, la cabecera). Ninguno de los dos cambia `transport.py`.
  - **`agent-by-default`:** si una pregunta normal entra en el bucle, el índice viaja en cada pregunta y la cuenta de D9 se aplica a todas; por eso el corte A ya usa el índice. No bloquea.
- **Impacto:** `tasks.md`; plan por hitos (paso 2.4b) y plan por cortes (Corte 14).

## Qué hacen las herramientas de referencia

| | Claude Code **[C3]** | OpenCode **[C4]** | este diseño |
|---|---|---|---|
| añadir | `claude mcp add [--scope local\|project\|user] [-e K=V] NAME -- CMD ARGS`, sin confirmación | editar `opencode.json` (`type: local`, `command`, `environment`, `enabled`) | `/mcp add`, dos cajas |
| fichero del proyecto | `.mcp.json`; pide aprobar sus servidores antes de usarlos | `opencode.json` del proyecto, sin aprobación aparte **[NC]** | nunca arranca; importar con cajas (corte C) |
| herramientas | pregunta al primer uso; «no volver a preguntar» por herramienta | permitidas salvo regla `ask`/`deny` | `ask` por defecto; `allow` por herramienta |
| cambio de la lista | sin hash documentado **[NC]** | sin hash documentado **[NC]** | hash por herramienta en cada arranque |
| HTTP/OAuth | sí | sí (`type: remote`, OAuth) | fuera |
| catálogo | herramientas cargadas; búsqueda de herramientas cuando son muchas **[NC: detalle no confirmado hoy]** | todas cargadas | índice de nombres + `describe` |
| aislamiento | sandbox opcional, desactivado por defecto | ninguno | ninguno, y se dice |

## Risks / Trade-offs

- **R1** [El modelo no pide `describe` y adivina argumentos] → la política rechaza con motivo y la vuelta siguiente lo lleva; la excepción de servidores pequeños (D9). **Se mide** en el corte B; si falla mucho, la variante «nombres con argumentos» (decisión 8).
- **R2** [Fatiga de cajas: dos al añadir, una por plan `ask`] → `allow` por herramienta, una caja de efectos por plan en `plan/2`, ninguna por sesión. **Límite:** una persona puede aprobar sin leer.
- **R3** [Un servidor aprobado es malicioso] → ninguna mitigación técnica: lo dicen la caja, `SECURITY.md` y la deuda conocida.
- **R4** [El paquete cambia bajo la misma versión o por una dependencia] → versión fijada; **límite aceptado**: integridad no comprobada.
- **R5** [Re-aprobaciones tras actualizar `node` o `python`] → mensaje claro con `program_changed` y `/mcp review`; se acepta (decisión 5).
- **R6** [Herramientas reales con argumentos `object`/`array` quedan fuera] → se listan con su motivo; tipos ampliados en el corte B. Sin medir cuántas de un servidor típico **[I]**.
- **R7** [Un `describe` arranca un lanzador lento] → medir (D16); si pasa de unos segundos, guardar descripciones (decisión 9) o un servidor vivo por sesión.
- **R8** [La conducta cambia sin cambiar la lista] → no se detecta. Límite escrito.
- **R9** [Inyección en una descripción aprobada] → saneada, acotada, marcada, vista por la persona; el modelo puede obedecerla y su respuesta sigue siendo una propuesta.
- **R10** [`.cmd` en Windows] → lista blanca de caracteres (D18); NOT RUN hasta el PC de pruebas.
- **R11** [`plan/2` en Copilot real] → sin medir: no se construye el corte C antes de A4 y del corte B.

## Migration Plan

- Migración numerada (D17), solo aditiva. Las filas existentes no cambian; repetirla no cambia nada.
- La lista a mano y `HARNESS_MCP_CONFIG` no cambian: quien no use `/mcp add` no ve nada nuevo salvo el nombre reservado `mcp` (una lista a mano con un servidor `mcp` se rechaza con `reserved_server_name`; se dice en el runbook y en las notas de versión).
- Volver atrás: quitar `installed.json` deja los servidores instalados sin entrada (no arrancan); las filas de SQLite quedan como historial.

## Open Questions

- El texto exacto del aviso y de las cabeceras (inglés, como `approval-buttons` D5, o español).
- Si `/mcp add` sin `--` (`/mcp add NAME npx …`) se acepta cuando no hay opciones del harness.
- Si `/mcp list` muestra el SHA-256 del programa entero o corto.
- Qué hace `agent-by-default` exactamente (sin texto el 2026-11-29).

## Decisiones del dueño

Cada una con la recomendación, que vale como opción de trabajo mientras el dueño no diga otra cosa.

1. **Dónde vive el registro.** (a) Fichero del harness en `HARNESS_DATA_DIR/mcp/installed.json` con aprobaciones en SQLite; (b) solo SQLite; (c) escribir en `HARNESS_MCP_CONFIG`. **Recomiendo (a)** (D3).
2. **Alcance por defecto.** (a) `folder` si hay carpeta de trabajo, `--scope user` explícito si no; (b) `user` siempre; (c) por sesión. **Recomiendo (a)** (D4).
3. **`.mcp.json` de la carpeta.** (a) Ignorar con un aviso en A, `/mcp import` con cajas en C, nunca arranque automático; (b) ignorar siempre; (c) caja única al abrir la carpeta. **Recomiendo (a)** (D5).
4. **Caja al añadir.** (a) Caja con la orden resuelta, como `code-run`; (b) el comando escrito es el consentimiento, como Claude Code. **Recomiendo (a)** (D6).
5. **Lanzadores.** (a) Exigir versión fijada, con `--unpinned` y aviso; (b) solo avisar. **Recomiendo (a)**. Y **hash del programa**: re-aprobar si cambia. **Recomiendo sí** (D6).
6. **Estado inicial de una herramienta.** (a) `ask`; (b) `off`; (c) `allow`, como OpenCode. **Recomiendo (a)** (D8).
7. **`allow` y A3-12 dentro de `/agent`.** (a) Mantener A3-12: una `allow` con texto libre va a la caja en el bucle; (b) eximir las marcadas `allow` explícitamente, con la caja de aviso al marcarlas. **Recomiendo (b)**: es el «no volver a preguntar» de Claude Code, con el canal dicho al marcarla; sin ella, ninguna herramienta instalada con un argumento de texto correría nunca por regla en el bucle (D8).
8. **Forma del índice.** (a) Nombres, con los servidores pequeños enteros; (b) solo nombres siempre; (c) nombres con nombres de argumento. **Recomiendo (a)** (D9).
9. **Descripciones.** (a) No guardarlas: `describe` lista en vivo y comprueba el hash; (b) guardarlas saneadas en el registro. **Recomiendo (a)** (D10).
10. **Caja de envío.** (a) Sin caja para turnos de solo `workspace` y `mcp`; una por bucle para lo instalado; `/mcp send NAME on` en el corte B; (b) quitarla para todo lo instalado; (c) como hoy, sin excepciones. **Recomiendo (a)** (D15).
11. **Dónde vive `plan/2`.** (a) En este change, corte C; (b) un change propio. **Recomiendo (a)**, y moverlo sin cambiar su spec a un change propio si el paso 2.5 del plan por hitos empieza antes.
12. **Pasos `ask` terminales en `plan/2`.** **Recomiendo sí** (D11).
13. **HTTP/SSE y OAuth.** **Recomiendo fuera** de este change (D13).
14. **Guardar valores de secretos.** **Recomiendo no** en los cortes A y B (D14).
15. **Matriz SEC.** (a) Fila nueva SEC-18; (b) ampliar SEC-05. **Recomiendo (a)** (D19).
16. **Esquemas no soportados.** **Recomiendo** no ofrecerlos en A y añadir `number` y listas de escalares en B (D7).
17. **Interruptor general.** (a) Sin interruptor: `/mcp add` lo escribe solo la persona y cada alta tiene su caja; (b) desactivado hasta `HARNESS_MCP_INSTALL=on`, como `code-run`. **Recomiendo (a)**: `code-run` ejecuta código del modelo, aquí la orden la escribe la persona.
18. **Numeración.** Corte 14 en el plan por cortes y paso 2.4b del Hito 2. **Recomiendo** esa.

## Fuentes

Consultadas en estudios anteriores del repo; las marcadas **[NC]** no se volvieron a abrir el 2026-11-29.

- **[C1]** Cloudflare, «Code Mode» y «Code Mode: give agents an entire API in 1,000 tokens»: citadas y resumidas en `docs/estudios/2026-11-27-code-mode.md` §1.1 ([C1a], [C1b]).
- **[C2]** Anthropic, «Code execution with MCP»: estudio de code mode §1.2 ([C2]).
- **[C3]** Claude Code, *Connect Claude Code to tools via MCP* (`claude mcp add`, alcances, `.mcp.json`, avisos de servidores de terceros) y *Configure permissions*: https://code.claude.com/docs/en/mcp y https://code.claude.com/docs/en/permissions **[NC hoy]**.
- **[C4]** OpenCode, *MCP servers* y *Permissions*: https://opencode.ai/docs/mcp-servers/ y https://opencode.ai/docs/permissions/ (esta última citada en `code-run`) **[NC hoy]**.
- **[C5]** Invariant Labs, «MCP Security Notification: Tool Poisoning Attacks» (2025), sobre descripciones con instrucciones ocultas, *rug pull* y sombreado de herramientas **[NC hoy]**.
- **[C6]** Model Context Protocol, *Security Best Practices* de la especificación **[NC hoy]**.
- **[C7]** Model Context Protocol, especificación, *Tools* → *Tool annotations*: las anotaciones son pistas y no deben usarse para decisiones de seguridad con servidores no confiables **[NC hoy]**.
- Repo: `harness/mcp/config.py`, `client.py`, `policy.py`, `plan.py`, `plan_prompt.py`, `loop.py`, `harness/workspace/server.py`, `harness/shell/commands.py`, `SECURITY.md`, `docs/security/sec-matrix.md`, `openspec/changes/mcp-gateway/`, `openspec/changes/code-mode/`, `docs/estudios/2026-11-27-code-mode.md`, `docs/estudios/2026-11-27-hooks.md`, `code-run` en `f7828c5`.

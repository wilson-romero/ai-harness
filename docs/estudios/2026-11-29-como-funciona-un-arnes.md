# Cómo funciona un harness: OpenCode, Codex, Claude Code y ai-harness

Estudio para el dueño y sus compañeros. Fecha: 2026-11-29. Rama base: `develop` en `fff5708`.

La pregunta: ¿cómo funciona por dentro un harness de agente como OpenCode, Codex o Claude Code? Este estudio lo explica pieza a pieza y pone al lado cómo lo hace `ai-harness`.

La tesis del proyecto es que Copilot Web solo habla. `ai-harness` le da manos (leer, buscar y editar ficheros, llamar a herramientas) y memoria (las notas del vault). Nunca será tan rápido como un agente con API, y no importa: el objetivo es aprender cómo funciona la IA generativa y demostrar que las herramientas que nos dan se pueden llevar más lejos.

## Fuentes y convenciones

| Fuente | Qué se leyó | Versión |
|---|---|---|
| OpenCode | Código fuente, clonado en superficial y leído sin ejecutar nada. El repositorio `sst/opencode` redirige a `anomalyco/opencode` | Commit `1564bd56ea7e733e98f5a017aa9eb63d92e9f472`, 2026-11-29, rama `dev` |
| Codex CLI | Código fuente de `openai/codex`, sobre todo `codex-rs/`, leído igual | Commit `8b2a4a40a9fd10b7371ceaaf4d9b3d2cdcdef4df`, 2026-11-29, rama `main` |
| Claude Code | Solo su documentación pública. No es código abierto: aquí no se dice nada de sus tripas que la documentación no diga | https://code.claude.com/docs/en/ (antes `docs.claude.com/en/docs/claude-code/`), leída el 2026-11-29 |
| ai-harness | El código de `develop` y el plan por hitos | `fff5708` |

- Cada afirmación sobre OpenCode o Codex lleva la ruta del fichero, relativa a la raíz de su repositorio. Así quien quiera puede ir a mirarla.
- Cada afirmación sobre Claude Code lleva la página de su documentación. Lo que se deduce y no está escrito allí va marcado **(deducido)**.
- Se describe y se cita. No se copia código de ninguno de los tres a este repositorio.
- Las ramas que el encargo da como **en curso** (`code-run`, `agent-by-default`, `loop-prompt-economy`, `mcp-install`, `memory-remember`) no estaban en el remoto el 2026-11-29. Se nombran como en curso, sin describir su contenido. De `memory-remember` sí hay una propuesta en `develop` (`openspec/changes/memory-remember/proposal.md`).

Estudios anteriores que este no repite: [OpenCode por dentro](2026-11-25-arquitectura-opencode.md) (el runner y el modelo de datos, a fondo), [Fundamentos de un harness](../aprendizaje/fundamentos-de-un-harness.md) (el mapa de piezas, con ejercicios), [code mode](2026-11-27-code-mode.md) y [hooks](2026-11-27-hooks.md). La arquitectura de `ai-harness` dibujada en C4 está en [`docs/arquitectura/c4.md`](../arquitectura/c4.md).

---

## 1. El bucle

### La idea en palabras sencillas

Un modelo de lenguaje solo convierte texto en texto. No puede abrir un fichero ni ejecutar nada. El **harness** es el programa que lo rodea: le manda la tarea y una lista de herramientas, lee lo que contesta y, si pide una herramienta, la ejecuta él y le devuelve el resultado. Y vuelta a empezar.

Ese ir y venir es **el bucle del agente**. Se para cuando el modelo contesta sin pedir ninguna herramienta, o cuando se llega a un tope.

```text
   persona
     |  "arregla el test que falla"
     v
 +------------------------------------------------------------+
 | HARNESS                                                    |
 |                                                            |
 |  1. arma el prompt: instrucciones + herramientas +         |
 |     historial + la tarea                                   |
 |            |                                               |
 |            v                                               |
 |  2. llama al modelo  --------------------->  MODELO        |
 |                                              (piensa)      |
 |  3. lee la respuesta <---------------------  "texto" o     |
 |            |                                 "usa read(x)" |
 |            v                                               |
 |     ¿pide herramientas?                                    |
 |        | no                     | sí                       |
 |        v                        v                          |
 |   respuesta final     4. ¿está permitido? (reglas,         |
 |   a la persona           pregunta a la persona)            |
 |                                 |                          |
 |                                 v                          |
 |                       5. ejecuta (leer, editar, shell)     |
 |                                 |                          |
 |                                 v                          |
 |                       6. el resultado vuelve al            |
 |                          historial -> paso 1               |
 +------------------------------------------------------------+
```

Lo que cambia entre un harness y otro no es la forma del bucle, que es casi la misma en los cuatro. Cambia dónde vive, cómo sabe que una vuelta ha terminado, cómo se representa una llamada a herramienta, si varias llamadas corren a la vez y si la respuesta se ve mientras llega.

### OpenCode

- **Dónde vive.** En `packages/core/src/session/runner/llm.ts`, función `drain`. Alterna «avanzar al paso siguiente» y «ejecutar un paso». Entre paso y paso lee la bandeja de la sesión (`session/inbox.ts`), por donde entran los mensajes que la persona escribe mientras el agente trabaja.
- **Un paso.** En `packages/core/src/session/runner/step.ts`, `attempt`. Una llamada al modelo en *stream*.
- **Cómo se representa una llamada.** Con llamadas a herramientas nativas: el proveedor manda un evento `tool-call` con nombre y argumentos. La capa de modelos es una biblioteca propia (`packages/ai`), con un adaptador por protocolo (`packages/ai/src/protocols/`).
- **En paralelo.** Cada `tool-call` arranca su ejecución en cuanto llega, mientras el modelo sigue escribiendo, y al final del *stream* el paso espera a todas (`step.ts`).
- **Cuándo termina.** Cuando ninguna herramienta se llamó en el paso (`needsContinuation`, en `runner/publish-llm-event.ts`). Si el agente tiene tope de pasos, al llegar a él se añade un aviso (`runner/max-steps.ts`) y se pide una respuesta sin herramientas.
- **Streaming.** Todo es un evento en un bus. Los eventos se guardan en SQLite y salen por SSE hacia la terminal o la app (`packages/server/src/handlers/event.ts`).

### Codex

- **Dónde vive.** En `codex-rs/core/src/session/turn.rs`, función `run_turn`. Cada iteración hace una petición a la Responses API de OpenAI (`run_sampling_request`).
- **Cómo se representa una llamada.** Como elementos de la respuesta: `FunctionCall` para herramientas con esquema JSON, `CustomToolCall` para herramientas de texto libre con gramática (como `apply_patch`) y otros tipos (`turn.rs`, `core/src/tools/router.rs`).
- **En paralelo.** Siempre pide `parallel_tool_calls: true` (`turn.rs`). Las herramientas que lo admiten corren a la vez y las demás de una en una, con un candado de lectura o de escritura (`core/src/tools/parallel.rs`).
- **Cuándo termina.** Cuando la respuesta no deja nada que seguir y no hay entrada pendiente (`needs_follow_up`, en `turn.rs`).
- **Streaming.** Una conexión WebSocket por vuelta, con SSE de respaldo (`core/src/client.rs`). La terminal es un cliente de un servidor de la aplicación (`tui/src/app_server_session.rs`).

### Claude Code

- **Cómo lo describe.** Un bucle de tres fases, «reunir contexto, actuar, verificar», que se repiten hasta acabar la tarea. La persona puede interrumpir en cualquier momento (https://code.claude.com/docs/en/how-claude-code-works).
- **Cuándo termina.** Cuando el modelo responde sin llamadas a herramientas (https://code.claude.com/docs/en/agent-sdk/agent-loop).
- **En paralelo.** Según el SDK, las herramientas de solo lectura (Read, Glob, Grep) pueden correr a la vez y las que cambian algo (Edit, Write, Bash), en orden. Que la CLI haga lo mismo es **(deducido)**: la documentación lo dice del SDK, que «usa el mismo bucle» (misma página).
- **Streaming.** El SDK emite trozos de texto y de argumentos mientras llegan; en la CLI, `--output-format stream-json` (https://code.claude.com/docs/en/headless).

### ai-harness

- **Dónde vive.** En `harness/mcp/loop_flow.py`, `run_loop`, que corre cuando la persona escribe `/agent`. Una pregunta de una sola vuelta es `/plan` (`harness/mcp/plan_flow.py`).
- **Cómo se representa una llamada.** No hay llamadas nativas. El modelo escribe en su respuesta un **plan JSON** `ai-harness/plan/1` con un nonce y una lista de pasos, y el harness lo valida (`harness/mcp/plan.py`). Es la sección 3.
- **Varias a la vez.** Un plan lleva hasta 10 pasos (`MAX_STEPS`) que el harness ejecuta **uno detrás de otro** (`harness/mcp/plan_run.py`). No hay paralelismo; lo que se gana es hacer varias cosas en una sola vuelta.
- **Cuándo termina.** Cuando la respuesta no trae plan: es la respuesta final. También se para si un plan se rechaza dos veces, si la persona no aprueba, si la respuesta llegó incompleta o al tope de vueltas (5 por defecto, 10 como máximo), que acaba con una vuelta de cierre sin catálogo (`harness/mcp/loop.py`, `loop_flow.py`).
- **Streaming.** No hay. La respuesta se lee entera cuando la página deja de cambiar (`harness/providers/copilot_web.py`, `await_reply`). Mostrarla mientras llega es la medida V3 del plan por hitos.

### Dónde están las manos

En un harness con API, el modelo pide una herramienta por un canal estructurado y el harness la ejecuta. En `ai-harness` el canal es el propio texto de la respuesta, leído de una página web, y todo lo que en una API viene hecho lo hace el harness a mano.

```mermaid
flowchart LR
  subgraph api["Harness con API: OpenCode, Codex, Claude Code"]
    direction TB
    a1["Harness"] -->|"petición HTTP:<br/>mensajes + lista de<br/>herramientas con esquema"| a2["API del modelo"]
    a2 -->|"stream: texto y<br/>tool_call con nombre,<br/>argumentos JSON e id"| a1
    a1 -->|"ejecuta: leer, editar, shell"| a3[("Ficheros y shell")]
    a1 -->|"resultado ligado<br/>al id de la llamada"| a2
  end
  subgraph web["Harness sobre una página: ai-harness"]
    direction TB
    w1["Harness"] -->|"teclea un texto:<br/>instrucciones, nonce,<br/>catálogo, datos marcados"| w2["Edge: Copilot Web"]
    w2 -.->|"lee el DOM cuando<br/>la página deja de cambiar"| w1
    w1 -->|"busca UN bloque json<br/>con el nonce y lo valida"| w4["Plan validado"]
    w4 -->|"ejecuta tras la regla<br/>o la caja"| w3[("Carpeta de trabajo<br/>y servidores MCP")]
    w1 -->|"resultados como texto<br/>entre marcas"| w2
  end
  style api stroke-dasharray:5 5
  style web stroke-dasharray:5 5
```

### OpenCode en un diagrama de contenedores

Solo lo leído en su código (commit `1564bd5`).

```mermaid
flowchart TB
  person(["«Persona»"])
  subgraph oc["OpenCode"]
    cli["«Contenedor: Bun»<br/>CLI y TUI<br/>packages/cli, packages/tui"]
    server["«Contenedor: HTTP + SSE»<br/>Servidor<br/>packages/server"]
    core["«Contenedor: Effect»<br/>Núcleo: runner, herramientas,<br/>permisos, compactación<br/>packages/core/src"]
    ai["«Contenedor»<br/>Cliente de modelos<br/>packages/ai"]
    cm["«Contenedor»<br/>Intérprete de code mode<br/>packages/codemode"]
    db[("«Contenedor: SQLite»<br/>eventos y sesiones<br/>core/src/session/sql.ts")]
    snap[("«Contenedor: git»<br/>repo de snapshots<br/>core/src/snapshot.ts")]
  end
  llm["«Sistema externo»<br/>APIs de modelos"]
  mcp["«Sistema externo»<br/>Servidores MCP"]
  fs[("Ficheros y shell")]
  person --> cli
  cli -->|"HTTP"| server
  server -->|"SSE"| cli
  server --> core
  core --> ai --> llm
  core --> cm
  core --> mcp
  core --> fs
  core --> db
  core --> snap
  style oc stroke-dasharray:5 5
```

La terminal es un cliente HTTP de un servidor local. El núcleo vive en `packages/core/src`: el bucle en `session/runner/`, las herramientas en `tool/plugin/`, los permisos en `permission.ts` y la compactación en `session/compaction.ts`. Las funciones incorporadas (el modo plan, los agentes, las herramientas) son a su vez plugins internos (`core/src/plugin/internal.ts`). Los snapshots para deshacer son un repositorio git aparte en el directorio de datos.

### Codex en un diagrama de contenedores

Solo lo leído en su código (commit `8b2a4a4`).

```mermaid
flowchart TB
  person(["«Persona»"])
  subgraph cx["Codex CLI"]
    tui["«Contenedor: Rust»<br/>TUI<br/>codex-rs/tui"]
    app["«Contenedor: JSON por stdio o WS»<br/>App-server<br/>codex-rs/app-server"]
    core["«Contenedor: Rust»<br/>Núcleo: run_turn, herramientas,<br/>exec policy, compactación<br/>codex-rs/core"]
    sbx["«Contenedor: SO»<br/>Sandbox: Seatbelt, bwrap+seccomp,<br/>token restringido<br/>codex-rs/sandboxing"]
    v8["«Contenedor: V8»<br/>Host de code mode<br/>codex-rs/code-mode-host"]
    roll[("«Contenedor: JSONL»<br/>rollouts de sesión<br/>codex-rs/rollout")]
    state[("«Contenedor: SQLite»<br/>estado<br/>codex-rs/state")]
  end
  api["«Sistema externo»<br/>Responses API"]
  mcp["«Sistema externo»<br/>Servidores MCP"]
  fs[("Ficheros y shell")]
  person --> tui
  tui --> app --> core
  core -->|"WebSocket o SSE"| api
  core --> sbx --> fs
  core --> v8
  core --> mcp
  core --> roll
  core --> state
  style cx stroke-dasharray:5 5
```

La terminal habla con un *app-server*, igual que los SDK (`sdk/python` arranca `codex app-server`). El núcleo (`codex-rs/core`) decide cada orden con unas reglas (`core/src/exec_policy.rs`) y la ejecuta dentro de un sandbox del sistema operativo (`sandboxing/src/manager.rs`). Las sesiones se guardan como JSONL (`rollout/src/recorder.rs`) con un índice en SQLite (`state/src/sqlite.rs`).

---

## 2. Pieza a pieza

Cada pieza sigue el mismo orden: qué es, cómo la hacen los tres, cómo la hace hoy `ai-harness` y qué nos falta o qué elegimos distinto.

### 2.1 El prompt de sistema y cómo se describen las herramientas

**Qué es.** El texto fijo que el modelo recibe antes de la conversación: quién es, cómo trabajar, el entorno. Las herramientas se le describen aparte, con su nombre, una descripción y un esquema de argumentos.

**OpenCode.** Un texto base corto (`packages/core/src/session/runner/prompt/system.txt`) y textos por familia de modelo (`core/src/plugin/system-prompt/*.txt`), elegidos por el nombre del modelo (`core/src/plugin/optimize.ts`). Detrás va un bloque de instrucciones con fecha, carpeta, plataforma, `AGENTS.md` y la lista de Skills (`core/src/session/model-request.ts`, `core/src/instructions/builtins.ts`). Si una instrucción cambia, no reescribe el prompt: añade un mensaje con el cambio, para no romper la caché del prompt (`session/instruction-state.ts`). Los esquemas de las herramientas se convierten a JSON Schema (`core/src/tool/runtime.ts`).

**Codex.** Instrucciones base por modelo en un catálogo (`codex-rs/models-manager/models.json`, con respaldo en `models-manager/prompt.md`). Se añade un «estado del mundo» por piezas: los permisos y el sandbox en vigor, el entorno, `AGENTS.md`, el modo, los Skills y la memoria (`core/src/context/world_state/`). Se vuelve a calcular en cada paso y solo se envía lo que cambió (`turn.rs`, `record_step_world_state_if_changed`). Las herramientas van como funciones con esquema JSON o como texto libre con una gramática Lark, que es el caso de `apply_patch` (`core/assets/tools/apply_patch.lark`).

**Claude Code.** El prompt se puede sustituir (`--system-prompt`) o ampliar (`--append-system-prompt`) (https://code.claude.com/docs/en/cli-reference). Claude Code añade su contexto como «recordatorios del sistema»: los `CLAUDE.md`, el estilo de salida o el aviso de que un fichero cambió (https://code.claude.com/docs/en/how-claude-code-works). Las herramientas de MCP se difieren: al principio solo entran sus nombres, y la definición se carga con `ToolSearch` cuando hace falta (https://code.claude.com/docs/en/mcp).

**ai-harness hoy.** No controlamos el prompt de sistema de Copilot: no lo vemos ni lo cambiamos. Lo que hace sus veces es un bloque de instrucciones del harness que va primero en cada pregunta `/plan` o `/agent`: la gramática del plan, un ejemplo con el nonce de esa pregunta y el catálogo (`harness/mcp/plan_prompt.py`). El catálogo tiene una línea por herramienta de lectura, con sus argumentos y límites, y sale **solo** de la lista local que escribe la persona, nunca de lo que un servidor dice de sí mismo. Tiene un tope de 64 herramientas y 8000 caracteres. `/context` enseña lo que se envía.

**Qué nos falta o qué elegimos distinto.** Elegido: no fiarse de las descripciones de los servidores, porque son texto ajeno que podría dar órdenes al modelo. Falta: enviar solo lo que cambió, como Codex y OpenCode, para no repetir el catálogo en cada vuelta. Está diseñado para la memoria (`prompt-economy`, tareas 5.x) y encargado para el lazo (`loop-prompt-economy`, en curso).

### 2.2 Las herramientas: leer, buscar, editar, escribir, shell y web

**Qué es.** Lo que el agente puede hacer. El punto más instructivo es **cómo se edita**. Hay tres formatos: fichero entero (se reescribe todo), buscar y reemplazar (un trozo exacto por otro) y parche (un diff con contexto).

**OpenCode.** `read`, `edit`, `write`, `patch`, `glob`, `grep` (con ripgrep), `shell` (con PTY persistente), `webfetch`, `websearch`, `todowrite`, `subagent`, `question` y `skill` (`packages/core/src/plugin/internal.ts`). El formato de edición depende del modelo: los GPT-5 reciben `patch` y pierden `edit` y `write`; los demás, al revés (`core/src/tool/model-policy.ts`, `usesPatch`). `edit` busca el texto exacto y, si falla, prueba con comillas y guiones normalizados y luego sin espacios finales (`core/src/tool/plugin/edit.ts`). No encontré la regla de leer antes de editar.

**Codex.** No tiene herramientas propias para leer, listar ni buscar: el modelo usa la shell (`exec_command`, `core/src/unified_exec/`). Para editar usa `apply_patch`, un parche con su propio sobre: `*** Begin Patch`, bloques `*** Add File`, `*** Update File` o `*** Delete File` con líneas `+`, `-` y de contexto, y `*** End Patch` (`core/assets/tools/apply_patch.lark`). Lo aplica buscando el contexto exacto, después sin espacios finales y después sin espacios a los lados (`apply-patch/src/seek_sequence.rs`). Tiene además `update_plan`, `view_image`, `web_search` y `request_user_input` (`core/src/tools/spec_plan.rs`).

**Claude Code.** Read, Write, Edit, Glob, Grep, Bash, WebFetch, WebSearch, Agent, NotebookEdit, LSP y otras (https://code.claude.com/docs/en/tools-reference). Edit es buscar y reemplazar: `old_string` tiene que aparecer exactamente una vez, salvo `replace_all`. Para los modelos anteriores hay que leer el fichero antes de editarlo; los más nuevos pueden saltarse la lectura si leer no pediría permiso. En macOS y Linux, Glob y Grep no están por defecto: el modelo usa `find` y `grep` por Bash (misma página).

**ai-harness hoy.** Seis herramientas de la carpeta de trabajo, todas en una tabla del código (`harness/workspace/server.py`, `TOOLS`):

- `read`: 200 líneas numeradas por defecto, 400 como máximo.
- `list`: los nombres de una carpeta, con los enlaces marcados.
- `glob`: un patrón de nombres, sin vuelta atrás (`harness/workspace/search.py`).
- `grep`: una expresión regular en un proceso aparte que se mata si tarda (`harness/workspace/matcher.py`).
- `write`: crea un fichero **nuevo**.
- `edit`: cambia `old_lines`, que deben aparecer exactamente una vez, por `new_lines`, en un fichero leído antes en la sesión (`harness/workspace/write.py`).

No hay borrar, mover, shell (`code-run`, en curso) ni web. Copilot sí busca en la web por su cuenta, dentro de su página, y el harness no ve ni controla esa búsqueda.

**Qué nos falta o qué elegimos distinto.** Elegido: buscar y reemplazar por líneas, como Claude Code. Es lo más fácil de enseñar en una caja de aprobación y lo más difícil de malinterpretar, y no hay coincidencia aproximada: si no aparece exactamente una vez, se rechaza. Falta: ejecutar órdenes (en curso) y leer varios ficheros de una vez (V2 del plan).

### 2.3 Permisos y aprobación

**Qué es.** Quién decide si una acción se hace: una regla (permitir, preguntar, denegar) o la persona en el momento. Lo interesante es «permitir siempre»: qué se guarda cuando la persona dice que sí.

**OpenCode.** Reglas ordenadas `{action, resource, effect}` en las que gana la última que coincide (`packages/schema/src/permission.ts`, `core/src/permission/policy.ts`). Por defecto casi todo está permitido; solo leer `*.env` pregunta (`packages/schema/src/agent.ts`). La persona responde «una vez», «siempre» o «rechazar». «Siempre» guarda un patrón por proyecto en SQLite (`core/src/permission/saved.ts`). En la shell, un analizador propio parte la orden en subórdenes, y el patrón que se guarda es un prefijo con comodín, como `git status *` (`core/src/shell/permissions.ts`).

**Codex.** Cuatro políticas: `untrusted`, `on-request` (la de por defecto), `granular` y `never` (`codex-rs/protocol/src/protocol.rs`, `AskForApproval`). La persona puede aprobar una vez, aprobar para la sesión o aprobar y guardar una regla de prefijo (`ReviewDecision`). Las reglas son ficheros `.rules` en Starlark con `prefix_rule(pattern, decision=allow|prompt|forbidden)` (`execpolicy/README.md`, `core/src/exec_policy.rs`). No hay lista de órdenes seguras, solo un detector de órdenes peligrosas (`shell-command/src/command_safety/is_dangerous_command.rs`).

**Claude Code.** Modos (`default`, `acceptEdits`, `plan`, `auto`, `dontAsk`, `bypassPermissions`) y reglas como `Bash(npm run *)` o `Read(./.env)`, evaluadas en el orden denegar, preguntar, permitir (https://code.claude.com/docs/en/permissions). «Sí, y no volver a preguntar» guarda la regla en el proyecto para Bash y WebFetch, y para las ediciones vale hasta el final de la sesión (misma página).

**ai-harness hoy.**

- **Deny by default.** Solo existe lo que la lista local declara, por servidor, herramienta y argumento (`harness/mcp/policy.py`).
- **Lecturas por regla.** Una lectura marcada `auto_read` corre sin caja (`harness/mcp/plan_flow.py`); `HARNESS_AUTO_READ=off` lo apaga.
- **La caja del plan.** El resto se aprueba con botones o tecleando 8 caracteres del hash. La aprobación va ligada a los bytes exactos del plan, caduca y se usa una vez (`harness/skills/approvals.py`, `harness/mcp/plan_run.py`).
- **Escribir.** Cada fichero tiene su caja con el diff exacto (`harness/workspace/write_flow.py`).
- **Lo que sale de la máquina.** La primera vuelta que lleva resultados de un servidor MCP a Copilot también pide la caja (`loop_flow.py`, `_consent`). Lo leído de la carpeta sale sin preguntar, salvo con `/workspace send off` (`harness/workspace/session.py`).

**Qué nos falta o qué elegimos distinto.** Falta «permitir siempre». Hoy cada escritura pide su caja, y en una tarea de diez ediciones eso cansa. Es el hueco 3 de la sección 4.

### 2.4 Sandbox

**Qué es.** Un límite que pone el sistema operativo a lo que puede tocar un proceso, por si una regla falla.

**OpenCode.** No encontré ningún sandbox del sistema. Lo que su código llama *sandbox* son espacios de trabajo remotos (`packages/core/src/workspace.ts`). Su `SECURITY.md` dice que los permisos son una ayuda de uso, no un aislamiento (estudio del 2026-11-25).

**Codex.** El más completo de los tres. Tiene tres modos: `read-only` (por defecto), `workspace-write` y `danger-full-access` (`codex-rs/protocol/src/config_types.rs`). En macOS usa Seatbelt con un perfil que lo deniega todo por defecto (`sandboxing/src/seatbelt_base_policy.sbpl`); en Linux, bubblewrap y seccomp (`linux-sandbox/src/`); en Windows, un token restringido (`windows-sandbox-rs/`). La red pasa por un proxy con lista de permitidos (`network-proxy/README.md`). Si el sandbox bloquea una orden, se puede pedir permiso para repetirla fuera (`core/src/tools/orchestrator.rs`).

**Claude Code.** Un sandbox opcional, apagado por defecto, para Bash y sus hijos: Seatbelt en macOS, bubblewrap en Linux y WSL2, nada en Windows nativo (https://code.claude.com/docs/en/sandboxing). Read, Edit y Write no pasan por él: siguen las reglas de permisos (misma página).

**ai-harness hoy.** Ninguno, y lo dice: «el harness no dice que aísle nada» (plan por hitos, «Reglas que valen para todo»). Lo que tiene es confinamiento propio: la carpeta se acepta una vez (`harness/workspace/root.py`), cada ruta se confina sin seguir enlaces (`harness/workspace/paths.py`) y hay nombres que nunca se leen (`harness/workspace/rules.py`).

**Qué nos falta o qué elegimos distinto.** Elegido: no prometer un aislamiento que no se puede dar igual en macOS y en Windows (`openspec/config.yaml`: el mismo código en las dos). Cuando llegue ejecutar órdenes (`code-run`, en curso), la defensa será la aprobación de cada orden, no un sandbox. Codex es el modelo de cómo se haría bien.

### 2.5 Ficheros de instrucciones del proyecto: AGENTS.md y CLAUDE.md

**Qué es.** Un fichero en el repositorio que le dice al agente cómo trabajar allí: cómo se prueba, qué no se toca.

**OpenCode.** Busca `AGENTS.md` y `CLAUDE.md` subiendo desde la carpeta hasta la raíz del proyecto, y en cada carpeta prefiere `AGENTS.md`. También lee uno global (`packages/core/src/config/plugin/instruction.ts`). Al leer un fichero de una subcarpeta, carga el `AGENTS.md` que haya cerca (`core/src/tool/plugin/read.ts`). Cada uno entra en el prompt de sistema como `Instructions from: <ruta>` (`core/src/instruction-discovery.ts`).

**Codex.** Recorre desde la raíz del proyecto (la que tiene `.git`) hasta la carpeta actual. En cada carpeta busca `AGENTS.override.md` y después `AGENTS.md`, más un global en `$CODEX_HOME`, con un tope de 32 KiB entre todos (`codex-rs/core/src/agents_md.rs`, `config/src/config_toml.rs`). En un proyecto no confiable no carga nada. Entra como mensaje **de usuario**, no de sistema (`core/src/context/user_instructions.rs`).

**Claude Code.** Lee `CLAUDE.md` en cuatro sitios (gestionado, usuario, proyecto y local), desde la raíz hasta la carpeta actual. Los de subcarpetas se cargan cuando se trabaja en ellas, y admiten `@ruta` para importar otros ficheros (https://code.claude.com/docs/en/memory). Desde la versión 2.1.277 lee `AGENTS.md` solo si no hay ningún `CLAUDE.md` (misma página).

**ai-harness hoy.** No lee ni `AGENTS.md` ni `CLAUDE.md` de la carpeta de trabajo. Lo más parecido es la memoria del proyecto: las notas del vault entran **como datos no confiables**, entre marcas con nonce (`harness/memory/context.py`, `<<<MEMORIA {nonce}`).

**Qué nos falta o qué elegimos distinto.** Falta, y está en el plan (paso 3.5: «`AGENTS.md` de la carpeta como datos»). Aquí `ai-harness` elige distinto a propósito: los tres tratan `AGENTS.md` como instrucción con autoridad, y nosotros como dato. Un repositorio clonado puede traer un `AGENTS.md` escrito para engañar al agente. Codex se protege con la confianza del proyecto; nosotros, con que un dato nunca manda. Es el hueco 2.

### 2.6 Gestión del contexto: recortar y resumir

**Qué es.** El modelo tiene una ventana de contexto limitada. Hay dos defensas: recortar lo que devuelve una herramienta y, cuando la conversación ya no cabe, **compactar**, es decir, resumirla y seguir desde el resumen.

**OpenCode.**

- **Recorte.** 2000 líneas o 50 KiB por resultado; el texto entero queda en un fichero durante 7 días (`packages/core/src/tool-output.ts`).
- **Cuándo compacta.** Antes de cada paso, cuando la estimación pasa del límite del modelo menos una reserva del 15 %, de al menos 16 000 tokens (`core/src/session/compaction.ts`, `RESERVE_SHARE`, `RESERVE_MIN`). Empieza a preparar el resumen en segundo plano 60 000 tokens antes (`PRECOMPUTE_LEAD`).
- **Qué guarda el resumen.** Objetivo, requisitos, decisiones, estado del trabajo, siguiente paso, hasta 15 ficheros relevantes y contexto importante, con rutas y errores exactos (`SUMMARY_TEMPLATE`). Además conserva literales los últimos 15 000 tokens.

**Codex.**

- **Recorte.** 10 000 tokens por resultado, con cabeza y cola y una marca en medio (`codex-rs/models-manager/models.json`, `utils/output-truncation/src/lib.rs`).
- **Cuándo compacta.** Al 90 % de la ventana o al límite que se configure (`protocol/src/openai_models.rs`). Puede ser antes de la vuelta, en medio o después.
- **Qué guarda.** Un resumen «de traspaso»: progreso, decisiones, restricciones, siguientes pasos y datos críticos (`prompts/templates/compact/prompt.md`). Lo acompañan los últimos mensajes reales de la persona, hasta 20 000 tokens, y el contexto inicial vuelto a poner (`core/src/compact.rs`).

**Claude Code.** Compacta sola cerca del límite de la ventana. `/compact [instrucciones]` lo hace a mano y con un foco (https://code.claude.com/docs/en/context-window). Tras compactar se vuelven a leer de disco el `CLAUDE.md` raíz, la memoria y hasta 5 ficheros modificados hace poco (misma página). Bash devuelve unos 30 000 caracteres en línea; lo que pase de ahí va a un fichero (https://code.claude.com/docs/en/tools-reference).

**ai-harness hoy.**

- **Recorte.** Sí: 4 KiB por paso (dos tercios de cabeza y uno de cola), 12 KiB por vuelta y 28 000 caracteres por envío (`harness/mcp/loop.py`). El bloque de memoria tiene un tope de 8192 bytes (`harness/memory/config.py`).
- **Compactación.** No hay. La conversación vive en Copilot, que no nos dice cuántos tokens lleva ni cuándo empieza a olvidar. `/new` abre una conversación limpia.

**Qué nos falta o qué elegimos distinto.** Falta resumir el contexto. Sin contador de tokens no se puede disparar por umbral como hacen los tres, así que hay que usar otra medida. Es el hueco 1.

### 2.7 Sesiones y reanudar

**Qué es.** Guardar una conversación para seguirla más tarde, o bifurcarla.

**OpenCode.** SQLite (`opencode.db`) construido con eventos (`packages/core/src/session/sql.ts`, `session/projector.ts`). `opencode run --continue` o `--session`, y `Session.fork` copia el historial hasta un mensaje (`core/src/session.ts`). Tras una caída, las llamadas que quedaron «en curso» se marcan fallidas (`runner/llm.ts`, `settleStaleToolCalls`).

**Codex.** Un JSONL por sesión en `~/.codex/sessions/AAAA/MM/DD/` (`codex-rs/rollout/src/`), con `codex resume` y `codex fork` (`cli/src/main.rs`).

**Claude Code.** JSONL por sesión, `--continue`, `--resume` y `--fork-session`, con 30 días de retención (https://code.claude.com/docs/en/sessions).

**ai-harness hoy.** Sesiones en SQLite (`harness/core/service.py`, `harness/storage/`), `/sessions` y `/resume N|ID` (`harness/shell/commands.py`). Cada sesión de Copilot tiene su conversación remota. El texto solo se guarda si el proveedor es sintético (el Mock). Un lazo `/agent` cortado no se reanuda: se marca `abandoned` (`loop_flow.py`, `recover_loops`).

**Qué nos falta o qué elegimos distinto.** Elegido: no guardar texto real, porque el repositorio es público y los datos son de la empresa. Falta: reanudar un lazo por pasos (deuda conocida del plan).

### 2.8 Deshacer: checkpoints y snapshots

**Qué es.** Volver los ficheros a como estaban antes de que el agente los tocara.

**OpenCode.** Un repositorio git en la sombra, aparte del tuyo, con una foto al principio y al final de cada paso (`packages/core/src/snapshot.ts`, `session/runner/step.ts`). Revertir restaura los ficheros que tocaron los mensajes posteriores, y se puede deshacer el revertir (`core/src/session/revert.ts`). Solo funciona en proyectos git.

**Codex.** Hoy no deshace ficheros. La función `undo` (*ghost commit*) está marcada `Removed` (`codex-rs/features/src/lib.rs`). `thread/revert` corta el historial de la conversación y, según su propio comentario, «no revierte los cambios locales de ficheros» (`app-server-protocol/src/protocol/v2/thread.rs`).

**Claude Code.** Un checkpoint por cada mensaje de la persona, los 100 últimos, y `/rewind` restaura código, conversación o los dos (https://code.claude.com/docs/en/checkpointing). No sigue los cambios hechos por Bash en ficheros que no editó con sus herramientas (misma página).

**ai-harness hoy.** Antes de cada escritura se guarda la copia previa en `HARNESS_DATA_DIR/workspace-undo/`, las 20 últimas (`harness/workspace/undo.py`, `KEEP_LAST`). `/undo` devuelve la última escritura de `/plan` en la sesión, **un nivel y sin rehacer**, con su propia caja y su diff (`harness/workspace/undo_flow.py`). Rechaza el deshacer si el fichero cambió desde que el harness lo escribió (`changed_since_apply`).

**Qué nos falta o qué elegimos distinto.** Elegido: un nivel y con caja, la versión más fina que enseña la idea. Falta: varios niveles, o la foto por vuelta de OpenCode. Dato curioso: Codex, que es de los grandes, quitó el suyo.

### 2.9 Subagentes

**Qué es.** Un agente que lanza a otro con su propio contexto para una subtarea (explorar, investigar) y recibe solo el resultado. Ahorra contexto al principal.

**OpenCode.** La herramienta `subagent` (`packages/core/src/tool/plugin/subagent.ts`) crea una sesión hija con contexto limpio, el modelo y los permisos de su agente, y siempre en segundo plano. Cuando la hija acaba, su último texto entra en la bandeja del padre como `<background-result>` (`core/src/session/execution/subagent-report.ts`). La profundidad por defecto es 1 (`session/subagent-depth.ts`). Trae los agentes `general` y `explore`; este último solo puede leer y buscar (`core/src/plugin/agent.ts`).

**Codex.** `spawn_agent`, `send_message`, `wait_agent`, `list_agents` y otras (`codex-rs/core/src/tools/handlers/multi_agents_v2/`). Hay roles (`default`, `explorer`, `worker`) que pueden ajustar al hijo pero «nunca sustituir la autoridad de la sesión padre» (`core/src/agent/role.rs`). El resultado vuelve como `<subagent_notification>` (`core/src/context/subagent_notification.rs`).

**Claude Code.** Ficheros Markdown en `.claude/agents/` con `tools`, `model`, `permissionMode` y otros campos. El hijo empieza con su propio prompt y el `CLAUDE.md`, sin el historial del padre, y devuelve solo su resultado final. Hasta 20 a la vez (https://code.claude.com/docs/en/sub-agents).

**ai-harness hoy.** No hay.

**Qué nos falta o qué elegimos distinto.** Es el hueco 4. La idea del dueño, una pestaña de Edge por subagente y por lo tanto otra conversación de Copilot, encaja bien con el modelo de los tres: contexto limpio y solo el resultado de vuelta.

### 2.10 MCP

**Qué es.** Un protocolo estándar para conectar herramientas externas. Un servidor MCP ofrece herramientas y el harness se las pasa al modelo.

**OpenCode.** `mcp.servers.<nombre>`, local (una orden) o remoto (una URL con OAuth) (`packages/schema/src/mcp.ts`, `core/src/mcp/oauth.ts`). Las herramientas se llaman `<servidor>_<herramienta>` (`core/src/tool/mcp.ts`) y por defecto van **dentro de code mode**: el modelo las llama desde un programa, no como herramientas sueltas (sección 2.11). Bajo el permiso por defecto, se permiten sin preguntar.

**Codex.** `[mcp_servers.<nombre>]` en `config.toml`, por stdio o HTTP, con herramientas permitidas o quitadas y un modo de aprobación por herramienta (`codex-rs/config/src/mcp_types.rs`). Los nombres son `mcp__<servidor>__<herramienta>` (`codex-mcp/src/tools.rs`). Las anotaciones del servidor (`read_only_hint`, `destructive_hint`) entran en la decisión (`core/src/mcp_tool_call.rs`). Se instalan con `codex mcp add` (`cli/src/mcp_cmd.rs`).

**Claude Code.** Tres ámbitos (local, proyecto en `.mcp.json` y usuario) y nombres `mcp__servidor__herramienta`. Pregunta antes de usar los servidores de un `.mcp.json` del proyecto. Las definiciones se cargan bajo demanda con *tool search*, y un resultado de más de 25 000 tokens va a un fichero (https://code.claude.com/docs/en/mcp).

**ai-harness hoy.**

- **La lista.** Un JSON `ai-harness/mcp/1` que escribe la persona fuera del repositorio. Solo stdio, con la orden como lista y sin shell (README, «La lista local»; `harness/mcp/config.py`).
- **La pasarela.** Cada llamada corre en un proceso hijo que el harness mata a su plazo (`harness/mcp/worker.py`, `harness/mcp/client.py`), con los mensajes acotados antes de leerlos (`harness/mcp/transport.py`).
- **Lo que dice el servidor.** Solo puede restringir, nunca ampliar: una herramienta declarada `read` que el servidor anota como destructiva se rechaza (`harness/mcp/policy.py`, `annotation_conflict`).
- **Solo lecturas.** La escritura se deniega en la pasarela.

**Qué nos falta o qué elegimos distinto.** Elegido: una lista blanca por argumento, más estricta que los tres. Falta: instalar un servidor sin escribir el JSON a mano (`mcp-install`, en diseño) y escrituras MCP con caja. Es el hueco 5.

### 2.11 Code mode

**Qué es.** En lugar de una llamada por vuelta, el modelo escribe un pequeño programa que llama a varias herramientas. Este repositorio tiene su [estudio de code mode](2026-11-27-code-mode.md); aquí va solo la comparación.

**OpenCode.** Una herramienta llamada `execute` recibe código en un lenguaje parecido a JavaScript, interpretado sin ficheros, red ni temporizadores. Llama a las herramientas como `tools.<ns>.<tool>(...)`, con límites de tiempo, de llamadas y de salida (`packages/codemode/README.md`, `core/src/codemode/tool.ts`). Las herramientas de MCP van ahí dentro por defecto; las del núcleo siguen siendo nativas (`core/src/tool.ts`).

**Codex.** Una herramienta `exec` que evalúa JavaScript en un aislado de V8 nuevo, con las herramientas en un objeto global `tools` (`codex-rs/code-mode-protocol/src/description.rs`, `code-mode-runtime`). Está marcada «en desarrollo» (`features/src/lib.rs`).

**Claude Code.** La documentación lista una herramienta `REPL` (https://code.claude.com/docs/en/tools-reference). No se estudió más.

**ai-harness hoy.** El plan JSON es code mode **sin código**: una lista literal de hasta 10 pasos, sin variables, referencias entre pasos ni bucles (`harness/mcp/plan.py`, D2). Lo que se aprueba es exactamente lo que corre, y eso con un programa no se puede garantizar.

**Qué nos falta o qué elegimos distinto.** Elegido: sin código, para que la caja muestre lo que va a pasar. Falta: referencias entre pasos (una versión 2 del plan, V2 del plan por hitos), lo mínimo de un programa que da casi todo su ahorro.

### 2.12 Modo plan y modo build

**Qué es.** Un modo en el que el agente solo investiga y propone, y otro en el que hace cambios.

**OpenCode.** El agente `plan` es un conjunto de permisos: deniega `edit` salvo en su carpeta de planes, y añade un texto «estás en modo plan» (`packages/core/src/plugin/plan.ts`). La shell no queda restringida más allá de ese texto.

**Codex.** `ModeKind::Plan` y `Default` (`codex-rs/protocol/src/config_types.rs`). Plan es sobre todo texto: explorar sin cambiar nada y acabar con un bloque `<proposed_plan>` (`collaboration-mode-templates/templates/plan.md`). En código solo se impide `update_plan` (`core/src/tools/handlers/plan.rs`).

**Claude Code.** El modo `plan` lee y propone pero no edita hasta que la persona aprueba el plan, y al aprobarlo cambia de modo (https://code.claude.com/docs/en/permission-modes).

**ai-harness hoy.** Hay dos órdenes que se parecen a dos modos, pero al revés de lo esperado. `/plan` hace una pregunta, un plan y una ejecución, y puede **escribir** con caja, pero el resultado no vuelve al modelo. `/agent` da vueltas, pero **solo lee**: un plan de escrituras dentro del lazo se rechaza con `writes_only_in_plan` (`harness/mcp/plan_flow.py`). Que un mensaje normal sea el agente es trabajo en curso (`agent-by-default`).

**Qué nos falta o qué elegimos distinto.** Falta un modo build real: el lazo que lee **y** edita, con una caja por fichero. Está en el plan (paso 3.5). La lección de OpenCode sirve tal cual: el modo plan es un conjunto de permisos, no un texto.

### 2.13 Hooks

**Qué es.** Programas que la persona engancha a momentos del bucle (antes de una herramienta, al acabar) para observar o bloquear. Este repositorio tiene su [estudio de hooks](2026-11-27-hooks.md).

**OpenCode.** Plugins con ganchos de transformación y de ejecución, como `execute.before`, `execute.after`, `permission.evaluate` o `compaction` (`packages/core/src/plugin.ts`, `plugin/hooks.ts`).

**Codex.** 14 eventos, entre ellos `PreToolUse`, `PostToolUse`, `PreCompact`, `Stop` y `PreModelRequest` (`codex-rs/protocol/src/protocol.rs`, `HookEventName`), definidos en `hooks.json` (`hooks/src/declarations.rs`).

**Claude Code.** Más de 30 eventos. La salida 2 bloquea, y `PreToolUse` puede decir `allow`, `deny`, `ask` o `defer` (https://code.claude.com/docs/en/hooks).

**ai-harness hoy.** No hay. Están en el paso 3.2 del plan, como programas externos.

**Qué nos falta o qué elegimos distinto.** Lo pendiente está en su estudio. Una idea de aquí: un hook nunca debería poder aprobar una escritura, solo bloquearla, por la misma regla de que un texto ajeno no aprueba nada.

### 2.14 Memoria

**Qué es.** Lo que el agente recuerda de una sesión a otra, aparte de los ficheros de instrucciones.

**OpenCode.** Poca cosa. Una «memoria de casa» detrás de una bandera, solo para sesiones abiertas en la carpeta personal (`packages/core/src/plugin/home-memory.ts`), y búsqueda de texto en sesiones pasadas (`session/search*.ts`).

**Codex.** Una tubería en segundo plano. Primero, un modelo resume cada sesión reciente y quita los secretos. Después, un subagente sin red consolida esos resúmenes en `~/.codex/memories/MEMORY.md` y `memory_summary.md`. Al empezar una sesión entra un resumen de hasta 2500 tokens (`codex-rs/memories/README.md`, `ext/memories/src/lib.rs`).

**Claude Code.** *Auto memory*: un índice `MEMORY.md` y ficheros por tema (usuario, feedback, proyecto, referencia). Al empezar se cargan las primeras 200 líneas o 25 KB del índice (https://code.claude.com/docs/en/memory).

**ai-harness hoy.** La segunda memoria es el vault de Markdown del dueño, con el formato de `claude-memory-system`. Las notas del proyecto entran en cada pregunta como datos marcados (`harness/memory/context.py`), y se pueden buscar (`/memory`) y ver (`/context`). El harness solo escribe en el vault la nota de decisión, después de una caja (`harness/memory/decisions.py`). `/remember` está propuesto (`openspec/changes/memory-remember/proposal.md`).

**Qué nos falta o qué elegimos distinto.** Elegido: cada nota se aprueba, porque una nota mala afecta a todas las sesiones futuras (plan por hitos, «Riesgos»). Codex hace lo contrario: consolida solo y sin aprobación. Su tubería de dos fases es el mejor modelo para la curación asistida del paso 3.4, pero con caja.

### 2.15 Órdenes con barra, órdenes propias y Skills

**Qué es.** Atajos que la persona escribe (`/compact`) y recetas reutilizables, o Skills, que el modelo o la persona invocan.

**OpenCode.** Órdenes propias en Markdown con *frontmatter* y `$ARGUMENTS` (`packages/core/src/config/plugin/command.ts`). Skills con `SKILL.md`, que el modelo ve listados en `<available_skills>` y carga con la herramienta `skill` (`core/src/skill/instructions.ts`, `tool/plugin/skill.ts`).

**Codex.** Decenas de órdenes en la terminal (`codex-rs/tui/src/slash_command.rs`). No encontré órdenes propias en `~/.codex/prompts`. Skills con `SKILL.md`, listados con un presupuesto del 2 % de la ventana (`ext/skills/src/render.rs`).

**Claude Code.** «Las órdenes propias se han fusionado con los Skills.» La descripción de cada Skill está siempre en el contexto y el cuerpo se carga solo al usarlo: es la *revelación progresiva* (https://code.claude.com/docs/en/skills).

**ai-harness hoy.** 16 órdenes en una sola tabla, de la que salen la ayuda y el autocompletado (`harness/shell/commands.py`, `TABLE`). Los Skills son **declarativos**: `SKILL.md` más `workflow.json` y plantillas, sin una línea de código (`harness/skills/definition.py`). Los lanza la persona con `/skill`; el modelo no los elige.

**Qué nos falta o qué elegimos distinto.** Elegido: un Skill no ejecuta nada (SEC-14). Falta: que el modelo pueda **proponer** un Skill, igual que propone un plan, y que la persona lo apruebe.

### 2.16 Sin pantalla (headless)

**Qué es.** Usar el agente desde un script o un CI, sin conversación.

**OpenCode.** `opencode run` con `--format json`. Con `--auto` aprueba una vez todo lo que no esté denegado; sin él, rechaza y se lo dice al modelo (`packages/cli/src/run/noninteractive.ts`). También `opencode serve` y un SDK.

**Codex.** `codex exec` con `--json` y `--output-schema` (`codex-rs/exec/src/cli.rs`), un *app-server* y SDK en TypeScript y Python (`sdk/`).

**Claude Code.** `claude -p` con `--output-format json|stream-json`, y el Agent SDK, que «ejecuta el binario de Claude Code» (https://code.claude.com/docs/en/headless, https://code.claude.com/docs/en/agent-sdk/overview).

**ai-harness hoy.** Hay órdenes sueltas: `main.py ask`, `mcp call`, `workspace read|list|write|edit`, `skill run` (`harness/cli.py`). Una aprobación exige una terminal interactiva; sin ella queda `undecided` y no se hace nada (`harness/mcp/loop_flow.py`, `_consent`).

**Qué nos falta o qué elegimos distinto.** Elegido: sin persona no hay escritura, y eso no cambia. Un modo sin pantalla de solo lectura sería fácil, pero no está pedido.

### 2.17 El proveedor: la abstracción del modelo

**Qué es.** La capa que permite cambiar de modelo sin tocar el resto.

**OpenCode.** Una biblioteca propia con un adaptador por protocolo (`packages/ai/src/protocols/`), el catálogo de models.dev (`core/src/models-dev.ts`) y proveedores del AI SDK como complemento (`core/src/aisdk.ts`).

**Codex.** Solo la Responses API: `wire_api = "chat"` se rechaza como eliminado (`codex-rs/model-provider-info/src/lib.rs`). Trae `openai`, Bedrock, GCP, `ollama` y `lmstudio`.

**Claude Code.** Alias de modelo y Bedrock, Vertex, Foundry o una pasarela propia (https://code.claude.com/docs/en/model-config).

**ai-harness hoy.** Un protocolo de pocas líneas, `ask(request, on_sent) -> str`, con `on_sent` justo antes de pulsar enviar y un aviso de si el contenido es sintético (`harness/providers/base.py`). Proveedores por nombre (`harness/providers/registry.py`): el Mock y Copilot Web.

**Qué nos falta o qué elegimos distinto.** `on_sent` es nuestra pieza más original. Separa «no salió» de «pudo salir», y es lo que permite no reenviar nunca. Un segundo proveedor con API para las vueltas mecánicas (V4) cabe en esta interfaz, pero es decisión del dueño.

---

## 3. Lo que cambia cuando el modelo es una página web

### Lo que la API les da hecho

Con una API, el modelo recibe la lista de herramientas como datos aparte del texto, con su esquema. Cuando quiere usar una, no escribe prosa: devuelve un objeto estructurado (nombre, argumentos en JSON, un identificador de llamada) por un canal distinto de la respuesta.

Eso les regala cinco cosas:

- El harness sabe sin adivinar si el modelo pidió una herramienta o terminó.
- Los argumentos ya vienen como JSON.
- Cada resultado se devuelve ligado al identificador de su llamada.
- El proveedor dice cuántos tokens lleva la conversación, y con eso se dispara la compactación.
- La respuesta llega en un *stream*, trozo a trozo, con una señal de fin explícita.

Copilot Web no da ninguna de las cinco. Es una caja de texto en una página. El harness teclea, espera y lee lo que la página pinta.

### Las respuestas de ai-harness

**Un plan en JSON, con nonce.** En lugar de llamadas nativas, el modelo escribe en su respuesta un único bloque `json` con el formato `ai-harness/plan/1`: un nonce y una lista de pasos `{id, server, tool, args}` (`harness/mcp/plan.py`). El nonce son 16 cifras hexadecimales al azar, nuevas en cada pregunta (`harness/memory/context.py`, `new_nonce`). Un plan sin el nonce de esta pregunta no es de esta pregunta: puede ser uno viejo o uno que un fichero leído intenta colar.

**La validación hace de esquema.** Lo que la API comprueba sola, aquí lo comprueba el lector, en un orden fijo:

1. el tamaño;
2. que haya un solo bloque;
3. JSON estricto, sin claves repetidas;
4. el texto, sin caracteres invisibles;
5. el nonce;
6. el esquema cerrado;
7. la política de cada paso.

El primer fallo gana, y el rechazo lo nombra con un motivo de una lista cerrada (`harness/mcp/plan.py`, docstring).

**Code mode: varios pasos por vuelta.** Con una API, un turno con tres llamadas cuesta poco. Aquí cada vuelta cuesta segundos, así que conviene pedir de una vez todo lo que se sabe que hará falta. Un plan lleva hasta 10 pasos.

**Leer la respuesta del DOM.** No hay texto estructurado. El proveedor reconstruye la respuesta como Markdown recorriendo la página (encabezados, listas, tablas, bloques de código), porque `innerText` pierde justo lo que el lector necesita, como la marca del bloque `json` (`harness/providers/copilot_web.py`, `REPLY_TEXT_JS`). Las posiciones de los controles no están en el repo: las mide una sonda en la página real y quedan en `ui.json`, fuera del repo (`harness/providers/copilot_ui.py`, `scripts/copilot_probe.py`).

**Saber cuándo ha terminado.** Sin señal de fin del *stream*, el harness espera dos cosas: una señal medida de la página (desaparece el botón de parar, `aria-busy` deja de estar ocupado…) **y** que el texto no cambie durante una ventana de estabilidad de 4 s (`copilot_web.py`, `await_reply` y `signal_met`). Se probó una salida rápida por señal y, medida en la página real el 2026-11-28, ninguna regla valió (`openspec/changes/copilot-turn-speed/design.md`, «Medido»).

**Nunca reenviar.** Si algo falla después de pulsar enviar, la pregunta queda `uncertain` y no se repite sola (`harness/core/service.py`; README, «Estados de una solicitud»). Una API puede reintentar con seguridad porque cada petición es independiente. Aquí un reenvío deja dos turnos en la conversación de Copilot.

**El coste por vuelta.** Medido en la página real, en dos fechas:

- 2026-11-26: unos 11 s por pregunta corta en una conversación abierta, 14,2 s la primera (`docs/plan/2026-11-27-plan-por-hitos.md`, «El problema de la velocidad»).
- 2026-11-28: 6,9 s de media reutilizando la pestaña sin recargar, frente a 12,1 s recargando (`copilot-turn-speed`, design).

La mayor parte de ese tiempo es espera del propio harness, no de Copilot. Un agente con API hace una vuelta mecánica en uno o dos segundos.

**Economía del prompt.** Como cada vuelta cuesta tanto, cada carácter enviado cuenta.

- Hecho: el catálogo sale solo de la lista local, con descripciones cortas y un tope de 8000 caracteres (`harness/mcp/plan_prompt.py`). Los resultados van acotados: 4 KiB por paso, 12 KiB por vuelta y 28 000 caracteres por envío (`harness/mcp/loop.py`). El aviso de respuestas cortas es opcional (`harness/core/answer_style.py`).
- Diseñado y sin implementar: enviar la memoria entera una vez y después solo lo nuevo (`openspec/changes/prompt-economy`, tareas 5.x).
- En curso, sin rama remota el 2026-11-29: los deltas en el lazo y `/output concise|normal|explain`.

### Los límites honestos

- **Velocidad.** Nunca será tan rápido como un agente con API. Aun quitando la espera propia, cada vuelta cuesta varios segundos, y una tarea de tres vueltas pasa del medio minuto.
- **Fiabilidad del formato.** Falta medir si Copilot real escribe planes válidos con regularidad (paso 1.5 del plan por hitos). Un modelo con llamadas nativas está entrenado para ello; Copilot solo tiene nuestras instrucciones.
- **Sin contador de tokens.** El harness no sabe cuánto ocupa la conversación en el lado de Copilot ni cuándo empieza a olvidar. No puede compactar por umbral como los otros tres.
- **La página cambia.** Un cambio de la interfaz de Copilot rompe la medida, y hay que volver a pasar la sonda.
- **Sin aislamiento.** Lo aprobado corre con la cuenta de la persona, sin sandbox del sistema.
- **Una conversación a la vez por sesión.** Varias pestañas en paralelo arriesgan el bloqueo de la cuenta (plan por hitos, «Lo que no se hará»).

---

## 4. Resumen y huecos

### La tabla

| Pieza | OpenCode | Codex | Claude Code | ai-harness hoy |
|---|---|---|---|---|
| Bucle | `runner/llm.ts`; nativo; paralelo durante el stream | `session/turn.rs`; Responses API; paralelo con candado | Reunir, actuar, verificar; paralelo en lecturas (SDK) | `loop_flow.py`; plan JSON; pasos en serie; 5 vueltas y cierre |
| Prompt y herramientas | Base + por modelo; cambios como mensajes | Estado del mundo con diferencias | Sustituible o ampliable; MCP diferido | Bloque del harness por pregunta; catálogo de la lista local |
| Edición | `edit` o `patch` según el modelo; coincidencia aproximada | `apply_patch` con gramática | `Edit` exacto, una vez | `edit` exacto por líneas, una vez; leer antes |
| Shell | `shell` con PTY | `exec_command` | Bash | No (`code-run`, en curso) |
| Permisos | Reglas, todo permitido por defecto; «siempre» por patrón | Políticas + reglas Starlark de prefijo | Modos + reglas; «no volver a preguntar» | Deny by default; `auto_read`; caja por hash; **sin «siempre»** |
| Sandbox | No | Sí, por SO | Opcional, para Bash | No, y lo dice |
| AGENTS.md | Sube por carpetas; sistema | Raíz a carpeta; 32 KiB; usuario | CLAUDE.md; AGENTS.md si no hay | **No**; plan: como dato |
| Recorte de salida | 2000 líneas / 50 KiB, el resto a fichero | 10 000 tokens, cabeza y cola | ~30 000 caracteres en Bash | 4 KiB por paso, 12 KiB por vuelta |
| Compactación | Reserva del 15 %; plantilla de 7 apartados | 90 % de la ventana; resumen de traspaso | Automática + `/compact` | **No** |
| Sesiones | SQLite con eventos; fork | JSONL + SQLite; resume y fork | JSONL; resume y fork | SQLite; `/resume`; lazo no reanudable |
| Deshacer | Repo git en la sombra por paso | Retirado | Checkpoint por mensaje; `/rewind` | `/undo` de un nivel con caja |
| Subagentes | `subagent` en segundo plano | `spawn_agent` y roles | `.claude/agents/`; hasta 20 | **No** |
| MCP | Local y remoto; dentro de code mode | stdio y HTTP; aprobación por herramienta | 3 ámbitos; diferido | stdio; lista blanca por argumento; solo lectura |
| Code mode | `execute`, lenguaje propio | `exec` en V8 (en desarrollo) | `REPL` (no estudiado) | Plan literal, sin código |
| Plan / build | Permisos | Texto, casi todo | Modo con aprobación del plan | `/plan` escribe, `/agent` lee |
| Hooks | Plugins | 14 eventos | Más de 30 eventos | **No** (paso 3.2) |
| Memoria | Casi nada | Tubería de dos fases, sin aprobación | Auto memory | Vault como datos; cada nota aprobada |
| Skills y órdenes | Markdown; `SKILL.md` | `SKILL.md`; decenas de órdenes | Skills con revelación progresiva | Skills declarativos que lanza la persona |
| Sin pantalla | `run`, `serve`, SDK | `exec`, app-server, SDK | `-p`, Agent SDK | Órdenes sueltas; sin persona no hay escritura |
| Proveedor | Biblioteca propia + models.dev | Solo Responses | Alias, Bedrock, Vertex | `ask(request, on_sent)`; Mock y Copilot Web |

### Los huecos, por prioridad

El dueño ya sabe que existen. Aquí va qué daría cada uno, cuánto cuesta, de qué depende y de quién conviene aprender. El tamaño es aproximado: S son días, M una o dos semanas, L más.

**1. Resumir el contexto.**

- **Qué daría.** Tareas largas sin que Copilot olvide el principio, y un `/new` que no pierde el hilo.
- **Cómo, sin contador de tokens.** Contar lo que el harness ya sabe: los caracteres enviados y recibidos en la conversación (ya están en `loop_turns.sent_bytes`) y el número de vueltas. Pasado un umbral, pedir a Copilot un resumen con una plantilla fija, abrir una conversación nueva y enviarle el resumen como datos marcados. La persona ve el resumen antes de que salga.
- **Tamaño.** M.
- **Depende de.** Que el lazo funcione con Copilot real (paso 1.5) y del aviso de lo que la conversación ya tiene (A3-13).
- **De quién aprender.** De OpenCode, la plantilla (`packages/core/src/session/compaction.ts`, `SUMMARY_TEMPLATE`: objetivo, decisiones, estado, siguiente paso, ficheros). De Codex, qué se conserva literal además del resumen: los últimos mensajes de la persona (`codex-rs/core/src/compact.rs`).

**2. `AGENTS.md` como datos.**

- **Qué daría.** Que el agente sepa cómo se trabaja en esa carpeta (cómo se prueba, qué no se toca) sin que la persona lo repita.
- **Cómo.** Leerlo con el mismo `read` de la carpeta (confinado, redactado, acotado) y enviarlo entre marcas como la memoria, nunca como instrucción. `/context` lo enseña.
- **Tamaño.** S.
- **Depende de.** Nada. Es el paso 3.5.
- **De quién aprender.** De Codex, el recorrido de la raíz a la carpeta con un tope de bytes y nada en proyectos no confiables (`codex-rs/core/src/agents_md.rs`). De OpenCode, cargar el `AGENTS.md` de una subcarpeta al leer un fichero de ella (`packages/core/src/tool/plugin/read.ts`).

**3. «Permitir siempre».**

- **Qué daría.** Menos cajas en tareas largas.
- **Cómo.** Reglas que nacen de una aprobación de la persona, nunca de un texto del modelo, y siempre estrechas: por herramienta y por patrón de ruta dentro de la carpeta, solo para la sesión. Para las órdenes (`code-run`), por prefijo exacto. Cada regla, visible en `/status` y revocable.
- **Tamaño.** M.
- **Depende de.** `code-run`, para las órdenes, y la decisión del dueño sobre qué no se relaja nunca: «escribir, nunca sin la aprobación del contenido exacto» (plan por hitos, «Reglas que valen para todo»). Ese punto se tiene que revisar antes.
- **De quién aprender.** De Codex, «aprobar para la sesión» frente a «guardar regla de prefijo» y las reglas en ficheros que la persona puede leer (`codex-rs/execpolicy/README.md`). De OpenCode, el prefijo por aridad de la orden (`git status *`, `packages/core/src/shell/permissions.ts`).

**4. Subagentes como pestañas.**

- **Qué daría.** Explorar o investigar sin llenar la conversación principal; solo vuelve el resumen.
- **Cómo.** Cada subagente es otra sesión con su propia conversación de Copilot en otra pestaña, con contexto limpio: la tarea y, si acaso, `AGENTS.md`. Su catálogo es solo de lectura y su resultado vuelve al padre como datos marcados. **Primero, en serie**: una pestaña trabaja mientras la otra espera. El paralelo arriesga el límite de la cuenta y la mezcla de conversaciones, que es justo lo que el plan descarta («Lo que no se hará»), y además dobla los envíos del presupuesto.
- **Tamaño.** L.
- **Depende de.** El lazo con Copilot real, un proveedor que sostenga dos conversaciones abiertas (hoy retiene el navegador de una conversación mientras dura, `copilot-turn-speed`) y el hueco 1, porque el resultado del hijo es un resumen.
- **De quién aprender.** De OpenCode, la sesión hija con contexto limpio y el resultado que vuelve como `<background-result>` (`packages/core/src/tool/plugin/subagent.ts`, `session/execution/subagent-report.ts`). De Codex, la regla de que un rol puede estrechar al hijo pero nunca darle más autoridad que al padre (`codex-rs/core/src/agent/role.rs`).

**5. Instalar MCP con code mode.**

- **Qué daría.** Añadir un servidor sin escribir el JSON a mano, y que sus herramientas entren en el plan.
- **Cómo.** Una orden que arranca el servidor, lista sus herramientas y **propone** las entradas de la lista local (operación, argumentos con límites, `auto_read` apagado). La persona las aprueba con su diff, como un fichero. Lo que el servidor dice solo rellena la propuesta; nunca la aprueba.
- **Tamaño.** M.
- **Depende de.** El diseño en curso (`mcp-install`).
- **De quién aprender.** De Codex, `codex mcp add` y el modo de aprobación por herramienta (`codex-rs/cli/src/mcp_cmd.rs`, `config/src/mcp_types.rs`). De OpenCode, poner las herramientas MCP detrás de code mode para no inflar el catálogo (`packages/core/src/tool/mcp.ts`), que aquí sería el plan.

Otros huecos menores, sin orden: varios niveles de `/undo` (S; modelo: `packages/core/src/session/revert.ts`), ver la respuesta mientras llega (M; V3), referencias entre pasos del plan (M; V2) y hooks (M; paso 3.2).

---

## 5. Para aprender más

Un camino de lectura de unas horas. Primero el bucle, después las piezas.

**OpenCode** (`anomalyco/opencode`, commit `1564bd5`):

1. `packages/core/src/session/runner/llm.ts`: el bucle entero, el tope de pasos y cuándo compacta.
2. `packages/core/src/session/runner/step.ts`: una llamada al modelo, las herramientas en paralelo mientras llega y las fotos para deshacer.
3. `packages/core/src/tool/plugin/edit.ts`: buscar y reemplazar con coincidencia escalonada; compáralo con el `edit` de `ai-harness`, que no la tiene.
4. `packages/core/src/permission.ts` y `packages/core/src/shell/permissions.ts`: capas de reglas, «siempre» y patrones de órdenes.
5. `packages/core/src/session/compaction.ts`: umbrales y la plantilla del resumen.
6. `packages/core/src/tool/plugin/subagent.ts`: un subagente en segundo plano en un solo fichero.

**Codex** (`openai/codex`, commit `8b2a4a4`):

7. `codex-rs/core/src/session/turn.rs` (`run_turn`): el bucle, el *stream* y el final de la vuelta.
8. `codex-rs/core/src/tools/orchestrator.rs`: aprobar, elegir sandbox, ejecutar y escalar, en un solo flujo.
9. `codex-rs/core/assets/tools/apply_patch.lark` y `codex-rs/apply-patch/src/seek_sequence.rs`: un formato de parche con gramática y cómo se aplica.
10. `codex-rs/execpolicy/README.md` y `codex-rs/prompts/templates/compact/prompt.md`: reglas legibles por una persona y un resumen de traspaso.

**Claude Code** (documentación): https://code.claude.com/docs/en/how-claude-code-works para el bucle, y https://code.claude.com/docs/en/permissions para las reglas.

Y en este repositorio, para ver lo mismo hecho sin API: `harness/mcp/loop_flow.py` (el bucle), `harness/mcp/plan.py` (la validación que hace de esquema) y `harness/providers/copilot_web.py` (`await_reply`, saber cuándo ha terminado una página).

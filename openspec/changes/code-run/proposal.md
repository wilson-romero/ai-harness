# Proposal

## Why

El MVP ya lee (`workspace-tools`), escribe y edita tras una caja con el diff exacto (`workspace-write`) y deshace la última escritura (`workspace-undo`), pero no puede **correr las pruebas** después de editar. Comprobado el 2026-11-29 sobre `develop` + `feature/code-run` antes de este cambio: `grep -rn "create_subprocess\|Popen\|_create_platform_compatible_process" harness/` da **1** sitio, el supervisor MCP (`harness/mcp/client.py`), y **0** caminos desde la conversación hasta un proceso. En una sesión real el ciclo «edita, corre `pytest`, lee el fallo, corrige» exige hoy salir del harness, correr la orden a mano y pegar la salida: 3 cambios de ventana por vuelta.

Copilot Web no ejecuta nada: es una página de chat. Cuando se le pide «córrelo» puede **afirmar** que lo hizo. La única forma de que algo corra es que lo ejecute el harness, y la única puerta fuerte es la persona.

Es la capacidad de más riesgo del proyecto: una orden aprobada corre con la cuenta de la persona, **sin sandbox**, y `pytest`, `npm test` o `make` ejecutan el código de la carpeta, que el modelo puede haber escrito en esta misma sesión. Este change dice qué limita el daño además de esa puerta y qué no limita nada.

Medido en macOS arm64 el 2026-11-29 con `scratchpad/measure/m.py` (fuera del repo; reproducible con los tests citados en el design, D7):

- un árbol que obedece SIGTERM termina **0,03–0,05 s** después del plazo;
- un árbol que ignora SIGTERM termina **2,03 s** después (los 2 s de gracia de `_end_tree` y luego SIGKILL);
- `python -c pass` tarda **0,02 s** de reloj desde la aprobación hasta el código de salida.

## What Changes

**Este change reemplaza la propuesta anterior** («`/run [n]` ejecuta un bloque de código de la última respuesta», 2026-11-27): con la carpeta de trabajo ya en `develop`, lo que hace falta es correr **una orden** en esa carpeta, no guardar un bloque en otra.

- **Nueva orden de conversación `/run [--cwd DIR] [--timeout S] PROGRAMA [ARG ...]`** (pantalla completa y modo plano). Solo se acepta escrita entera: `/ru` y `/r` no la ejecutan. La escribe solo la persona; ningún texto del modelo ni de una salida la dispara.
- **Sin shell.** Es una lista de palabras (argv), que se pasan tal cual: sin tuberías, redirecciones, globbing, variables ni `;`. Una palabra que es un operador de shell (`|`, `&&`, `>`, `;`…) se rechaza con `shell_syntax`. Los shells, la elevación (`sudo`…) y los que escapan del grupo (`env`, `setsid`, `nohup`…) se rechazan por nombre (`program_refused`), y también los `.bat`/`.cmd`.
- **El programa se busca en el PATH de la conversación al empezar**, solo en sus entradas absolutas, y la caja muestra la ruta absoluta encontrada y el fichero real si es un enlace. Antes de arrancar se comprueba que sigue siendo el mismo fichero (`executable_changed`).
- **Carpeta de trabajo confinada:** la raíz de `/workspace` o una subcarpeta suya, con las mismas reglas que las lecturas (sin enlaces, sin componentes prohibidos).
- **Entorno por lista blanca:** las variables básicas de la lista MCP más el locale, y `TERM=dumb`, `NO_COLOR=1`, `GIT_TERMINAL_PROMPT=0` y `PYTHONDONTWRITEBYTECODE=1` fijados por el harness. Nada más: ni tokens, ni proxies, ni `HARNESS_*`, ni `VIRTUAL_ENV`, ni `PYTHONPATH`.
- **Una caja por ejecución** con la orden exacta (una fila por palabra, invisibles visibles), el programa, la carpeta, los nombres del entorno, los límites, quién la propone, adónde va la salida, el aviso «tu cuenta, SIN sandbox… aprobar la orden aprueba ese código también», un hash propio (`ai-harness/workspace-run/v1`) y la caducidad. Sin «permitir siempre» en este corte.
- **Límites:** plazo por defecto de 120 s (máximo 600 s); al vencer, con Ctrl+C y también tras una salida limpia se termina **todo el árbol de procesos** (grupo en POSIX, Job Object en Windows, con las utilidades del SDK de MCP que ya usa el supervisor). stdin cerrado. Una orden a la vez en todo el proceso. Salida acotada por flujo (2 KiB de cabeza + 6 KiB de cola, 120 líneas, 400 caracteres por línea) con una marca de lo que no se muestra.
- **Salida como texto ajeno:** se redacta (también una clave privada partida en varias líneas), los invisibles y bidi se muestran como `<U+XXXX>`, y nunca se interpreta. Con `/run` se muestra y **no se envía a nadie**. Se informan el código de salida y la duración.
- **Auditoría** en una migración nueva, `018_workspace_runs.sql` (`develop` llega a 016 y PR #62 toma 017): el nombre del programa en claro, argv y carpeta como HMAC con clave local, tamaños, código de salida, duración, motivo de la parada. La salida nunca se guarda. Una ejecución que deja `running` un proceso muerto pasa a `uncertain` y no se repite.
- **Costura para el bucle del agente** (`harness/workspace/run_step.py`): el tercer tipo de paso (lectura / escritura / **ejecución**) con su `ToolEntry`, el mismo `run_flow`, el modo plan que no ejecuta, un máximo de 5 ejecuciones por bucle y la salida devuelta al proveedor solo con `/workspace send on`. **No se conecta a `loop_flow` en este corte** (D11).
- **Fila nueva de la matriz: SEC-17, «Ejecución de órdenes en la carpeta de trabajo»**, con `scripts/check_sec_matrix.py` y `docs/security/sec-states.json`.

## Qué NO entra en el alcance

- **No hay sandbox.** La orden aprobada puede leer, cambiar y borrar ficheros de la persona, usar la red y lanzar procesos. Un proceso que se sale de su grupo (`setsid` dentro de un script, un demonio) sobrevive al fin del árbol. La red **no** se bloquea. No se limita memoria ni CPU. La caja lo dice.
- **No hay «permitir siempre»** ni reglas guardadas; el diseño seguro queda escrito para el corte siguiente (D10).
- **No se conecta al bucle del agente** en este corte: `agent-by-default` está cambiando `loop_flow`, el catálogo y la caja. Queda la costura con sus tests (D11).
- No hay órdenes interactivas, entrada por stdin, terminal (pty), ventanas ni servidores de larga vida que se quieran dejar corriendo: el árbol se termina siempre.
- No hay ejecución desde la CLI (`main.py`), un Skill, `/plan` ni `ask`.
- No se prueba con la página real de Copilot ni con Edge.

## Corte, riesgo, SEC y plataformas

- **Corte:** **13 · Ejecución de código aprobada** de `docs/plan/2026-11-24-ai-harness-cortes.md` (paso 2.4 del plan por hitos). Su contenido cambia: una orden en la carpeta de trabajo en lugar de un bloque de la respuesta. La tabla de cortes se actualiza con la aprobación de Wilson (tarea 1.3).
- **Riesgo: N2.** Ejecuta código con la cuenta de la persona.
- **SEC que cubre:** 01 (credenciales en la salida y en la auditoría), 03 (el texto del modelo o de una salida no ejecuta ni aprueba), 04 (carpeta confinada, sin enlaces), 07 (ejecución interrumpida → `uncertain`), 12 (aprobación ligada al hash exacto, con caducidad), 15 (plazo, tope de salida, una a la vez, máximo por bucle) y la nueva **17**.
- **Plataformas:** la puerta es macOS. Windows queda **NOT RUN** (el mismo código, sin ramas por plataforma); lo que no está comprobado allí se nombra en el design (Windows) y en la deuda conocida 20.

## Capabilities

### New Capabilities
- `code-execution`: qué orden se puede pedir, cómo se resuelve el programa, la carpeta y el entorno, qué muestra y liga la caja, cómo se ejecuta con límites, cómo se muestra la salida, qué se registra y cómo la usará el bucle.

### Modified Capabilities
Ninguna. Grep del 2026-11-29 sobre `openspec/specs/` (`grep -rln -i "ejecut\|subproceso\|/run\b"`): los aciertos son «el usuario ejecuta `<comando>`» en escenarios de `memory-*` y `llm-provider`, y el arranque de servidores MCP del supervisor. Ningún requisito vigente trata de ejecutar una orden de la persona. `workspace-tools`, `workspace-write` y `workspace-undo` viven en changes sin archivar; este change **reutiliza** su confinamiento, su caja y su recuperación sin cambiar sus requisitos.

## Impact

- **Código nuevo:** `harness/workspace/run.py` (modelo de la orden y ejecutor acotado), `harness/workspace/run_flow.py` (caja, aprobación, filas, recuperación), `harness/workspace/run_step.py` (costura del bucle), `/run` en `harness/shell/commands.py` y `conversation.py`, `harness/storage/migrations/018_workspace_runs.sql`.
- **Tests nuevos:** `tests/unit/test_workspace_run*.py` y `tests/security/test_workspace_run_structure.py` (un único sitio que arranca un proceso desde la carpeta de trabajo, siempre con una lista).
- **Dependencias:** ninguna nueva. Usa funciones privadas del SDK `mcp` fijado (deuda conocida 5).
- **Documentación:** `SECURITY.md` («Ejecutar órdenes en la carpeta de trabajo»), `docs/security/sec-matrix.md` (SEC-17), `docs/security/known-debt.md` (20), `docs/runbook/workspace-tools.md` («Ejecutar una orden (code-run)»).
- **Demo:** `scripts/demo_code_run.py`.

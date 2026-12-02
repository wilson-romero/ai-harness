# Proposal

## Why

La segunda memoria del dueño aprende porque su sistema (`claude-memory-system`, `92b19ea`) **captura cada turno sin preguntar**: el hook `Stop` de Claude Code corre `scripts/memoria-capture.sh` al acabar cada turno y escribe una nota de sesión nueva `projects/<slug>/sessions/AAAA-MM-DD-HHMMSS.md` (medido el 2026-12-01 leyendo el script, 475 líneas: líneas 59–64 los nombres, 221–273 la nota). Con el harness no queda nada: tras una semana de uso, lo que se habló con Copilot no está en el vault y `memory.search` (corte B) no lo encuentra. Medido el 2026-12-01 en `origin/develop` = `ad4d3c7`: seis tests de la conversación con el Mock y una copia del vault sintético comprueban que, tras una pregunta, la huella del vault es **idéntica** (cinco de `test_memory_remember_shell.py` y uno de `test_memory_recall_shell.py`) y pasan ahí; con la captura dejan de pasar (y un séptimo, que compara el bloque del proyecto de dos conversaciones seguidas, ve la captura de la primera), y se estrecharon a mano (ver tasks 4.2). `git grep -n -i capture ad4d3c7 -- harness/` da 25 líneas: lecturas que saben que el `Stop` del dueño reescribe ciertas notas (`notes.py`, `maintenance.py`) y la salida de `/run` (`workspace/run.py`); ningún escritor de turnos.

Es el corte C de la hoja de ruta de `memory-recall` («Hoja de ruta: captura automática»), con la decisión 3 del dueño del 2026-11-29: **«Automático como el mío»**, sin caja, como excepción explícita y solo para notas de memoria, con el riesgo de envenenamiento explicado. Los cortes D (curador) y E (Sueño) necesitan esta materia prima.

## What Changes

- **Tras cada turno completado** de la conversación (un mensaje, `/agent` o `/plan` por el agente, y el chat simple), el harness escribe **sin caja** una nota nueva en el vault: `projects/<proyecto>/sessions/harness/AAAA-MM-DD-HHMMSS-harness-<id8>.md` si la sesión tiene proyecto, o `daily/harness/AAAA-MM-DD-HHMMSS-harness-<id8>.md` si no (una subcarpeta propia que los scripts del dueño no listan). Una nota por turno, como el `Stop` del dueño, con su frontmatter (`type: session`, `machine`, `session_id`, `project_slug`, `created`, `updated`, `tags`) y los campos de procedencia del harness (`source: ai-harness`, `origin: capture`, `capture_id`, `turn`).
- **Qué lleva**: el mensaje de la persona (hasta 1 200 bytes), la respuesta (hasta 2 000 bytes) y una traza corta de acciones (herramientas usadas con su número, ficheros escritos en la carpeta de trabajo, órdenes corridas con su código de salida), hasta 1 200 bytes; la nota entera, como mucho 6 KiB. Nunca resultados de herramientas, ni el contenido de un adjunto, ni lo que una lectura devolvió.
- **Qué nunca lleva**: líneas que parecen credenciales (retenidas con `harness/text/credential_lines.py`), credenciales de forma conocida (redactor), controles; todo el texto va inerte para Obsidian como el de `/remember`.
- **Topes**: 100 capturas por sesión y 200 por día en este directorio de datos.
- **Un solo camino de escritura nuevo**, nombrado y fijado por un test de estructura (como el portapapeles de `/copy`): el escritor del vault de siempre (`decisions.py`: temporal oculto exclusivo y enlace duro, nunca sustituye) gana `write_capture`, que solo escribe en esas dos carpetas, con nombres que elige el harness, sin seguir enlaces ni salir del vault.
- **Datos, nunca órdenes**: una captura nunca es preferencia (no está en `Memoria-CC/`, no tiene fila en `memory_notes`, dice `origin: capture`); `memory.search` la muestra con la capa `captura`; ninguna captura va en el bloque del proyecto, y las de la sesión en curso no vuelven en su búsqueda (eco).
- **Interruptores**: `/capture off|on` por sesión (columna de `sessions`, migración 023), `HARNESS_MEMORY_CAPTURE=off` para todo; la línea `memory:` al abrir dice que los turnos se escriben en el vault (o por qué no), y `/status`, el panel y `/context` dicen el estado.
- **Nunca rompe el turno**: un vault de solo lectura, una carpeta que es un enlace o un fallo cualquiera deja el turno como estaba y se dice **una vez** por conversación.

## Qué NO entra en el alcance

- **Resumir**: la captura no hace ninguna pregunta más al proveedor; copia hechos. El resumen y las notas destiladas son el corte D (curador).
- **El curador, la consolidación (Sueño), la revisión y el olvido** (`/forget`), los embeddings.
- **Tocar ficheros que no son del harness**: ni `_project.md`, ni `_index.md`, ni `daily/AAAA-MM-DD.md`, ni `Memoria-CC/MEMORY.md`, ni los índices de agentes, que el `memoria-capture.sh` del dueño sí regenera. La línea del índice `MEMORY.md` que la hoja de ruta ponía en el corte C se deja para cuando el harness escriba notas de `Memoria-CC/` sin caja (corte D): editar un fichero existente es otra excepción.
- **Turnos que no se completaron** (incierto, fallido, interrumpido, bucle parado): no se escriben (design D4).
- **Comandos que no son turnos**: `/remember`, `/run`, `/skill`, `/undo`, `/memory`, `/plan` sin el agente (proveedor fuera de `HARNESS_LOOP_PROVIDERS`), y la CLI (`main.py ask`).
- **Windows**: el mismo código; la ejecución en Windows queda NOT RUN.
- **Capacidades vigentes**: ninguna de `openspec/specs/` se modifica. Grep del 2026-12-01: `grep -rln -i "captur" openspec/specs/` → 0 ficheros. `memory-vault` dice que el harness lee el vault: la excepción se escribe como capacidad nueva (`memory-capture`) y los requisitos de `memory-recall`/`memory-tools` (sin archivar) ganan los suyos por delta en este change.

## Corte, riesgo, SEC y plataformas

- **Corte:** Corte 14 · Aprender en la memoria, tramo C (hoja de ruta de `memory-recall`). Hito 3, paso 3.3 del plan por hitos (`docs/plan/2026-11-27-plan-por-hitos.md`, «captura al cerrar la sesión»: aquí, al cerrar cada turno, como el `Stop` del dueño).
- **Riesgo:** **N2**. Es la primera escritura del harness sin caja en el vault, con texto real (lo que la persona tecleó y lo que respondió Copilot), decisión del dueño.
- **SEC que cubre:** 01 (credenciales retenidas antes de escribir), 03 (lo capturado es dato, nunca preferencia ni orden), 04 (confinada: sin enlaces, sin `..`, nombres del harness), 13 (la lista de primitivas de escritura de `harness/memory/` se estrecha a mano, no se borra), 15 (topes por nota, sesión y día).
- **Plataformas:** puerta en macOS con el Mock y el vault sintético. Mismo código para Windows (sin `sys.platform`, `os.name`, `fcntl` ni `msvcrt`; enlaces duros en NTFS), **NOT RUN** en Windows. Copilot real: demo del dueño (tarea 6.3).

## Capabilities

### New Capabilities

- `memory-capture`: qué escribe el harness en el vault tras cada turno sin preguntar, dónde, con qué topes, qué nunca escribe, cómo se para y qué pasa si falla.

### Modified Capabilities

Ninguna de `openspec/specs/`. Deltas sobre los changes sin archivar: `memory-recall` (una captura nunca es preferencia ni va en el bloque del proyecto) y `memory-tools` (la capa `captura`; la búsqueda deja fuera las de la sesión en curso), en `specs/memory-recall/spec.md` y `specs/memory-tools/spec.md` de este change.

## Impact

- **Código nuevo:** `harness/memory/capture.py` (puro: nombre, carpeta, render y topes), `harness/capture_flow.py` (fuera del paquete de memoria: interruptores, topes por sesión y día, fila en SQLite, nunca lanza), `write_capture` en `harness/memory/decisions.py`.
- **Código que cambia:** `harness/mcp/loop_flow.py` (el resultado del bucle lleva la respuesta y la traza de pasos), `harness/shell/conversation.py` (la captura tras el turno, `/capture`, la línea al abrir, `/status`, panel y `/context`), `harness/shell/commands.py` y `completion.py` (`/capture`), `harness/memory/context.py` y `harness/memory/tools.py` (eco y capa), `harness/memory_server.py` (la sesión al buscar), `harness/core/contracts.py` y `harness/storage/repositories.py` (la columna).
- **Migración:** `023_memory_captures.sql` (`sessions.capture`, tabla `memory_captures` sin texto).
- **Tests de seguridad:** `tests/security/test_memory_no_writes.py` se estrecha (la tabla de primitivas gana las de `write_capture`, contadas por función); `tests/security/test_memory_capture_structure.py` nuevo fija el camino único.
- **Ningún código de proveedor ni de navegador.**
- **Documentación:** `SECURITY.md` (excepción nueva), `docs/runbook/harness-funcional.md` (prueba de 5 pasos), README (memoria).

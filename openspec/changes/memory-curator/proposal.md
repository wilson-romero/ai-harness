# Proposal

## Why

La captura (corte C, `memory-capture`, en `develop` = `12ce471`) deja **una nota cruda por turno** y nada la destila: en tres pruebas cortas del dueño el 2026-12-01 quedaron **18 notas** (dato del dueño, transmitido por el coordinador el 2026-12-01; no medido aquí porque el vault real no se lee). Cada una pesa entre **664 B** («hola»/«ok») y **5 474 B** (peor caso), medido con `render_capture` el 2026-12-01 (`memory-capture`, design D5). Con el tope de 200 por día, el vault puede ganar hasta ~1 MiB de notas crudas al día y `memory.search` solo lee las **2 000** capturas más recientes (`CAPTURE_WALK_MAX`, `harness/memory/paths.py`); la tarea 7.15 de `memory-capture` (archivar o rotar) quedó abierta «para el corte D/E». Y el modelo solo mira la memoria cuando se lo piden: la línea de memoria de hoy (`MEMORY_RULE_TOOLS`, `harness/memory/recall.py`, **346 B** medidos el 2026-12-01) dice *cómo* buscar, pero ningún mecanismo le dice *que hay algo* que buscar.

El dueño lo dijo así: la segunda memoria «es la base de conocimiento, aprende día a día y mejoro porque se usa siempre primero antes de inventar». Su sistema (`claude-memory-system`, `92b19ea`) lo hace con un **curador** que, tras cada turno, destila la sesión en `Memoria/contexto-reciente.md`, `Lecciones/` y `Memoria-CC/` (`scripts/memoria-curator.sh`, `templates/curator-prompt.md.tmpl`). Es el corte D de la hoja de ruta de `memory-recall` («Hoja de ruta: captura automática»).

## What Changes

- **Un curador sin modelo, automático** (0 envíos): al abrir la conversación, al cambiar de sesión y con `/curate now`, toma las sesiones **cerradas** con capturas y, de cada una, escribe **un resumen de sesión** nuevo (`…/sessions/harness/AAAA-MM-DD-HHMMSS-harness-resumen-<id8>.md`, o `daily/harness/…`), con el formato de nota de sesión del dueño, `origin: curated` y la lista de capturas de las que sale.
- **Contexto reciente**: añade, **solo al final** y sin tocar un byte existente, una viñeta por sesión resumida bajo `## <hoy>` de `Memoria/contexto-reciente.md` (el formato de su curador), con **solo** texto que tecleó la persona y hechos que vio el harness como recuentos (ficheros escritos, órdenes ejecutadas y fallidas), **nunca** texto del modelo ni nombres de programa o rutas que eligió.
- **Rotación de las capturas** (tarea 7.15 de `memory-capture`): una captura ya resumida se **mueve** a `…/harness/archivo/AAAA-MM/`, que ni la búsqueda ni el lector leen; nunca se borra; crecimiento acotado de lo que se busca.
- **Memoria primero**: la regla de memoria se reescribe para decir *cuándo* buscar, y cada pregunta lleva, si las hay, **pistas locales** (≤ 600 B): títulos y rutas de notas curadas cuyo texto contiene los términos de la pregunta, calculadas en el equipo sin ningún envío. Una pregunta trivial no lleva pistas ni cuesta vueltas. Se mide con un juego fijo de preguntas sintéticas.
- **Revisar y retirar**: `/curate list` (lo que el curador escribió) y `/forget <id>` (una caja: mueve al archivo una nota que escribió el harness, si sus bytes siguen siendo los suyos).
- **Destilar con el modelo, bajo demanda**: `/curate distill` hace **una** pregunta al proveedor en una conversación aparte y sin herramientas, con los resúmenes aún no destilados, y escribe las lecciones que vuelvan en un JSON cerrado con nonce, con evidencia literal comprobada, `origin: model`; las decisiones propuestas pasan por la caja de decisiones de siempre.
- **Riesgos aceptados por el dueño el 2026-12-01** (design, «Decisiones del dueño»): una línea del harness en `contexto-reciente.md` puede perderse si su curador reescribe el fichero a la vez (nunca una suya); en una máquina personal con el hub de su sistema, las lecciones de `/curate distill` salen de la máquina y `/forget` no las retira del hub; los títulos y rutas de las pistas viajan al proveedor en cada pregunta que coincide.
- **Nunca órdenes**: el curador nunca escribe en `Memoria-CC/`, nunca una preferencia, nunca `origin: owner`; solo lee capturas del harness cuyos bytes casan con su fila `applied` (HMAC).
- **Interruptores**: `HARNESS_MEMORY_CURATE=on|off` (falla cerrado), `/curate` (estado), `/curate now`, `/curate list`, `/curate distill`, `/recall hints on|off`.
- **Auditoría sin texto**: migración 024 (`memory_curations`, `memory_curation_sources`, estado de archivo de cada captura).

## Qué NO entra en el alcance

- **El Sueño** (corte E): fusionar duplicados, compactar `contexto-reciente.md` de más de 30 días, reparar índices. D no lo bloquea: escribe ficheros con nombres propios, deja el contexto en el formato que su Sueño compacta y no toca `Memoria/Archivo/` ni `Memoria/Suenos/`.
- **Embeddings o búsqueda semántica**: hay una investigación aparte. D deja el orden de resultados en una sola función para que otra puntuación entre después.
- **Escribir o editar** `Memoria-CC/` (ninguna `feedback_`, `project_`, `reference_`, `user_`, ni `MEMORY.md`), `Memoria/preferencias.md`, `perfil.md`, `personas.md`, `proyectos-activos.md`, `_index.md`, `_project.md`, `daily/AAAA-MM-DD.md`, `Lecciones/_INDEX.md`, `Decisiones/_INDEX.md`. Su curador escribe varios de ellos; el del harness no.
- **Editar o borrar** cualquier nota que no escribió el harness, o una suya cuyos bytes cambiaron. **Borrar** capturas o el archivo: nunca.
- **Un curador con modelo automático** en segundo plano: el proveedor es una página web compartida con la conversación de la persona; el dueño decidió el 2026-12-01 que el modelo destile solo con `/curate distill`.
- **La CLI** (`main.py memory …`): sigue sin escribir en el vault (requisito vigente de `memory-vault`); solo gana `memory curate --dry-run`, de lectura.
- **Windows**: el mismo código; la ejecución en Windows queda NOT RUN.
- **Capacidades vigentes**: ninguna de `openspec/specs/` se modifica. Grep del 2026-12-01: `grep -rln -i "curad\|curator\|archiv" openspec/specs/` → 3 ficheros: `memory-vault` (el lector salta `Memoria/Archivo/`; y «ningún comando de memoria SHALL crear…», que habla de los comandos `memory …` de la CLI y se respeta), `project-context` («notas curadas» como orden del bloque, sin cambio) y `memory-maintenance` («paso previo al curador y al Sueño», sin cambio). La escritura nueva va como capacidad nueva (`memory-curation`), como hizo la captura; `memory-tools`, `memory-recall` y `memory-capture` (sin archivar) ganan requisitos por delta en este change.

## Corte, riesgo, SEC y plataformas

- **Corte:** Corte 14 · Aprender en la memoria, tramo D (hoja de ruta de `memory-recall`). Hito 3, paso 3.4 del plan por hitos (`docs/plan/2026-11-27-plan-por-hitos.md`). Ese paso dice «Curación asistida («Sueño»), con aprobación»; la decisión 3 del dueño del 2026-11-29 («automático como el mío») lo cambia, y el plan se corrige en este corte (tarea).
- **Riesgo:** **N2**. Escrituras nuevas sin caja en el vault, incluida la primera que **añade** bytes a un fichero que no creó el harness (`Memoria/contexto-reciente.md`), y el primer movimiento de ficheros del harness.
- **SEC que cubre:** 01 (credenciales: lo que el curador lee y escribe pasa por el redactor y la retención por línea), 03 (lo curado es dato, nunca preferencia ni orden; texto del modelo nunca en lo que se carga solo), 04 (confinado: destinos de una lista cerrada, sin enlaces, sin `..`, nombres del harness), 13 (la lista de primitivas de escritura de `harness/memory/` se estrecha a mano), 15 (topes por pasada, por día y por nota).
- **Plataformas:** puerta en macOS con el Mock y el vault sintético. Mismo código en Windows (sin `sys.platform`, `os.name`, `fcntl` ni `msvcrt`; enlaces duros y `O_APPEND` en NTFS), **NOT RUN** en Windows. Copilot real: solo `/curate distill` y la medida de «memoria primero», demo del dueño.

## Capabilities

### New Capabilities

- `memory-curation`: qué destila el harness de sus capturas sin preguntar (resumen de sesión, contexto reciente), qué lleva al archivo, qué nunca escribe, cómo se revisa y se retira, cómo se destila con el modelo bajo demanda, y qué pasa si falla a medias.

### Modified Capabilities

Ninguna de `openspec/specs/`. Deltas sobre changes sin archivar, en este change:
- `memory-tools`: la capa `resumen`, el origen de una lección del harness, el orden curado antes que crudo, y que lo archivado no se busca ni se lee.
- `memory-recall`: la regla de «memoria primero» dice cuándo buscar; las pistas locales.
- `memory-capture`: una captura resumida se archiva, nunca se borra.

## Impact

- **Código nuevo:** `harness/memory/curator.py` (puro: agrupar, resumir, viñeta, pistas), `harness/curation_flow.py` (fuera del paquete de memoria: cuándo corre, registro, topes, nunca lanza), `harness/memory/distill.py` (puro: el prompt cerrado y la lectura del JSON con nonce).
- **Escritor del vault** (`harness/memory/decisions.py`): `write_digest` (crear), `append_context` (añadir al final), `archive_note` (enlace duro + retirar el nombre viejo), `write_lesson` (crear), cada una con su test de estructura.
- **Código que cambia:** `harness/memory/tools.py` (capa y orden), `harness/memory/recall.py` (regla), `harness/memory/context.py` (pistas), `harness/shell/conversation.py`, `commands.py`, `completion.py` (`/curate`, `/forget`, `/recall hints`), `harness/storage/repositories.py`, `harness/cli.py` (`memory curate --dry-run`).
- **Migración:** `024_memory_curation.sql`.
- **Tests de seguridad:** `tests/security/test_memory_no_writes.py` se estrecha; `tests/security/test_memory_curation_structure.py` nuevo.
- **Fixtures:** `tests/fixtures/memory-first/` (vault sintético con notas curadas y el juego fijo de preguntas), respuestas del Mock para `/curate distill`.
- **Documentación:** `SECURITY.md` (excepción nueva: la curación), `docs/security/known-debt.md`, `docs/runbook/harness-funcional.md` (receta de 5 pasos), `docs/plan/2026-11-27-plan-por-hitos.md` (paso 3.4), README (memoria).
- **Ningún código de proveedor ni de navegador**: `/curate distill` usa una sesión propia del harness sin conversación remota todavía (`remote_ref` vacío), que el proveedor ya abre como conversación nueva (`LLMRequest`, `harness/core/contracts.py`).

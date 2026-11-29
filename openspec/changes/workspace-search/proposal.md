# Proposal

## Why

Hoy el modelo no puede **buscar** en la carpeta de trabajo: para encontrar dónde se define una función tiene que listar carpetas y leer ficheros uno a uno, y cada lectura en `/agent` cuesta una vuelta entera con el proveedor. Medido el 2026-11-28 en macOS sobre `origin/develop` = `96bb8b7`:

- la tabla del servidor interno `workspace` tiene **4** herramientas, `list`, `read`, `write` y `edit` (`harness/workspace/server.py`, `TOOLS`); ninguna busca;
- `list` muestra como mucho **500** entradas y **3** niveles (`LIST_MAX_ENTRIES`, `LIST_MAX_DEPTH`); `read`, **400** líneas de **un** fichero por llamada;
- el catálogo de las dos lecturas ocupa **572** caracteres (`tests/unit/test_workspace_shell.py::test_the_catalogue_names_the_two_tools_without_the_path`), sobre un tope de **8 000** (`MAX_CATALOGUE_CHARS`).

Es el resto del paso **2.3** del Hito 2 del plan por hitos (`docs/plan/2026-11-27-plan-por-hitos.md`: «`/undo` de un nivel; buscar (`grep`, `glob`)»), el tramo **B5** del diseño de `workspace-tools` (D5). El `/undo` va en otro change, en paralelo.

Tres cifras del mismo día deciden el diseño (detalle en `design.md`, D1):

- El módulo `re` de Python no tiene plazo y **no suelta el GIL** mientras busca: con `(a+)+$` sobre 25 «a» y un «!» en un hilo, un `time.sleep(0.05)` del hilo principal tardó **2,54 s** en volver.
- La comprobación de sintaxis que proponía D5 de `workspace-tools` (sin grupos cuantificados, sin referencias atrás, sin «lookaround») **no basta**: `\w*\w*\w*\w*b`, que la pasa, tardó **8,7 s** con una línea de 201 caracteres, y `\w*\w*\w*\w*\w*\w*b`, más de **30 s** con 201.
- Arrancar `python -I -S -c "import re, json, sys"` cuesta **21 ms** (5 medidas entre 20,5 y 20,9 ms).

## What Changes

- **Dos herramientas nuevas de lectura en el servidor interno `workspace`**, `auto_read` como `read` y `list`, en `/plan` y en `/agent`:
  - `glob {pattern, path?}`: los ficheros cuyo camino casa con un patrón de `*`, `?` y `**`; un patrón sin `/` casa con el nombre a cualquier profundidad.
  - `grep {pattern, path?, glob?}`: las líneas que casan con una expresión regular de Python en los ficheros de texto, como `ruta:línea: texto`; `glob` filtra los ficheros; `path` puede ser una carpeta o un fichero.
- **El mismo confinamiento y las mismas reglas que `read`**, con el mismo código: forma de la ruta, camino real sin seguir enlaces, enlaces duros fuera, nombres prohibidos que ni se abren ni se listan, y para `grep` cada fichero pasa las reglas de contenido de `read` (`credential_in_file`, `binary`, `too_large`); el que `read` rechazaría se salta y se cuenta por su código, nunca se cita. Cada línea mostrada pasa por la misma redacción que `read`.
- **Topes:** 5 000 entradas recorridas, 200 ficheros de `glob`, 2 000 ficheros y 8 MiB leídos por `grep`, 100 coincidencias, líneas cortadas a 300 caracteres, 16 KiB de salida, 5 s por llamada; orden determinista por nombre, y una nota «N more» cuando se corta.
- **Expresiones sin ReDoS:** el patrón se busca en un proceso de Python aparte, aislado (`-I -S`), que solo recibe las líneas ya leídas bajo las reglas y devuelve números de línea; si un fichero tarda más de 1 s se mata el proceso y la llamada se rechaza con `pattern_too_slow`.
- **Tres códigos nuevos**, cerrados: `pattern_invalid`, `pattern_too_slow` y `search_failed`, en una migración nueva (**016**; la 015 es la de `/undo`, #56) que reconstruye `workspace_events` con su lista.
- **Envío:** como `read` y `list`. Lo que devuelven va al proveedor en `/agent` con el modelo de envío vigente (encendido por defecto) y no sale nada, ni siquiera un rechazo, con `/workspace send off`.
- **Auditoría:** las mismas dos filas que una lectura (`tool_calls` y `workspace_events`), sin ruta, patrón ni texto.
- **Demo** `scripts/demo_workspace_search.py` y una sección del runbook.

## Qué NO entra en el alcance

- **No hay CLI**: ni `main.py workspace glob` ni `main.py workspace grep`; las dos herramientas solo existen en la conversación (decisión por defecto 1 de `design.md`).
- `.gitignore` no se interpreta y no se salta ninguna carpeta por su nombre (`node_modules`, `.venv`): decisión 2 de `workspace-tools`, que sigue por defecto. Para no gastar el tope, se busca en una subcarpeta con `path`.
- `glob` no tiene clases `[]` ni llaves `{a,b}`; `grep` no tiene opciones de mayúsculas ni de contexto (sirve `(?i)` dentro del patrón), ni busca a través de líneas, ni ordena por fecha.
- Ningún nombre fuera de `PATH_PATTERN` (un espacio, un acento) se puede nombrar en `path`, igual que en `read`; los ficheros con esos nombres sí aparecen en los resultados.
- No se modifica ninguna capacidad vigente. Grep del 2026-11-28 sobre `openspec/specs/` (`grep -rln -i "workspace\|carpeta de trabajo\|grep\|glob" openspec/specs/`): **0** ficheros. `workspace-files` vive en un change sin archivar (`workspace-tools`); este change añade su propia capacidad y no edita su delta, cuyo requisito «Búsqueda acotada» queda sustituido por el de aquí (D1 de `design.md`).

## Corte, riesgo, SEC y plataformas

- **Corte:** Corte 12 · Herramientas de la carpeta de trabajo (`docs/plan/2026-11-24-ai-harness-cortes.md`), tramo B5. Hito 2, paso 2.3 del plan por hitos.
- **Riesgo:** **N1**: lee ficheros de la persona y lo envía al proveedor en `/agent`; no escribe nada.
- **SEC que cubre:** 01 (ficheros con credencial saltados; redacción de cada línea; ni ruta ni patrón en la auditoría), 03 (cada línea mostrada como texto ajeno, tras `| `), 04 (recorrido sin enlaces, sin enlaces duros, sin salir de la carpeta) y 15 (topes de entradas, ficheros, bytes, coincidencias, salida y tiempo; patrón lento cortado matando el proceso).
- **Plataformas:** la puerta es macOS. El mismo código corre en Windows, sin `sys.platform` ni `os.name`; en Windows queda **NOT RUN**: el arranque del proceso que busca y su muerte con `kill`.

## Capabilities

### New Capabilities

- `workspace-search`: buscar ficheros por patrón y texto en ficheros de la carpeta de trabajo, con el confinamiento de las lecturas, topes, orden determinista y un patrón que nunca bloquea la sesión.

### Modified Capabilities

Ninguna en `openspec/specs/` (grep de arriba).

## Impact

- **Código nuevo:** `harness/workspace/search.py` (el recorrido, `glob` y `grep`), `harness/workspace/matcher.py` (el proceso que busca, con su plazo), la migración `016_workspace_search_codes.sql`.
- **Código que cambia:** `harness/workspace/server.py` (dos herramientas y su texto), `codes.py` (tres códigos), `audit.py` (la lista de códigos de `workspace_events`).
- **Dependencias:** ninguna nueva (`subprocess`, `json`, `re`, `threading`, `queue`).
- **Documentación:** `SECURITY.md`, `docs/security/sec-matrix.md` (SEC-01, 03, 04 y 15), `docs/security/known-debt.md`, `docs/runbook/workspace-tools.md` («Buscar»), el plan por cortes y el plan por hitos.

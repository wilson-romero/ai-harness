# Tasks

Leyenda: **oráculo** = qué dice SÍ; **control negativo** = la mutación con la que ese oráculo tiene que decir NO antes de marcar la tarea; **recibo** = lo que se pega aquí al marcarla. Sin recibo, no se marca `[x]`. Cada grupo empieza por sus tests, en rojo, antes del código. Rama `feature/memory-capture` desde `develop` = `ad4d3c7`. Fechas en hora de Bogotá.

## 0. Diseño

- [x] 0.1 Premisas medidas (tabla «Context» del design): el `memoria-capture.sh` del dueño en `92b19ea`, el escritor del vault, la lista blanca, el fin de un turno, el bloque del proyecto. Oráculo: líneas citadas y `grep`. **Recibo:** tabla «Context» del design; `git grep -n -i capture ad4d3c7 -- harness/` = 25 líneas, ninguna un escritor de turnos (proposal).
- [x] 0.2 `openspec validate memory-capture --strict`. Oráculo: código 0. **Recibo:** `Change 'memory-capture' is valid`.

## 1. Lo puro: nombre, carpeta y nota (`harness/memory/capture.py`)

- [x] 1.1 Tests primero (rojo): `tests/unit/test_memory_capture.py`: forma del nombre y de la carpeta (D1), frontmatter y secciones (D2), limpieza y retención (D3), topes medidos tras escapar (D5), CRLF, texto hostil (frontmatter, `---`, `#`, `[[`, rutas). Oráculo: fallan por lo que falta. **Recibo:** con el módulo en esqueleto (`NotImplementedError`), `44 failed in 15.36s`.
- [x] 1.2 `capture.py`. Oráculo: 1.1 en verde. **Control negativo:** sin retención por línea; sin escapar; tope medido antes de escapar. **Recibo:** `44 passed`; mutantes M1, M2, M3 y M13 (grupo 4.3) muertos. Medido con `render_capture`: peor caso 5 474 bytes (≤ 6 144), turno «hola»/«ok» 664 bytes. Un cambio del test: sin proyecto no hay `project:` (`project: -` no es YAML válido), y el design lo dice.

## 2. El camino de escritura (`write_capture`)

- [x] 2.1 Tests primero (rojo): `tests/unit/test_capture_writer.py`: escribe en `projects/P/sessions/` y `daily/`, crea solo `sessions/`/`daily/`, rechaza un enlace en cada parte, otra mayúscula, un proyecto que no existe, un nombre que no es de captura, un nombre ocupado (`conflict`, sin cambiar el existente), un vault de solo lectura; dos escritores a la vez. Oráculo: rojo por lo que falta. **Recibo:** con `write_capture` en esqueleto, `25 failed in 0.54s`.
- [x] 2.2 `decisions.write_capture` y `_publish` con la carpeta esperada. Oráculo: 2.1 en verde y los tests del escritor de siempre (`test_decision_writer.py`) en verde. **Recibo:** `test_capture_writer.py`, `test_decision_writer.py` y `test_memory_no_writes.py`: `110 passed`.
- [x] 2.3 Estructura: `tests/security/test_memory_no_writes.py` estrechado a mano (tablas de primitivas por función con `write_capture`: un `os.mkdir`, un `_write_temp`, un `_publish`, dos `_drop_temp`; cuatro mutaciones de revisión nuevas) y `tests/security/test_memory_capture_structure.py` nuevo (solo `capture_flow._capture` llama a `write_capture`; solo `Conversation._capture` llama a `capture_turn`; `_capture` solo desde `_question` y `_run_agent`; ningún escritor con caja ni herramienta del modelo llega a ella). **Control negativo:** un segundo `os.mkdir` en `write_capture` («a second mkdir while capturing»), un `mkdir` al comprobar la carpeta, publicar dos veces, borrar notas al capturar: los cuatro los caza `test_the_placement_catches_the_review_mutation`. **Recibo:** `5 passed` (estructura).

## 3. El flujo (`harness/capture_flow.py`) y la migración 023

- [x] 3.1 Tests primero (rojo): interruptores (entorno, sesión, máquina, sin vault), topes por sesión y día, fila sin texto, nunca lanza, un código por fallo. Oráculo: rojo por lo que falta. **Recibo:** `tests/unit/test_capture_flow.py` no se importaba sin `harness/capture_flow.py` (error de colección); con el flujo, uno falló por un fallo del propio test (transacción anidada), corregido.
- [x] 3.2 `023_memory_captures.sql`, `capture_flow.py`, la columna en `Session` y el repositorio. Oráculo: 3.1 en verde; los recuentos de migraciones al día. **Recibo:** `19 passed` (flujo, con dos tests añadidos: nombre nunca enviado en la traza, proyecto sin carpeta); recuentos de migraciones en `test_storage.py`, `test_response_mode.py`, `test_shell_agent.py`, `test_workspace_audit.py`, `test_workspace_runs_migration.py` y `test_workspace_write_audit.py` al día: `194 passed`. `HARNESS_MEMORY_MACHINE` y `HARNESS_MEMORY_CAPTURE` se limpian del entorno en cada test (`tests/conftest.py`).

## 4. La conversación

- [x] 4.1 Tests de la conversación: `tests/unit/test_memory_capture_shell.py` (24): un turno de chat y uno del agente capturados, traza, lo que leyó una herramienta nunca en la nota, `.env` nunca, solo completados (pregunta fallida, bucle parado), `/capture`, línea al abrir, `/status`, `/context`, vault de solo lectura con un aviso, enlace en `daily`, eco en el bloque del proyecto, ataque de preferencia, búsqueda desde otra sesión y desde la misma, CRLF. **Desviación:** estos se escribieron con el código de 4.2 ya hecho, no antes; su rojo es el de los mutantes M9, M12 y M14 (4.3), que los matan.
- [x] 4.2 `loop_flow` devuelve respuesta y traza (`TracedStep`); `conversation._capture`, `/capture`, panel, `/status`, `/context`, la línea `memory:`; `commands.py` y `completion.py`; `context.py` y `tools.py` (eco y capa), `memory_server.py`. Oráculo: 4.1 en verde. **Recibo:** `24 passed`. Tests existentes estrechados a mano, cada uno con su comentario: los cinco de `test_memory_remember_shell.py` y uno de `test_memory_recall_shell.py` que miden «el vault no cambia» tras una pregunta (miden `/remember` o `memory.write`, no la captura) corren con `HARNESS_MEMORY_CAPTURE=off`; `test_the_project_block_keeps_its_room` también (la captura de la primera conversación entraba en el bloque de la segunda, que es lo esperado); las listas de comandos (`test_shell_parser.py`, `test_shell_input.py`, `test_shell_tui_completion.py`: 22 → 23) añaden `/capture`.
- [x] 4.3 Mutantes sobre las líneas de seguridad (al menos 10), cada uno solo, con el test que lo mata. Oráculo: ninguno sobrevive. **Recibo** (script en el scratchpad, cada mutante aplicado solo y revertido, tests de captura con `-x`):
  - M1 sin retención por línea → `test_credentials_are_withheld_and_counted`
  - M2 sin escapar mensaje y respuesta → `test_hostile_text_cannot_break_the_frontmatter_or_open_a_section[message]`
  - M3 sin tope de bytes → `test_a_huge_answer_is_cut_after_escaping_and_never_inside_an_entity`
  - M4 el entorno falla abierto → `test_the_environment_switch_fails_closed[OFF-False]`
  - M6 otra mayúscula aceptada → `test_a_folder_named_in_other_case_is_refused`
  - M7 cualquier nombre `.md` → `test_only_a_capture_name_is_written[feedback_x.md]`
  - M9 se ignora `/capture off` → `test_the_session_switch_stops_it`
  - M10 tope de sesión con `>` → `test_the_bound_of_a_session`
  - M11 una ruta nunca enviada llega a la traza → `test_a_never_sent_name_never_reaches_the_trace`
  - M12 eco de la sesión en la búsqueda → `test_the_capture_of_this_session_is_not_an_echo_in_its_own_search`
  - M13 los campos cuentan fuera de las carpetas de captura → `test_a_rendered_capture_is_recognised_as_one_and_names_its_session`
  - M14 el aviso en cada turno → `test_a_read_only_vault_completes_the_turn_with_one_warning`
  - M15 sin vault se trata como fallo → `test_no_vault_writes_nothing_and_leaves_no_row`
  - M16 el tope del día no cuenta → `test_the_bound_of_a_day_counts_every_session`
  - M17 se crea la carpeta del proyecto → `test_a_project_folder_is_never_created`
  - M18 las dos capas contra enlaces quitadas a la vez → `test_a_link_anywhere_on_the_way_is_refused_and_nothing_is_written[projects]`
  - **Sobreviven solos, y es lo esperado:** M5 (seguir un enlace en el `lstat`) y M8 (no comparar la ruta real) son dos capas redundantes: cada una sola ya rechaza todo enlace del camino. Juntas (M18) mueren. Ningún test distingue una de otra, porque no hay enlace cuya ruta real sea la esperada.

## 5. Documentación y comprobaciones

- [x] 5.1 `SECURITY.md` (la excepción nueva), `docs/runbook/harness-funcional.md` (prueba de 5 pasos), README (`/capture`, la sección «Cada turno queda en el vault», `HARNESS_MEMORY_CAPTURE`). Oráculo: `uv run python scripts/check_public_safety.py <ficheros>` con código 0. **Recibo:** ver el PR (la comprobación corre también en cada commit: `public-safety: PASS`).
- [x] 5.2 Sin código condicionado por plataforma. Oráculo: `tests/unit/test_portability.py` en verde y `grep -n "sys.platform\|os.name\|fcntl\|msvcrt" harness/memory/capture.py harness/capture_flow.py` vacío. **Recibo:** `4 passed`; el grep no encuentra nada (código 1).
- [x] 5.3 Ningún código de proveedor ni de navegador cambia. Oráculo: `git diff --stat origin/develop -- harness/providers harness/browser` vacío. **Recibo:** vacío.

## 6. Puerta y demo

- [x] 6.1 Puerta rápida: `uv run pytest -m "not edge" -q -p no:cacheprovider`. Oráculo: la línea de resumen. **Recibo:** primera vuelta `2 failed, 4902 passed, 3 skipped, 301 deselected in 847.64s`: `test_sql_values.py::test_a_hostile_session_name_is_stored_literally` (su lista de tablas no tenía `memory_captures`: corregida, `tests/security/` `327 passed`) y `test_workspace_run.py::test_the_timeout_ends_the_command_and_its_children` (el inestable conocido; solo: `1 passed`). Segunda vuelta, en `32fbfe2`: `4904 passed, 3 skipped, 301 deselected in 861.16s (0:14:21)`.
- [ ] 6.2 Windows: el mismo código. **NOT RUN** (enlaces duros en NTFS, nombres, CRLF).
- [ ] 6.3 **Demo del corte con Copilot real (dueño):** en una sesión de un proyecto sintético, dos preguntas; `/status` dice 2 turnos escritos; en una sesión nueva, «busca en segunda memoria <palabra de la primera>» encuentra la captura con la capa `captura`. Evidencia: las líneas de `/status`, la ruta y la fila de la búsqueda, en el SHA del merge. Estado: **NOT RUN**.

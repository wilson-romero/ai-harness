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

## 7. Revisión independiente de #75 (en `d4bb541`: «merge no», sin ALTA)

Cada test se vio en rojo antes del arreglo (salvo donde se dice); los mutantes R1–R22 se aplicaron de uno en uno (R21 y R22 combinan dos) con los tests de captura y `-x`.

- [x] 7.1 **M1, secretos en la traza.** De una orden solo se escribe el programa (`argv[0]` sin carpeta) y su código. Tests: `test_a_command_shows_only_its_program_and_exit_code[…]` (9 casos: `docker login -p`, `sshpass -p`, `curl -u`, `redis-cli -a`, `htpasswd -b`, `aws configure set …`, rutas POSIX y Windows, `env TOKEN=`), `test_the_loop_s_steps_become_a_trace_with_exit_codes`. **Recibo:** rojo `9 failed` y `1 failed`; verde. Mutantes R1, R2 muertos.
- [x] 7.2 **M1, nombres en español.** `credential_line` retiene `nombre: valor` / `nombre=valor` con el nombre primero en la línea y una parte `contraseña(s)`, `contrasena(s)`, `clave(s)`; la prosa no. Tests: `tests/unit/test_credential_lines_es.py` (22), `test_a_spanish_credential_line_is_withheld[…]` (5). **Recibo:** rojo `10 failed, 11 passed`; verde `22 passed`. Mutantes R3, R4, R5 muertos. La prosa libre es el hueco escrito en SECURITY.md (`test_free_prose_is_the_documented_gap`).
- [x] 7.3 **M4, subcarpeta `harness/`.** `capture_folder` → `(projects, P, sessions, harness)` / `(daily, harness)`; el escritor crea `sessions/`/`daily/` y `harness/` de una en una (`_CREATABLE = 2`), cada una comprobada otra vez; los mismos rechazos (enlace, otra mayúscula, fichero, proyecto ausente). Las líneas de los scripts del dueño, citadas en design D1. Tests: `test_the_folder_of_a_project_and_of_no_project`, `test_what_is_a_capture_folder_by_path[…]`, `test_a_capture_of_a_project_adds_its_harness_folder_and_one_file`, `test_missing_sessions_and_daily_are_created_with_their_harness_folder`, `test_a_link_anywhere_on_the_way_is_refused_and_nothing_is_written[…harness]`, `test_a_harness_folder_named_in_other_case_is_refused[…]`, `test_a_harness_that_is_a_file_is_refused`, `test_a_harness_folder_made_as_a_link_between_the_check_and_the_mkdir_is_refused` (verde ya en el primer intento: la comprobación tras `mkdir` existía; lo fija R22), `test_a_capture_never_lands_in_the_owner_s_own_sessions_or_daily` (estructura). **Recibo:** rojo `27 failed` (puro) y `1 failed` (escritor); verde. Mutantes R6, R7, R13, R14 muertos.
- [x] 7.4 **M3, fuera del bloque del proyecto.** `_select` salta toda nota de una carpeta de captura por su ruta; `build_context` ya no recibe `session_id`. Tests: `test_the_project_block_never_holds_a_capture`, `test_a_skill_step_with_project_memory_gets_no_capture` (B2). **Recibo:** ambos verdes ya tras 7.3: con la subcarpeta, `project_section` solo da sección a notas directamente en `sessions/`, así que la exclusión por ruta es una segunda capa. R12 (quitar esa capa) sobrevive solo, como M5/M8; R21 (las dos capas) muere.
- [x] 7.5 **M2, el recorrido.** Las carpetas de captura se recorren al final y se aceptan solo las `CAPTURE_WALK_MAX` = 2 000 de nombre más alto; las demás se cuentan (`captures_left_out`), nada se borra; `memory.search` lo dice. Tests: `tests/unit/test_capture_walk.py` (5, con 20 000 capturas en `daily/harness/`: 2,3 s). **Recibo:** escritos tras el código (desviación); su rojo es el de R8, R9, R10, R11, todos muertos.
- [x] 7.6 **B1.** `test_a_truncated_answer_is_not_captured[agent|question]`. **Recibo:** la primera versión solo pasaba por el agente y R20 sobrevivía; con `[question]` (agente apagado para el proveedor) R20 muere.
- [x] 7.7 **B2.** Sin objeto tras 7.4 (`skills/commands.py` construye el bloque sin sesión y ninguna captura entra). Test: `test_a_skill_step_with_project_memory_gets_no_capture`.
- [x] 7.8 **B3.** Sin objeto: la traza ya no lleva argumentos; SECURITY.md lo dice.
- [x] 7.9 **B4, carrera de topes: opción 1.** Fila `pending` insertada con la cuenta de los topes en un `BEGIN IMMEDIATE`, actualizada con el resultado; `pending` cuenta. Migración 023 (sin fusionar) con `pending` y su `CHECK`. Tests: `test_a_pending_capture_counts_against_the_bound`, `test_the_row_is_pending_while_the_note_is_written`, `test_a_second_process_at_the_bound_while_one_writes_is_refused`, `test_turn_numbers_are_never_given_twice`. **Recibo:** rojo `4 failed` (`CHECK constraint failed`); verde `23 passed`. R17 muerto.
- [x] 7.10 **B5.** `_write_temp(…, before_writing=…)` comprueba el camino tras crear el temporal y antes del primer byte. Test: `test_a_folder_swapped_for_a_link_before_the_content_is_written_gets_no_content`. **Recibo:** rojo; verde. R16 muerto. Lo que queda (un temporal **vacío** al otro lado, borrado) está escrito junto a la carrera del `mkdir`.
- [x] 7.11 **B6.** `escape_line` escapa reglas con espacios. Test: `test_a_spaced_rule_is_escaped[…]` (4). **Recibo:** rojo `4 failed`; verde. R18 muerto.
- [x] 7.12 **B7.** Con la carpeta del proyecto ausente, la línea de `/context` y `/status` dicen `off (the session's project has no folder projects/<P>/ in the vault)`; con ella, `… in projects/<P>/sessions/harness/)` o `… in daily/harness/)`. Tests: `test_the_opening_line_says_the_truth_when_the_project_folder_is_missing`, `test_the_opening_line_names_each_folder`. **Recibo:** rojo `2 failed`; verde. R19 muerto.
- [x] 7.13 Mutantes: 22, 20 muertos; R12 y R15 sobreviven solos (capas redundantes) y mueren combinados (R21, R22).
- [x] 7.14 Puerta rápida `uv run pytest -m "not edge" -q -p no:cacheprovider`: **`4972 passed, 3 skipped, 301 deselected in 845.39s (0:14:05)`**. `openspec validate memory-capture --strict`: `Change 'memory-capture' is valid`. `public-safety: PASS` en cada commit.
- [ ] 7.15 **Archivar o rotar las capturas viejas**: para el corte D/E. Hoy no se borra ninguna; la búsqueda lee las 2 000 más recientes y dice cuántas dejó fuera.

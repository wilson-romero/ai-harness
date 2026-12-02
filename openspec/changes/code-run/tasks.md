# Tasks

Estado: **implementado** en `feature/code-run` (2026-11-29): `/run` completo en la conversación y, tras mergear `agent-by-default`, la orden como tercer tipo de paso del agente (6.2, sección 10). Las decisiones están en `design.md` (D1–D14 y «Decisiones del dueño tomadas por defecto»). Reemplaza el plan del 2026-11-27 (bloques de código de la respuesta). Cada test nuevo se vio fallar antes de escribir su código.

## 1. Antes de escribir código

- [x] 1.1 Medir la premisa: ningún camino de la conversación lleva a un proceso.
  - Oráculo: `grep -rn "create_subprocess\|Popen\|_create_platform_compatible_process" harness/` sobre `develop` + `feature/code-run` antes del cambio.
  - Recibo (2026-11-29): un solo acierto, `harness/mcp/client.py` (el supervisor MCP).
- [x] 1.2 Medir el fin del árbol con las utilidades del SDK (design, Context).
  - Oráculo: `scratchpad/measure/m.py` (fuera del repo) en macOS arm64.
  - Recibo: árbol que obedece SIGTERM, 0,03–0,05 s tras el plazo; árbol que lo ignora, 2,03 s; `python -c pass`, 0,02 s.
- [ ] 1.3 Actualizar la fila del **Corte 13** de `docs/plan/2026-11-24-ai-harness-cortes.md`: una orden en la carpeta de trabajo en lugar de un bloque de la respuesta; SEC 01, 03, 04, 07, 12, 15 y 17.
  - Se ve hecho: el diff del plan, aprobado por Wilson. **Pendiente de Wilson**: no se toca el plan sin su aprobación.

## 2. Modelo de la orden (D1–D6, D14)

- [x] 2.1 `harness/workspace/run.py`: `check_argv`, `check_timeout`, `pinned_path`, `command_env`, `resolve_program`, `locate_cwd`, `prepare`, `recheck`.
  - Oráculo: `tests/unit/test_workspace_run.py` (forma del argv, operadores sueltos, caracteres de shell literales, lista blanca y entorno que ve el hijo, PATH absoluto, programa de la carpeta, shells y enlace a un shell, `.bat`/`.cmd`, bit de ejecución, carpeta confinada y enlace como carpeta, límites del plazo).
  - Control negativo: mutantes M3, M4, M7, M8 y M10 de la tabla 7.1.
- [x] 2.2 `PYTHONDONTWRITEBYTECODE=1` en el entorno fijado (encontrado por la demo).
  - Oráculo: `tests/unit/test_workspace_run.py::test_an_edit_of_the_same_size_in_the_same_second_is_seen_by_the_next_run`.
  - Control negativo: visto fallar antes del cambio (`('-1', '-1') == ('-1', '5')`).
- [x] 2.3 `PYTHONIOENCODING=utf-8:backslashreplace` en el entorno fijado (Windows run 14: un hijo Python escribía sus tuberías en cp1252 y moría con un carácter fuera de ella). La caja lo muestra en su línea `env:` como los demás. Primero fue `PYTHONUTF8=1`; el dueño lo cambió tras la revisión de #80 porque también cambia la codificación de los ficheros del hijo. El manejador `backslashreplace` se añadió tras la segunda revisión (decisión del dueño): con `utf-8` a secas, en un locale C un nombre de fichero que no es UTF-8 rompía el programa (`UnicodeEncodeError`); ahora sale con 0 y el byte se ve como escape. Oráculo: `tests/unit/test_workspace_run.py::test_a_name_that_is_not_utf8_never_breaks_a_python_child_and_stays_visible`; control negativo: con `utf-8` a secas, mutante muerto.
  - Oráculo: `tests/unit/test_workspace_run.py::test_a_python_child_writes_its_pipes_in_utf8_whatever_the_code_page` (locale ISO-8859-1 en macOS como sustituto de cp1252) y la línea `env:` de `tests/unit/test_workspace_run_flow.py::test_the_box_shows_the_exact_command_and_says_there_is_no_sandbox`.
  - Control negativo: visto fallar sin la variable (`UnicodeEncodeError: 'latin-1' codec…` en el hijo); mutante en una copia, muerto. En Windows: NOT RUN.

## 3. Ejecución acotada (D7, D8, D13)

- [x] 3.1 `run_bounded`: un único sitio de arranque con lista, stdin cerrado, los dos flujos leídos en paralelo, plazo, parada, fin del árbol también tras una salida limpia, `start_failed`.
  - Oráculo: `tests/unit/test_workspace_run.py` (código de salida y dos flujos, stdin cerrado, plazo con hijos, Ctrl+C, hijo tras salida limpia, por un fichero de latido) y `tests/security/test_workspace_run_structure.py`.
  - Control negativo: mutantes M2, M5, M6, M12 y M16.
- [x] 3.2 `render`: cabeza y cola, tope de líneas y de caracteres, marca, redacción sobre el texto entero, invisibles visibles.
  - Oráculo: `tests/unit/test_workspace_run.py` (salida grande, muchas líneas cortas, token y bidi, clave privada partida).
  - Control negativo: mutante M14.

## 4. Caja, aprobación y auditoría (D9, D12)

- [x] 4.1 `harness/workspace/run_flow.py`: rechazos sin caja, caja, aprobación, comprobación otra vez antes de arrancar, filas, recuperación.
  - Oráculo: `tests/unit/test_workspace_run_flow.py` (contenido de la caja, rechazo, no interactivo, caducada, concedida sin argumentos en las filas, plazo, cada rechazo con su código, sin carpeta, carpeta suspendida, otra en curso, programa cambiado con la caja abierta, líneas de aviso, hash que cambia con cada campo, CHECK igual a `RUN_RESULT_CODES` y `RUN_STATES`, `running` → `uncertain`, `completed` sin aprobación rechazada por la base).
  - Control negativo: mutantes M1, M11 y M13.
- [x] 4.2 Migración `018_workspace_runs.sql` y listas de migraciones de los tests.
  - Oráculo: `tests/unit/test_storage.py`, `tests/security/test_sql_values.py` y los tests de orden de migraciones (`test_workspace_audit.py`, `test_workspace_write_audit.py`, `test_shell_agent.py`, `test_response_mode.py`).

## 5. La orden `/run` en la conversación

- [x] 5.1 `CommandSpec("run")` solo con nombre completo, `_cmd_run` con el entorno del arranque y la caja de los botones, `_plan_busy` durante la ejecución, `run_flow` importado solo al usarse.
  - Oráculo: `tests/unit/test_workspace_run_shell.py` (caja y salida, rechazo, no interactivo, opciones, opción mala, sin carpeta, PATH del arranque, `/ru` y `/r`, respuesta que dice `/run`, salida que dice `/run` o `approve`, `run` fuera de `TOOLS`, plan con `workspace.run` → `tool_not_allowed`, Ctrl+C termina el árbol, pantalla completa con botones) y `tests/security/test_mcp_structure.py::test_the_cli_does_not_import_the_sdk_for_other_commands`.
  - Control negativo: con la importación arriba, el test del SDK falló en la batería completa (2026-11-29).

## 6. El bucle del agente (D11)

- [x] 6.1 `harness/workspace/run_step.py`: `RUN_ENTRY`, `RunBudget`, `StepContext`, `run_step` y `run_flow.refuse_run`.
  - Oráculo: `tests/unit/test_workspace_run_step.py` (entrada válida y fuera de `TOOLS`, misma caja con su origen, salida redactada al proveedor, send off retiene, sin aprobación no corre, modo plan sin caja, límite del bucle, argumentos que no son lista).
  - Control negativo: mutantes M9, M11 y M15.
- [x] 6.2 Conectada (D11, revisada): `workspace.run` en la vista del agente (`WorkspaceServer(runs=True)`), nunca en plan mode; `plan.mixed_plan` con un paso de orden por plan; `PlanSetting.run_writes` despacha un plan de orden a `run_step.run_plan` (la caja de `/run`, filas enlazadas con `plan_id`/`plan_step`); `write_flow.RunGuard` por bucle (5 órdenes, rechazos por efecto); `loop.results_block` devuelve la línea y la salida como datos, sin rutas absolutas. Tests: `tests/unit/test_workspace_run_loop.py` (escritos con el cableado: sin él no hay herramienta `run` que probar). Demo extendida.

## 7. Verificación

- [x] 7.1 Mutantes sobre una copia desechable de `HEAD` (`scratchpad/mutants/mutate.py`, fuera del repo), ejecutando solo los tests nombrados.

  | # | Mutación | Test que falla | Resultado |
  |---|---|---|---|
  | M1 | se ejecuta sin aprobación concedida | `test_workspace_run_flow.py::test_a_rejected_box_runs_nothing_and_leaves_its_row` y 4 más | KILLED (5 fallan) |
  | M2 | arranque por `/bin/sh -c "<texto>"` | `test_workspace_run.py::test_arguments_reach_the_program_literally_with_no_shell` | KILLED |
  | M3 | operadores de shell aceptados | `test_workspace_run.py::test_argv_outside_its_shape_is_refused` | KILLED (5 casos) |
  | M4 | shells no rechazados por nombre | `test_workspace_run.py::test_shells_elevation_and_escapes_are_refused`, `test_a_link_to_a_shell_under_another_name_is_refused` | KILLED (13) |
  | M5 | el plazo mata solo al líder | `test_workspace_run.py::test_the_timeout_ends_the_command_and_its_children`, `test_a_child_left_behind_after_a_clean_exit_is_ended_too` | KILLED |
  | M6 | stdin abierto | `test_workspace_run.py::test_stdin_is_closed` | KILLED |
  | M7 | se copia todo el entorno | `test_workspace_run.py::test_only_the_allow_list_reaches_the_command`, `test_the_child_sees_exactly_the_allow_listed_environment` | KILLED |
  | M8 | PATH sin reducir a entradas absolutas | `test_workspace_run.py::test_a_relative_path_entry_never_finds_a_program` | KILLED |
  | M9 | send off no retiene la salida | `test_workspace_run_step.py::test_send_off_withholds_the_output_but_the_person_still_sees_it` | KILLED |
  | M10 | carpeta de la orden sin confinar | `test_workspace_run.py::test_a_working_directory_outside_or_odd_is_refused` y 2 más | KILLED (10) |
  | M11 | el modo plan ejecuta | `test_workspace_run_step.py::test_plan_mode_runs_nothing_and_shows_no_box` | KILLED |
  | M12 | dos ejecuciones a la vez | `test_workspace_run.py::test_only_one_command_runs_at_a_time`, `test_workspace_run_flow.py::test_another_run_in_course_is_a_refusal` | KILLED |
  | M13 | sin comprobar el programa antes de arrancar | `test_workspace_run_flow.py::test_a_program_changed_while_the_box_is_open_does_not_run` | KILLED |
  | M14 | salida sin redactar sobre el texto entero | `test_workspace_run.py::test_a_private_key_split_across_lines_is_redacted` | KILLED |
  | M15 | sin límite por bucle | `test_workspace_run_step.py::test_a_loop_runs_at_most_its_limit` | KILLED |
  | M16 | un `import subprocess` en `run_flow.py` | `test_workspace_run_structure.py::test_the_work_folder_and_the_conversation_have_one_way_to_a_process` | KILLED |

  - Recibo (2026-11-29): `mutants: ALL KILLED` sobre `b06c072` y otra vez sobre `30936f0`.
- [x] 7.2 Sin código por plataforma.
  - Oráculo: `tests/unit/test_portability.py` en verde; `grep -n "sys.platform\|os.name\|fcntl\|msvcrt" harness/workspace/run*.py` sin aciertos.
- [x] 7.3 Control negativo del test estructural: `test_the_oracle_flags_every_form` comprueba que el oráculo marca `subprocess`, `os.system`, `shell=True`, `asyncio.create_subprocess_*` y una segunda llamada al arranque.
- [x] 7.4 Documentación: `SECURITY.md` («Ejecutar órdenes en la carpeta de trabajo»), `docs/security/sec-matrix.md` (SEC-17 y sus mutaciones), `docs/security/sec-states.json`, `scripts/check_sec_matrix.py` (17 filas), `docs/security/known-debt.md` (20), runbook `docs/runbook/workspace-tools.md` («Ejecutar una orden (code-run)»).
  - Oráculo: `uv run python scripts/check_sec_matrix.py` dice PASS con 17 filas; `scripts/check_public_safety.py` PASS.
- [x] 7.5 `openspec validate --all --strict`.
- [x] 7.6 Puerta rápida sin Edge (`verify-fast.sh`) en el árbol limpio del último commit: `verify-fast (no Edge): PASS on <sha>` (el SHA está en el PR).
- [ ] 7.7 Windows en el PC de pruebas: `uv run pytest tests/unit/test_workspace_run*.py tests/security/test_workspace_run_structure.py` y `uv run python scripts/demo_code_run.py`. **NOT RUN** (lista en design, «Windows»).

## 8. Demo del corte

- [x] 8.1 `uv run python scripts/demo_code_run.py` (Mock, carpeta y datos temporales, órdenes sintéticas sin red): `/run` de un check que falla (exit 1) → un mensaje normal lee `calc.py`, lo edita tras su caja, corre el check tras la caja de la orden (exit 0) y recibe la salida → una orden rechazada y repetida para el bucle sin caja → `/plan` no ejecuta → los NO (rechazo, tubería, `--cwd ..`, `/ru`, respuesta del modelo que dice `/run`, terminal no interactivo) → plazo de 2 s con un hijo que se termina → la costura del bucle con send off → la auditoría sin argumentos ni salida.
  - Estado: **PASS** en macOS arm64 (2026-11-29); la última línea es `demo: PASS`. Wilson la reproduce con el SHA del PR. Windows: **NOT RUN**.

## 9. Revisión independiente de #63 (`496db91`)

- [x] 9.1 Hallazgos corregidos en la rama, cada uno con su test visto fallar primero (`tests/unit/test_workspace_run_review.py`, 27 tests; tabla en design, «Revisión independiente de #63»):
  - 1: `git merge origin/develop` (`5cd89d8`), migración 018, deuda 20;
  - 2: `run.find_on_path` a mano sobre las entradas absolutas y el `PATHEXT` del arranque, sin `shutil.which`;
  - 3: `_key_across_the_cut` en `_kept_lines` (forma del revisor: BEGIN + cuerpo + ~25 KB + cuerpo + END; forma realista: 1,5 KB de ruido, clave de 3,2 KB, 4 KB más);
  - 4: «its process group was ended; a program that left the group is not tracked» en la línea del resultado, en `limits:`, `SECURITY.md` y el runbook;
  - 5: `st_ctime_ns` en `Program.identity`, Windows documentado;
  - 6: frase de `SECURITY.md` corregida y línea `files:`;
  - 7: espacios Zs y U+2800 rechazados y mostrados como `<U+XXXX>`;
  - 8: `run.box_nonce()` en el hash;
  - 9: `REFUSED_PROGRAMS` reducido a shells y elevaciones, declarado comodidad; `;` de `find -exec` aceptado;
  - 10: `x=/etc`, `@/etc/passwd`; el aviso se declara aproximado;
  - 11: cabecera sin rutas, `#approval-header` con `max-height: 50%` y desplazable; `test_the_full_screen_runs_with_its_buttons` sin depender de la ruta del checkout, a 80x32 con rutas de 300 y 900 caracteres y a 80x24 (fallaba en tres de los cuatro casos sobre `5cd89d8`); `test_a_window_too_small_for_the_proposal_says_so` pasa de 80x24 a 80x14;
  - 12: credenciales de HOME dichas en la caja, `SECURITY.md`, el runbook, la deuda 20 y SEC-17.
  - Tests ajustados: `env`/`setsid`/`nohup` ya no se rechazan; `command_hash` con `nonce`; el test estructural admite `matcher.py` (el proceso fijo de `workspace-search`, que llegó con `develop`).
- [x] 9.2 Mutantes nuevos, sobre `2e0a65a` con los 16 anteriores: `mutants: ALL KILLED`.

  | # | Mutación | Test que falla | Resultado |
  |---|---|---|---|
  | M17 | búsqueda con `shutil.which` | `test_workspace_run_review.py::test_the_lookup_never_uses_shutil_which`, `test_the_frozen_pathext_finds_a_windows_program_and_the_live_one_is_ignored` | KILLED (2) |
  | M18 | la carpeta actual antes del PATH | `test_workspace_run_review.py::test_the_lookup_never_uses_shutil_which` | KILLED |
  | M19 | una clave cortada sin enmascarar | `test_workspace_run_review.py::test_a_key_whose_middle_is_cut_shows_no_body_line_and_no_end` y 2 más | KILLED (3) |
  | M20 | identidad sin `ctime` | `test_workspace_run_review.py::test_a_program_rewritten_in_place_with_its_size_and_mtime_kept_does_not_run` | KILLED |
  | M21 | el mismo valor en cada caja | `test_workspace_run_review.py::test_an_approval_code_of_one_box_never_approves_another` | KILLED |

- [x] 9.3 Tras mergear #62 en `develop`: alinear la caja de ejecución con su nuevo orden (fichero y qué primero, contenido exacto, luego detalles). Hecho en el merge `ea75054`: `run_flow.header_lines` devuelve el `Notice` compartido (cabecera, detalles).

## 10. La orden en el bucle del agente (6.2, tras `agent-by-default`)

- [x] 10.1 `git merge origin/develop` (`ad49434`, `agent-by-default`): conflictos en el runbook (las dos secciones) y en la matriz (la línea de límites de SEC-16 de `develop`); la migración sigue siendo 018.
- [x] 10.2 Tabla de conducta del bucle:

  | | lectura | cambio de fichero | orden |
  |---|---|---|---|
  | mensaje normal | por regla (`auto_read`, argumentos acotados), sin caja | su diff en una caja, uno a uno | su caja de `/run`, una por plan |
  | `/agent` | igual (`--box` pide caja también para las lecturas) | igual | igual |
  | `/plan` | por regla, sin caja | no se ofrece: `tool_not_allowed` | no se ofrece: `tool_not_allowed` |

- [x] 10.3 Mutantes M22–M29 sobre una copia de `HEAD` (`scratchpad/mutants/mutate.py`):

  | # | Mutación | Test que falla | Resultado |
  |---|---|---|---|
  | M22 | la orden del bucle corre sin su caja concedida | `test_workspace_run_loop.py::test_a_rejected_run_goes_back_and_the_same_run_again_stops_without_a_box` y 2 más | KILLED (3) |
  | M23 | la vista sin escrituras (plan mode) con `run` (`server.WorkspaceServer`) | `test_workspace_run_loop.py::test_the_view_without_writes_never_has_run_even_when_asked` | KILLED |
  | M24 | sin límite de órdenes por bucle | `test_workspace_run_loop.py::test_a_loop_runs_at_most_five_commands` | KILLED |
  | M25 | con send off la caja dice que la salida se envía | `test_workspace_run_loop.py::test_with_send_off_the_person_sees_the_output_and_nothing_of_it_is_sent` (la retención en `run_step` es M9) | KILLED |
  | M26 | una orden rechazada en otra forma se pide otra vez | `test_workspace_run_loop.py::test_the_same_command_in_other_words_is_still_the_rejected_one` | KILLED |
  | M27 | el mismo paso rechazado llega a la ejecución | `test_workspace_run_loop.py::test_a_rejected_run_goes_back_and_the_same_run_again_stops_without_a_box` | KILLED |
  | M28 | dos órdenes en un plan | `test_workspace_run_loop.py::test_a_plan_mixing_kinds_or_two_commands_is_refused` | KILLED |
  | M29 | la salida vuelve con rutas absolutas | `test_workspace_run_loop.py::test_a_plain_message_reads_edits_runs_and_answers_with_the_output` | KILLED |

  - Recibo (2026-11-29): `mutants: ALL KILLED` sobre `a54c5ad`, las 29 (M9, M11 y M15 con sus objetivos movidos: la marca de retenido en `_step`, el rechazo de plan mode solo en `run_command`, el tope en `write_flow.RunGuard`).
  - Lo que una mutación sola no ve, por diseño en capas: dar `runs=True` a plan mode en la conversación sobrevive (la sesión y el servidor no dan `run` sin escrituras), y dar el escritor a plan mode también (su vista no tiene `run`: el plan da `tool_not_allowed` antes). M23 rompe la capa del servidor, la última.
- [x] 10.4 Tras mergear #62: la caja de la orden con la disposición nueva (contenido primero) y los estilos de `/output` (9.3). Merge `ea75054`.

## 11. Segunda revisión independiente de #63 (`157ae4c`)

- [x] 11.1 `git merge origin/develop` dos veces: `ea75054` (#62, `33cb882`: la caja con el contenido primero; `header_lines` devuelve el `Notice`) y `29c393c` (#61, `c3e288b`: `/remember` y la migración 019; listas `…, 17, 18, 19`; `test_018_applies_on_a_database_that_already_has_019`).
- [x] 11.2 Hallazgos corregidos, cada uno con su test visto fallar primero (`tests/unit/test_workspace_run_review2.py`, 58 tests; `tests/unit/test_approval_box_seen.py`, 28; tabla en design, «Segunda revisión independiente de #63»):
  - BLOQUEA-1: una región desplazable (`#approval-scroll`: cabecera, contenido, detalles) en la caja compartida; `SeenRows` anota las filas dibujadas; Approve y el código esperan a todas; `NO_ROOM` con menos de `MIN_AREA_ROWS = 3`. Matriz: orden, cambio, edición, deshacer, plan, envío y `/remember` a 80x24, 100x30, 120x40 y 40x10. `test_a_window_too_small_for_the_proposal_says_so` a 80x12 (la región tiene 2 filas; a 80x13, 3) con su docstring corregido; `test_the_full_screen_runs_with_its_buttons` y el test de la nota de 3000 bytes de `/remember` comprueban que cada línea de cabecera y detalles se dibujó. Los tests que pulsaban End leen la caja con `Tui.read_box` (Page Down).
  - ALTA-1 a/b/c/d: `denied_name_in_argv` (código nuevo en `RUN_CODES` y en el CHECK de la 018), `credential_lines` y `withheld_marker`, la línea `output:` con `READS_ANYTHING` (también con send off), y la documentación corregida (runbook 129 y 297, `agent-by-default/design.md` 89 y 211, `SECURITY.md`, deuda 20, SEC-17).
  - BAJA-1 a BAJA-7: la línea del plan con send off, la BEGIN parcial, `no_absolute_paths` solo con rutas reales, `RunGuard` por programa real, `written:`, `write_flow.finish_plan`, gramática y filas JSON.
- [x] 11.3 Mutantes M30–M37 sobre `6889aae` (`scratchpad/mutants/mutate2.py`): `mutants: ALL KILLED`.

  | # | Mutación | Test que falla | Resultado |
  |---|---|---|---|
  | M30 | Approve con solo llegar al final (sin filas) | `test_approval_box_seen.py` | KILLED (16) |
  | M31 | la cabecera no cuenta | `test_approval_box_seen.py` | KILLED |
  | M32 | una región diminuta cuenta como en pantalla | `test_approval_box_seen.py::test_a_tiny_window_fails_closed_and_says_why`, `test_shell_tui_buttons.py::test_a_window_too_small_for_the_proposal_says_so` | KILLED (8) |
  | M33 | una orden del modelo puede nombrar `.env` | `test_workspace_run_review2.py::test_a_model_command_naming_a_never_read_file_is_refused_before_any_box` y 1 más | KILLED (22) |
  | M34 | sin partir en `=`, `:`, `,` | `test_workspace_run_review2.py::test_a_model_command_naming_a_never_read_file_is_refused_before_any_box` | KILLED (3); sobrevivió en la primera pasada (`--env-file=.env` acaba en `.env`): se añadieron `--key=id_rsa`, `HEAD:.git/config` y `a,id_rsa` |
  | M35 | la salida con credenciales se envía | `test_workspace_run_review2.py::test_output_that_looks_like_a_credential_is_withheld_from_the_provider`, `test_workspace_run_step.py::test_an_output_with_a_credential_is_withheld_whole` | KILLED (9) |
  | M36 | la caja del modelo sin lo que una orden puede leer | `test_workspace_run_review2.py::test_the_box_of_a_model_run_says_it_can_read_what_the_harness_never_reads` | KILLED |
  | M37 | con send off la línea del plan promete la vuelta siguiente | `test_workspace_run_review2.py::test_with_send_off_the_plan_line_does_not_promise_the_next_turn` | KILLED |

- [x] 11.4 Demos: `scripts/demo_code_run.py` con el paso (6b-NO) (una orden del modelo con `.env` rechazada sin caja; una salida con credencial retenida); `demo_hardening.py` espera 17 filas SEC; todas las demos sin Edge terminan en `demo: PASS`.
- [ ] 11.5 Windows (NOT RUN): la región única y `SeenRows` en Windows Terminal y conhost; `denied_name_in_argv` con rutas `C:\…` reales; la retención con salida CRLF.

## 12. Tercera revisión independiente de #63 (merge sí; seguimiento en `bugfix/code-run-followup`)

- [x] 12.1 Rama `bugfix/code-run-followup` desde `origin/develop` = `edf1a4a` (#63 mergeado), PR contra `develop`.
- [x] 12.2 Hallazgos (los tests de la caja se vieron fallar contra el `tui.py` de `develop`; los demás se escribieron junto al arreglo y su control negativo son los mutantes de 12.4; `tests/unit/test_workspace_run_followup.py`, `tests/unit/test_approval_box_settled.py`, `tests/unit/test_workspace_runs_migration.py`; tabla en design, «Tercera revisión independiente de #63»):
  - MEDIA-1: nombres que lo parecen por subcadena (`password`, `passwd`, `secret`, `token`, `credential`, `apikey`, `api_key`…) y por palabra (`pw`, `pwd`, `pin`, `dsn`), `KEY` y `…_KEY`; URL con usuario y contraseña o con un token como usuario; `.netrc`; JSON y YAML; `Authorization`/`Bearer`; un token largo suelto o en una línea con asignación. En (a), una palabra con `*`, `?` o `[` se prueba con `fnmatch` contra un nombre de cada tipo que el harness nunca lee y se rechaza si **puede** nombrar uno (`*` solo también).
  - MEDIA-2: un acierto pide un nombre **y** un valor que lo parezcan (no vacío, `<…>`, `***`, `None`, un número de 1–3 cifras, un nombre de constante como `PASSWORD`, código como `self.token`; ni `==`, ni `fichero.py:` o `::`); solo las líneas que casan se cambian por `[withheld: looked like a credential]`; toda la salida con una clave privada o más de `WITHHOLD_ALL_LINES = 5` líneas así.
  - BAJA-1: `#approval-more` empieza con el texto que tendrá; una fila cuenta solo sobre una disposición asentada (`layout_settled`), y cada disposición nueva vuelve a dibujar las partes; tests del salto y de crecer, encoger y encoger-crecer.
  - BAJA-2: la persona lee `withheld from <proveedor>: N lines of it, because it looked like a credential (N lines); you see all of it here`, y la línea del plan dice `without the withheld lines (above)` o `its output does not (withheld, above)`.
  - BAJA-3: rutas en URL `file://` y tras `-`/`-X` de una opción; http(s) y órdenes con barra intactas.
  - BAJA-4: filas `argv[n]` con `ensure_ascii=True`.
  - BAJA-5: `SECURITY.md`, runbook y deuda 20 con las vías más probables que no se ven y la retención de más.
  - BAJA-6: migración `020_workspace_runs_codes.sql` que reconstruye `workspace_runs` con el CHECK de la 018 mergeada; tres bases (nueva, en 016, con una 018 anterior) terminan con el mismo esquema y guardan `denied_name_in_argv`; las filas se conservan.
- [x] 12.3 Tabla de la heurística (`tests/credential_table.py`, una fila por test parametrizado):

| debe | caso | línea (valores sintéticos como `<…>`, `@` escrito `[at]`) |
|---|---|---|
| retener | PGPASSWORD (no `_` to split at) | `PGPASSWORD=<valor>` |
| retener | MYSQL_PWD | `MYSQL_PWD=<valor>` |
| retener | ADMIN_PW | `ADMIN_PW=<valor>` |
| retener | a bare KEY | `KEY=<valor>` |
| retener | a PIN of four digits | `PIN=4821` |
| retener | a DSN with a key as its user | `SENTRY_DSN=https://<hex32>[at]o0.ingest.example.test/1` |
| retener | a .netrc line | `machine api.example.test login demo password <valor>` |
| retener | a .netrc password line | `password <valor>` |
| retener | a lone hex token | `<hex48>` |
| retener | JSON | `"password": "<valor>"` |
| retener | YAML | `password: <valor>` |
| retener | YAML, quoted | `api_key: '<valor>'` |
| retener | an Authorization header | `Authorization: Bearer <token>` |
| retener | a URL with a token as its user | `fetch https://<hex32>[at]o0.example.test/1` |
| retener | a URL with a user and password | `postgres://app:<valor>[at]db.example.test/a` |
| retener | an env line with export | `export API_TOKEN=<valor>` |
| retener | an AWS secret key | `AWS_SECRET_ACCESS_KEY=<b64:40>` |
| retener | a camelCase key in JSON | `"apiKey": "<valor>"` |
| retener | an option with a value | `--password=<valor>` |
| retener | a long token on an assigned line | `session=<b64>` |
| dejar pasar | a pytest node id | `tests/test_auth.py::test_password_reset PASSED` |
| dejar pasar | a pytest failure | `FAILED tests/test_auth.py::test_token_refresh - assert 401 == 200` |
| dejar pasar | a linter's place | `app/auth.py:3:1: F401 'os' imported but unused` |
| dejar pasar | an assertion | `E       assert token == expected` |
| dejar pasar | a diff line with a small number | `+TOKEN_EXPIRED = 3` |
| dejar pasar | a help text | `  --password=PASSWORD   the password to use` |
| dejar pasar | a help text's constant | `  --api-key=API_KEY      the key to send` |
| dejar pasar | an env limit | `MAX_TOKENS=3` |
| dejar pasar | a yarn lock digest | `  integrity sha512-<b64×2>` |
| dejar pasar | a package-lock digest | `"integrity": "sha512-<b64×2>",` |
| dejar pasar | a git object id | `910a87597dd0de73928a38e0647fd238f3657b41` |
| dejar pasar | a commit line | `commit 910a87597dd0de73928a38e0647fd238f3657b41` |
| dejar pasar | a test summary | `1 passed in 0.01s` |
| dejar pasar | code reading a password | `password = getpass.getpass()` |
| dejar pasar | code copying a token | `token = self.token` |
| dejar pasar | prose | `Basic authentication required for this endpoint` |
| dejar pasar | a dictionary key | `key: app.name` |
| dejar pasar | a sort key | `sort_key = 3` |
| dejar pasar | plain URLs | `see https://example.test/docs and git[at]example.test:org/r.git` |
| dejar pasar | an ssh URL with a short user | `ssh://git[at]example.test/repo` |
| dejar pasar | a token count | `tokens: 1234 prompt, 56 completion` |
| dejar pasar | an empty value | `PASSWORD=` |
| dejar pasar | a placeholder | `API_TOKEN=<your token here>` |
| dejar pasar | a masked value | `password: ***` |

- [x] 12.4 Mutantes M38–M53 sobre `cba4dff` (`scratchpad/mutants/mutate3.py`): 15 muertos, 1 equivalente.

  | # | Mutación | Resultado |
  |---|---|---|
  | M38 | nombres solo como palabras enteras (`PGPASSWORD`) | KILLED |
  | M39 | sin `pw`/`pwd`/`pin`/`dsn` | KILLED |
  | M40 | sin la regla de `KEY` | KILLED |
  | M41 | sin usuario en la URL | KILLED |
  | M42 | sin `.netrc` | KILLED |
  | M43 | sin token suelto | KILLED |
  | M44 | sin patrones en (a) | KILLED |
  | M45 | un nombre de constante cuenta como valor | KILLED |
  | M46 | `fichero.py:` como asignación | KILLED |
  | M47 | un número pequeño como secreto | KILLED |
  | M48 | un `sha512-…` como token | KILLED |
  | M49 | toda la salida por una línea | KILLED |
  | M50 | una clave privada solo retiene su línea | KILLED |
  | M51 | filas contadas sin disposición asentada | KILLED |
  | M52 | la línea bajo la región empieza vacía | KILLED (sobrevivió una pasada: el test medía después del primer marco; ahora mide en `_shown`) |
  | M53 | una disposición nueva no vuelve a dibujar las partes | SOBREVIVE, equivalente con Textual 8.2.8: `_watch_scroll` actualiza la línea bajo la región en cada vistazo y eso repinta la región; el `refresh()` se queda como defensa si eso cambia |

- [x] 12.5 Demo: `scripts/demo_code_run.py` (6b-NO) con una salida que debe retenerse (`PGPASSWORD=…` entre dos líneas normales: solo esa línea) y otra que debe pasar (un informe de pytest con `test_password_reset` y `assert token == expected`).
- [ ] 12.6 Windows (NOT RUN): la disposición asentada en Windows Terminal y conhost; `file:///C:/…` real.


## 13. Revisión independiente de #65 sobre `c73b3ed` (merge no; arreglos en la misma rama)

- [x] 13.1 Tests primero: las filas nuevas de `tests/credential_table.py` y los tests nuevos de `tests/unit/test_workspace_run_followup.py` se escribieron antes del arreglo y se vieron fallar (22 fallos sobre `c73b3ed`: las 15 filas de credenciales, la salida de `grep --color` por la orden entera, `find -regex`, las cuatro formas de `file:` y `--out/…`). Dos se vieron pasar ya antes del arreglo y se sostienen por sus mutantes: la fila de `pytest --color` (su nombre va tras un espacio) y la cabecera de una clave sin enmascarar (BAJA-6: muere con M68). Un caso de «no se rechaza» (`find -regex '.*\.py'`) se cambió a `src/.+[.]py`: el original ya se rechazaba antes, porque la barra invertida parte la palabra como una ruta de Windows y `.*` sola puede ser `.env` (rechazo de más, conservador, documentado en la deuda 20).
- [x] 13.2 Arreglos:
  - ALTA-1: `credential_line` quita las secuencias CSI y OSC, en crudo y en su forma visible `<U+001B>[…`, antes de mirar la línea; con `grep -n`, el `fichero:N:` del principio no impide reconocer una línea de `.env`.
  - MEDIA-2: en `Authorization: <esquema> <token>` se mira el token (como texto literal), no el esquema; sin esquema conocido, la primera palabra como antes.
  - MEDIA-3: cookies (`Set-Cookie:`, `Cookie:`, sin contar los atributos), `--opción valor` con espacio (no `--token-file`, `--password-stdin` ni un valor `PASSWORD`), `-pvalor` solo tras un cliente de MySQL (no `gcc -pthread`), un valor de solo letras de 6 o más tras un nombre de contraseña (no las palabras de estado como `incorrect`), los nombres que acaban en `pass` (no `bypass`, `compass`…) y `cred`/`creds`.
  - BAJA-4: una palabra con `+`, `{` o un `.` antes de una repetición se prueba como expresión regular contra los nombres de muestra (`find -regex '.+/.+nv'` se rechaza; una que no compila no).
  - BAJA-5: `file:/…`, `file:C:/…` y `file://host/…` (el host también se oculta) y una ruta pegada a una opción larga (`--out/srv/x`).
  - BAJA-6: test de una cabecera `BEGIN … PRIVATE KEY` sin enmascarar, que retiene toda la salida.
- [x] 13.3 Solo documentado (deuda 20 y `SECURITY.md`), sin arreglo: el valor en la línea siguiente a su nombre (YAML, JSON partido), XML `<password>…</password>`, líneas de `.pgpass`, `-p` pegado tras otro programa (`sshpass`), una contraseña que es una palabra de estado y una expresión regular que solo nombra el fichero tras una barra invertida.
- [x] 13.4 Mutantes M54–M71 (`scratchpad/mutants/mutate4.py`) sobre `aa18944`: 18 muertos. En la primera pasada, sobre `8674478`, sobrevivieron dos: M58 (los atributos de una cookie cuentan como valor) y M66 (`bypass` cuenta como `…pass`), porque ninguna fila «debe pasar» los ejercía; se añadieron `Set-Cookie: lang=en; Max-Age=86400; Path=/` y `bypass_list: proxy-1.example.test` y M58 se apuntó al test de las líneas normales. M55 (sin la rama de `Authorization`) y M68 (sin `"PRIVATE KEY" in text`) muertos: los dos supervivientes que señaló la revisión. Las filas nuevas de la tabla están en `tests/credential_table.py` (la tabla de 12.3 no se regeneró).
  - M54 colores sin quitar · M55 sin `Authorization` · M56 `Authorization` mira el esquema · M57 sin cookies · M58 atributos de cookie · M59 sin `--opción valor` · M60 `--token-file` cuenta · M61 sin `mysql -p` · M62 `-p` tras cualquier programa · M63 sin valor de solo letras · M64 palabras de estado · M65 sin `…PASS` · M66 `bypass` · M67 sin `creds` · M68 cabecera de clave sin enmascarar · M69 sin `find -regex` · M70 `file:` solo con `//` · M71 sin ruta pegada a `--opción`.
- [ ] 13.5 Windows (NOT RUN): `file:C:/…` y `file://host/…` reales; los colores de una consola de Windows.

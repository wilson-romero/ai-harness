# Tasks

Estado: **primer corte implementado** en `feature/code-run` (2026-11-29): `/run` completo en la conversación y la costura del bucle (`run_step`) sin conectar a `loop_flow`. Las decisiones están en `design.md` (D1–D14 y «Decisiones del dueño tomadas por defecto»). Reemplaza el plan del 2026-11-27 (bloques de código de la respuesta). Cada test nuevo se vio fallar antes de escribir su código.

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
- [x] 4.2 Migración `017_workspace_runs.sql` y listas de migraciones de los tests.
  - Oráculo: `tests/unit/test_storage.py`, `tests/security/test_sql_values.py` y los tests de orden de migraciones (`test_workspace_audit.py`, `test_workspace_write_audit.py`, `test_shell_agent.py`, `test_response_mode.py`).

## 5. La orden `/run` en la conversación

- [x] 5.1 `CommandSpec("run")` solo con nombre completo, `_cmd_run` con el entorno del arranque y la caja de los botones, `_plan_busy` durante la ejecución, `run_flow` importado solo al usarse.
  - Oráculo: `tests/unit/test_workspace_run_shell.py` (caja y salida, rechazo, no interactivo, opciones, opción mala, sin carpeta, PATH del arranque, `/ru` y `/r`, respuesta que dice `/run`, salida que dice `/run` o `approve`, `run` fuera de `TOOLS`, plan con `workspace.run` → `tool_not_allowed`, Ctrl+C termina el árbol, pantalla completa con botones) y `tests/security/test_mcp_structure.py::test_the_cli_does_not_import_the_sdk_for_other_commands`.
  - Control negativo: con la importación arriba, el test del SDK falló en la batería completa (2026-11-29).

## 6. El bucle del agente (D11)

- [x] 6.1 `harness/workspace/run_step.py`: `RUN_ENTRY`, `RunBudget`, `StepContext`, `run_step` y `run_flow.refuse_run`.
  - Oráculo: `tests/unit/test_workspace_run_step.py` (entrada válida y fuera de `TOOLS`, misma caja con su origen, salida redactada al proveedor, send off retiene, sin aprobación no corre, modo plan sin caja, límite del bucle, argumentos que no son lista).
  - Control negativo: mutantes M9, M11 y M15.
- [ ] 6.2 Conectar en `loop_flow` cuando `agent-by-default` esté en `develop`: `RUN_ENTRY` en la vista del bucle, un paso `workspace.run` de un turno aprobado despachado a `run_step` con el `StepContext` de la conversación, y el presupuesto por bucle.
  - Se ve hecho: un test de conversación donde el bucle propone `python check.py`, la caja se aprueba y el siguiente turno del Mock recibe la salida; y con `send off`, no la recibe. **Corte siguiente.**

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
- [x] 7.4 Documentación: `SECURITY.md` («Ejecutar órdenes en la carpeta de trabajo»), `docs/security/sec-matrix.md` (SEC-17 y sus mutaciones), `docs/security/sec-states.json`, `scripts/check_sec_matrix.py` (17 filas), `docs/security/known-debt.md` (19), runbook `docs/runbook/workspace-tools.md` («Ejecutar una orden (code-run)»).
  - Oráculo: `uv run python scripts/check_sec_matrix.py` dice PASS con 17 filas; `scripts/check_public_safety.py` PASS.
- [x] 7.5 `openspec validate --all --strict`.
- [x] 7.6 Puerta rápida sin Edge (`verify-fast.sh`) en el árbol limpio del último commit: `verify-fast (no Edge): PASS on <sha>` (el SHA está en el PR).
- [ ] 7.7 Windows en el PC de pruebas: `uv run pytest tests/unit/test_workspace_run*.py tests/security/test_workspace_run_structure.py` y `uv run python scripts/demo_code_run.py`. **NOT RUN** (lista en design, «Windows»).

## 8. Demo del corte

- [x] 8.1 `uv run python scripts/demo_code_run.py` (Mock, carpeta y datos temporales, órdenes sintéticas sin red): `/run` de un check que falla (exit 1) → `/plan` edita `calc.py` tras su caja → `/run` otra vez (exit 0) → los NO (rechazo, tubería, `--cwd ..`, `/ru`, respuesta del modelo que dice `/run`, terminal no interactivo) → plazo de 2 s con un hijo que se termina → la costura del bucle con send off → la auditoría sin argumentos ni salida.
  - Estado: **PASS** en macOS arm64 (2026-11-29); la última línea es `demo: PASS`. Wilson la reproduce con el SHA del PR. Windows: **NOT RUN**.

## 1. Medir antes de diseñar

- [x] 1.1 Medir sobre `origin/develop` = `82f23e8` (2026-11-29, macOS) qué hace hoy un mensaje, `/agent` sin variable, `/agent` con una escritura y `/plan`. Terminado cuando `proposal.md` («Why») cita cada medida con su fichero o su test.
- [x] 1.2 Medir el coste de la primera vuelta: `loop_instructions` con las dos lecturas de la carpeta (2 342 caracteres) y `plan_instructions` con las cuatro herramientas (3 169). Terminado cuando las dos cifras están en `proposal.md` y en design D7.
- [x] 1.3 Comprobar que `/undo` ya ve los planes del bucle (`undo_flow.last_write` une por `plan_runs.session_id`) y que los motivos de parada del bucle ya existen en la migración 013. Terminado cuando design («Context») lo dice y no hay migración nueva.

## 2. Tests que fallan primero

- [x] 2.1 Escribir `tests/unit/test_agent_default.py` (25 tests: el mensaje es el agente, conversación sin herramientas, agente apagado, lista ilegible, alias, modo plan, rechazo, repetido, sin respuesta ×3, caducada, no interactiva, Ctrl+C, regla de lecturas, `mixed_plan`, tope, envío apagado, inyección ×2, `/undo`, textos). Oráculo: los envíos del Mock, los bytes de la carpeta sintética, la pantalla y las filas de `loop_runs`, `loop_turns`, `plan_runs`, `workspace_writes` y `workspace_undos`. Terminado cuando, copiados sobre un árbol de `82f23e8` (`git archive`, sin stash), **23 fallan y 2 pasan**: los dos controles que no cambian (`test_with_no_tool_a_plain_message_is_plain_chat`, `test_after_workspace_off_a_plain_message_is_plain_chat`).

## 3. Implementación

- [x] 3.1 `loop.loop_settings`: sin definir o en blanco, todos los proveedores (`providers = None`); `none`, ninguno. Terminado cuando `tests/unit/test_mcp_loop.py::test_the_settings_default_to_five_turns_and_every_provider` y `test_none_turns_the_agent_off_for_every_provider` pasan.
- [x] 3.2 `conversation._question` corre el bucle con escrituras cuando el agente puede correr (D1); `_agent` decide y degrada a conversación (sin herramienta, proveedor fuera, lista ilegible con aviso). Terminado cuando los tests de D1 de 2.1 pasan.
- [x] 3.3 `/plan` en modo plan (`PlanSetting.plan_mode`, `PLAN_MODE_INTRO`, vista sin escrituras, sin escritor) y, con el agente apagado, la pregunta única de antes. Terminado cuando `test_plan_mode_reads_and_answers_and_writes_nothing` y `tests/unit/test_shell_agent.py::test_with_the_agent_off_plan_still_sends_nothing_back` pasan.
- [x] 3.4 `/agent` como alias (D8): `--box`, rechazo donde el agente no corre, historial `/agent PREGUNTA`. Terminado cuando `test_agent_is_an_alias_of_a_plain_message` pasa.
- [x] 3.5 Dentro del bucle, un plan de escrituras va a `run_write_plan`; `plan_flow.approve_and_run` solo lo rechaza sin escritor (`writes_not_offered`); `loop.write_state` y `results_block` dicen al modelo qué pasó; `WRITE_RULE` en cada vuelta con escrituras. Terminado cuando `tests/unit/test_workspace_write_shell.py::test_agent_reads_then_edits_after_its_box_and_tells_the_model` pasa.
- [x] 3.6 Topes de D5 en `loop_flow._check_writes` y `_written` (`MAX_LOOP_WRITES = 10`, repetido, sin respuesta) y Ctrl+C en una caja como `interrupted` en `write_flow`. Terminado cuando los tests de D5 de 2.1 pasan.
- [x] 3.7 Textos de D4: arranque, `/help`, autocompletado, línea de la carpeta, cabecera con el agente apagado, `/undo` («the agent»), la nota de resultados una vez por sesión. Terminado cuando `test_the_start_help_and_completion_say_type_what_you_want_and_plan_only_plans` y `tests/unit/test_workspace_write_shell.py::test_the_launch_folder_says_changes_always_ask` pasan.

## 4. Tests y demos que cambian

- [x] 4.1 Los tests de escrituras por `/plan` pasan a mensajes normales (`test_workspace_write_shell.py`, `test_workspace_undo*.py`, `test_workspace_write_tui.py`, este último con los botones de la pantalla completa); los de «`/agent` no escribe» pasan a «el agente escribe tras su caja» y «el modo plan no escribe»; los de la pregunta única de `/plan` (`test_shell_plan.py`, `test_mcp_auto_read.py`, `test_mcp_plan_run.py`, `test_shell_tui_plan.py`, parte de `test_workspace_shell.py` y `test_workspace_launch.py`) corren con `HARNESS_LOOP_PROVIDERS=none`. Oráculo: `uv run pytest -m "not edge and not copilot"`. Terminado cuando da 0 fallos.
- [x] 4.2 Las demos `demo_code_mode.py`, `demo_code_mode_loop.py`, `demo_workspace.py`, `demo_workspace_write.py` y `demo_workspace_undo.py` siguen el comportamiento nuevo. Terminado cuando cada una termina en `demo: PASS`.

## 5. Controles negativos

- [x] 5.1 Mutaciones a mano, una a una, con sus tests (oráculo: el código de salida de pytest; el fichero se restaura con `git checkout` tras cada una), 2026-11-29:

  | Mutante | Fichero | Tests | Resultado |
  |---|---|---|---|
  | M1 una caja sin respuesta no para el bucle | `loop_flow.py` | `test_a_box_not_answered_writes_nothing_and_stops_the_loop` | muerto (3 fallan) |
  | M2 un cambio rechazado se vuelve a pedir | `loop_flow.py` | `test_a_rejected_change_is_never_asked_again_in_the_loop` | muerto |
  | M3 sin tope de cambios | `loop_flow.py` | `test_a_loop_asks_at_most_its_bound_of_changes` | muerto |
  | M4 el modo plan recibe escritor | `conversation.py` | `test_plan_mode_reads_and_answers_and_writes_nothing`, `test_plan_mode_cannot_write_even_when_the_model_asks` | **sobrevive**: la vista sin escrituras lo para (`tool_not_allowed`); es la primera de dos capas |
  | M4b la vista del modo plan ofrece escrituras | `conversation.py` | los mismos | muerto (2 fallan) |
  | M5 sin rechazo de escrituras sin escritor | `plan_flow.py` | `test_a_plan_of_writes_without_a_writer_is_refused` | muerto |
  | M6 el desenlace no vuelve al modelo | `loop.py` | `test_a_plain_message_reads_proposes_an_edit_asks_its_box_and_answers`, `test_a_rejected_change_goes_back_and_the_model_answers` | muerto (2 fallan) |
  | M7 sin variable, ningún proveedor | `loop.py` | `test_a_plain_message_reads_proposes_an_edit_asks_its_box_and_answers` | muerto |
  | M8 Ctrl+C en una caja no para el bucle | `write_flow.py` | `test_ctrl_c_at_a_box_writes_nothing_and_stops_the_loop` | muerto |
  | M9 un mensaje es siempre conversación | `conversation.py` | `test_a_plain_message_reads_proposes_an_edit_asks_its_box_and_answers` | muerto |

  Terminado cuando la tabla está aquí y en la fila SEC-16 de `docs/security/sec-matrix.md`.

## 6. Documentación

- [x] 6.1 Runbook `docs/runbook/workspace-tools.md`: sección «El agente por defecto» (tabla por situación, qué mirar, demo) y las líneas de la carpeta, `/plan` y `/undo` al día. Terminado cuando no queda «`/agent` no escribe» ni «`/plan` escribe».
- [x] 6.2 `docs/security/sec-matrix.md`: SEC-16 (propiedad, requisitos y tests nuevos y renombrados, controles) y SEC-03 (inyección). Oráculo: `uv run python scripts/check_sec_matrix.py`. Terminado cuando da `PASS`.
- [x] 6.3 `SECURITY.md`, `README.md`, el plan por hitos (2.2 y 3.5) y una nota de «sustituida en parte» en `workspace-write` D6 y `code-mode` A3-1. Terminado cuando cada fichero nombra `agent-by-default`.
- [x] 6.4 `openspec validate --all --strict`. Terminado cuando da 0 errores. Los deltas MODIFIED de `code-mode` y `workspace-undo` dan un aviso informativo: esos changes no están archivados, así que este se archiva después de ellos.

## 7. Fusión y puerta

- [ ] 7.1 `feature/workspace-search` ya está fundida (9.4). Cuando aterrice `feature/loop-prompt-economy` (PR #62) en `develop`, fundir `develop` aquí y volver a pasar 4.1 y 8.1. Terminado cuando la puerta da `PASS` sobre el commit de la fusión.
- [ ] 7.2 Windows: `uv run pytest tests/unit/test_agent_default.py -rs` y `uv run python scripts/demo_agent_default.py` en el PC de pruebas. Hasta entonces, **NOT RUN**.
- [x] 7.3 Puerta rápida sin Edge (`verify-fast.sh`) con el árbol limpio sobre el commit final. Oráculo: la línea `verify-fast (no Edge): PASS on <sha>`.

## 8. Demo

- [x] 8.1 `uv run python scripts/demo_agent_default.py` (Mock, carpeta sintética temporal, sin variables): un mensaje lee, propone una edición, su caja la aprueba, el modelo lo sabe y responde; el camino rechazado (no se escribe, el modelo lo sabe; repetido, no se pregunta y el bucle para); `/plan` lee, responde con lo que haría y no escribe; la auditoría sin rutas ni texto. Terminado cuando imprime `demo: PASS`.

## 9. Revisión independiente de #60 (sobre `a99befc`, 2026-11-29)

- [x] 9.1 Tests que fallan primero, copiados sobre `1f645c0` (`git archive`, sin stash): **12 fallan** (`test_the_same_change_worded_otherwise_is_not_asked_again`, `test_the_third_rejection_in_a_loop_stops_it`, `test_undo_passes_over_a_created_file_and_undoes_the_edit_before_it`, `test_undo_with_only_created_files_refuses_and_names_them`, `test_no_absolute_path_reaches_the_provider_on_an_error` ×2, `test_a_variable_set_but_blank_turns_the_agent_off_and_says_so`, el de los textos, `test_mcp_loop.py::test_a_variable_set_but_blank_allows_no_provider` ×3 y `test_shell_agent.py::test_without_consent_nothing_leaves_the_machine` con la variable en blanco). `test_plan_mode_is_given_no_writer_and_a_message_is` pasa ya: es el test de cableado (R5), que mata un mutante, no un cambio de comportamiento. Terminado cuando todos pasan sobre el commit del arreglo.
- [x] 9.2 Mutantes, uno a uno, restaurados con `git checkout` (oráculo: el código de salida de pytest):

  | Mutante | Fichero | Resultado |
  |---|---|---|
  | M4 el modo plan recibe escritor | `conversation.py` | muerto (por `test_plan_mode_is_given_no_writer_and_a_message_is`; antes sobrevivía) |
  | M10 la memoria de rechazos nunca bloquea | `write_flow.py` | muerto |
  | M11 sin tope de rechazos | `loop_flow.py` | muerto |
  | M12 `/undo` no pasa por encima de las creaciones | `undo_flow.py` | muerto |
  | M13 el texto crudo del `OSError` otra vez | `write.py` | muerto (por la línea `(PermissionError, errno 13)`; sin ella sobrevivía, porque la segunda capa borra la ruta) |
  | M14 `write_state` deja las rutas absolutas | `loop.py` | muerto |
  | M15 en blanco es todos | `loop.py` | muerto |

  Terminado cuando la tabla está aquí.
- [x] 9.3 Spec, design (R1 a R6), `SECURITY.md`, la matriz SEC, el runbook y el README dicen lo que hace el código. Oráculo: `openspec validate --all --strict` y `check_sec_matrix.py`. Terminado cuando los dos pasan.
- [x] 9.4 Fundir `origin/develop` (`6d6501e`, `workspace-search` con la migración 016) con un commit de fusión. Terminado cuando la puerta pasa sobre el commit final.

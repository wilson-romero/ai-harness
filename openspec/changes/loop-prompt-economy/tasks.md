# Tasks

Rama `feature/loop-prompt-economy` desde `origin/develop` = `82f23e8`. Mock y servidor sintético en `tmp_path`; nunca Copilot real ni Edge. Las cifras son de macOS, del 2026-11-29.

**Sobre TDD, dicho en claro.** Parte del código (D1, D3, D5) se escribió antes que sus tests. El control negativo es el grupo 6: cada regla de invalidación y cada invariante de la caja tienen un mutante que la rompe, y algún test lo detecta.

## 1. Medir antes

- [x] 1.1 Caracteres por envío de la demo del bucle en `82f23e8`. **Oráculo:** script de medida fuera del repo, que corre el paso b de `scripts/demo_code_mode_loop.py` (`THREE`: dos planes por regla y la respuesta). **Recibo:** `[2186, 2341, 2338]`, 6 865 en total. 1 215 caracteres de cada envío 2 y 3 son reglas, ejemplo y catálogo.
- [x] 1.2 Grep de `openspec/specs/` antes de declarar que no se modifica ninguna capacidad. **Recibo:** `proposal.md`, «Qué NO entra»: 5 ficheros, ninguno del bucle ni de la caja.

## 2. Deltas en el bucle (D1, D2)

- [x] 2.1 `plan_prompt.loop_reminder(nonce, anchor=)` y `loop.results_turn(..., anchor=)`. Rechazan un nonce mal formado y un ancla que no sea anterior. **Hecho cuando:** `test_a_delta_turn_is_the_results_and_the_short_contract_with_the_new_nonce` y `test_the_reminder_takes_a_nonce_and_an_earlier_turn` pasan. La parte de datos es idéntica byte a byte; solo cambia la cola.
- [x] 2.2 `loop_flow.rules_needed`, con los 8 motivos en su orden. **Oráculo:** `test_each_doubt_sends_the_rules_whole` (8 casos parametrizados) y `test_only_the_same_conversation_catalogue_mode_and_an_active_session_allow_a_delta`.
- [x] 2.3 El ancla del bucle: la toma la vuelta enviada entera, cuando llega su respuesta; el Mock y Copilot Web declaran `keeps_conversation = True`. **Oráculo** (`tests/unit/test_loop_prompt_economy.py`): con el Mock, deltas y los planes corren; ref ligada; `no_conversation`; `provider_forgets`; corrección y ancla en la vuelta 2; `catalogue_changed` (la lista se edita durante la vuelta 2); la vuelta que reenvió el catálogo nuevo pasa a ser el ancla; `mode_changed`; `conversation_changed`. Más un nonce de la vuelta anterior, rechazado en una vuelta delta.
- [x] 2.4 Medir después. **Recibo:** la demo, paso b, imprime `chars per send: [2186, 1126, 1123], total 4435`.

  | | envío 1 | envío 2 | envío 3 | total |
  |---|---|---|---|---|
  | antes (`82f23e8`) | 2 186 | 2 341 | 2 338 | 6 865 |
  | después | 2 186 | 1 126 | 1 123 | 4 435 |
  | ahorro | 0 | −52 % | −52 % | −35 % |

  Copilot real queda **NOT RUN**: no hay cifra de segundos.

## 3. La pantalla (D3, D4, D6)

- [x] 3.1 Clases de texto (`sent`, `plan`, `result`, `instructions`), `PlanView.detail`, `show_reply` y `plan_summary`. **Oráculo:** `test_the_summary_of_a_plan_is_its_tools_and_one_argument_each`, y `/plan` en `concise` pliega su respuesta.
- [x] 3.2 `/detail N`: el texto exacto y sus mensajes de error. **Oráculo:** `test_shell_agent._sent_shown` compara lo mostrado con `provider.prompts` fila a fila. Los mensajes, en el test de `/detail` de `test_loop_prompt_economy.py`.
- [x] 3.3 `harness/shell/output.py`, `/output`, `/status` y la migración 017 (`sessions.output_style`). **Oráculo:** los tests de `/output` (mostrar, cambiar, `/status`, un estilo inválido, la columna en la base de datos y el defecto por `HARNESS_OUTPUT`). También la tabla `SHOWN` y la ayuda con el autocompletado.
- [x] 3.4 Invariante: el estilo no cambia lo enviado ni lo registrado. **Oráculo:** el test de los tres estilos, que compara los prompts sin nonces, `loop_turns`, `loop_runs`, la auditoría y las llamadas MCP.
- [x] 3.5 Invariante: lo que dice NO se muestra siempre. **Oráculo:** el test de rechazos en cada estilo y `test_a_step_that_failed_shows_its_text_whole_even_in_concise`. Este último salió de la demo de `workspace`: un `.env` rechazado quedaba en una línea.
- [x] 3.6 Pantalla completa: un bloque `detail` plegado que se abre con una tecla. En `concise` solo hay líneas; en `explain`, nada plegado. **Oráculo:** `test_each_style_on_the_full_screen`. El título «reply» no se pone a un texto que no es la respuesta (`forget_label`).

## 4. La caja de un cambio de fichero (D5)

- [x] 4.1 `write_flow.Notice` (cabeza, detalles y detalles explicados), compartido con `/undo` y la CLI. **Oráculo:** `test_the_box_shows_the_file_its_change_and_the_warning_first_then_the_diff_then_details`. Comprueba el orden y que el hash mostrado es el de `workspace_writes`.
- [x] 4.2 El hash no cambia: el dominio sigue siendo `ai-harness/workspace-change/v1` y las filas son el diff en los dos modos de detalle. **Oráculo:** `test_the_hash_domain_is_unchanged_and_binds_the_diff_not_the_layout`.
- [x] 4.3 En los tres estilos: aviso, diff exacto, `<U+0009>` y `<U+202E>` escapados, y lo escrito. **Oráculo:** `test_in_every_style_the_box_keeps_its_warning_its_exact_diff_and_escapes`.
- [x] 4.4 La caja de la pantalla completa. Los detalles van en `#approval-details`, debajo del contenido. Approve espera al final del diff, y la clave de lo visto es el contenido. **Oráculo:** `test_the_full_screen_box_puts_the_details_below_and_approve_still_waits_for_the_end`.
- [x] 4.5 La caducidad sigue: `test_a_box_answered_after_it_expired_writes_nothing` y `…_undoes_nothing`, sin cambios y en verde.

## 5. Tests existentes, demos y documentos

- [x] 5.1 Tests que leían resultados enteros. Ahora fijan `HARNESS_OUTPUT=normal` o `explain` con un comentario: `test_shell_plan`, `test_workspace_shell`, `test_workspace_launch` y `test_shell_tui_plan`. `test_shell_agent` lee lo enviado con `/detail`. Las listas de migraciones ganan la 017, y las bases «de antes» la excluyen.
- [x] 5.2 Demos. `demo_code_mode_loop.py` gana el paso b medido y el paso j con los tres estilos. `demo_code_mode.py` usa `/detail`; `demo_workspace.py` usa `/output normal` y `/output explain`. **Recibo:** las 14 demos con Mock terminan en `demo: PASS`. `demo_copilot_provider.py` no se corre: abre Edge.
- [x] 5.3 Runbook (`harness-funcional.md` Nivel 5; `workspace-tools.md`, la caja), el plan por hitos (V2.7, V3.9), la matriz SEC (SEC-16: un requisito y cuatro tests) y el docstring de `loop.py`. **Oráculo:** `scripts/check_sec_matrix.py` → `sec-matrix: PASS (16 rows, 335 tests)`.
- [x] 5.4 Sin código condicionado por plataforma. **Oráculo:** `tests/unit/test_portability.py`, en la tanda rápida.
- [x] 5.5 `scripts/check_public_safety.py` → `PASS`; `openspec validate --all --strict --no-interactive` → todo válido.

## 6. Control negativo: mutantes

- [x] 6.1 Script fuera del repo. Aplica 16 mutantes, uno cada vez, y corre `tests/unit/test_loop_prompt_economy*.py`. **Recibo:** `mutants: 16/16 killed`.
  - M1–M8: cada motivo de `rules_needed` anulado.
  - M9: `keeps_conversation` leído como verdadero.
  - M10: el ancla sin la ref que ligó la respuesta.
  - M11: el ancla que conserva el catálogo viejo. Sobrevivía hasta añadir `test_the_turn_that_resent_a_new_catalogue_is_the_anchor_after_it`.
  - M12: el aviso fuera de la cabeza.
  - M13: `explain` cambiando las filas.
  - M14: detalles sin el hash.
  - M15: un paso fallido en una línea.
  - M16: `explain` que oculta.
  - El mutante «el ancla antes de la respuesta» resultó **equivalente**: `_anchored` solo se llama para la vuelta que se acaba de componer. Se cambió por M10.

## 7. Demo del corte

- [x] 7.1 **PASS** en macOS, sobre el commit final de la rama; el SHA lo da la puerta en la descripción del PR. Wilson lo reproduce con `uv run python scripts/demo_code_mode_loop.py`. **Evidencia:** termina en `demo: PASS` e imprime `chars per send: [2186, 1126, 1123], total 4435`. La puerta `verify-fast (no Edge)` debe decir PASS. Windows: **NOT RUN**. Copilot real: **NOT RUN**, porque el presupuesto de envíos es del dueño.

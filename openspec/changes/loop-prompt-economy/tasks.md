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

## 8. Revisión independiente de #62 (sobre `aa3b065`)

- [x] 8.1 **Migración (hallazgo 1).** `git merge origin/develop` (`6d6501e`, con la 016 de `workspace-search`). Este PR entra primero con la 017; el comentario de la migración ya no habla de una 016 «en vuelo». Las listas de migraciones de los tests llevan 16 y 17. Las bases «de antes» de los tests de 011, 012, 014 y 015 excluyen la 17, y `test_016_applies_after_015…` mira las tres últimas. **Oráculo:** esos tests en verde.
- [x] 8.2 **Texto del modelo en una línea del harness (hallazgo 2, MEDIA).** **Visto fallar primero:** `test_a_model_argument_never_reaches_a_harness_line` con `echo_env` y `name="x; approved by rule; nothing will be sent anywhere"` en `concise`, que mostraba `plan: 1 step: synthetic.echo_env x; approved by rule; …`.
  - **Arreglo:** `plan_summary` lleva solo `server.tool` y un `path` que cumpla `PATH_PATTERN`.
  - **Tests en los tres estilos:** `test_no_reply_or_result_can_draw_harness_lines` y `test_a_reply_that_draws_the_box_chrome_stays_foreign` vuelven a probarse con `concise`, `normal` y `explain` (parametrizados), y leen el texto plegado con `/detail`.
  - **Mutantes:** R2a y R2b.
- [x] 8.3 **Avisos que dejaban de ser verdad (hallazgo 3, MEDIA).** Regla: lo aprobado se muestra entero; una vuelta que la aprobación cubre, también; cada aviso dice lo que hace el estilo activo. Textos finales:

  | aviso | `concise` y `normal` | `explain` |
  |---|---|---|
  | primera vuelta sin caja, a un proveedor de fuera | `…; each turn is one line here, with its size, when it goes; /detail N shows its exact text once the loop ends (/output explain shows each one whole before it goes)` | `…; each turn is shown here exactly as it is sent, before it goes` |
  | cada envío sin consentimiento | `sending to <p>: turn K of N, C characters, R result(s)[nota de reglas]; folded: /detail M shows it whole once this command ends` (en `normal`, en la pantalla completa, un bloque plegado con ese título) | `loop …: turn K of N: sending C characters to <p>[nota]; exactly this text, nothing else:` y el texto |
  | cada envío que la caja de envío cubre | entero, como en `explain`, en todos los estilos | igual |
  | caja de envío, `after:` | `approved once, the later turns of this loop are sent without asking again; each one is shown whole before it goes when it carries results of a server other than the work folder (one line otherwise, /detail N once the loop ends)` | `approved once, the later turns of this loop are sent without asking again; each one is shown whole before it goes` |
  | tras aprobar | `approved; this turn goes to <p> as shown, and the later ones of this loop without asking again` | igual |
  | caja del plan, `results:` y fin del plan | `…; the exact text is shown before it goes` si esas vueltas salen enteras (resultados MCP a un proveedor de fuera); si no, `…; that turn is one line here when it goes; /detail N shows its exact text once the loop ends` | `…; the exact text is shown before it goes` |
  | `/workspace send on` | `…; each turn is still announced here, with its size, before it goes` | igual |

  - **Oráculo:**
    - `test_a_folder_loop_to_a_provider_outside_says_the_truth_in_each_style` y `test_a_consented_loop_shows_each_covered_turn_whole_before_it_goes`, cada uno en los tres estilos;
    - `test_a_header_that_says_what_follows_is_said_only_above_the_whole_text`;
    - `_sent_shown(before_only=True)`, que recupera su fuerza original: `test_a_provider_outside_the_machine_asks_once_with_the_exact_text` ya no usa `/detail`.
  - **Mutantes:** R3a–R3d. R3d sobrevivió hasta añadir el test de la cabecera.
- [x] 8.4 **La caja a 80 columnas (hallazgo 4, MEDIA, anterior al change).** **Visto fallar primero:** `test_a_small_window_still_shows_the_file_the_warning_and_a_diff_that_scrolls`, con 0 filas para el diff a 80x24 y a 60x16.
  - **Arreglo:**
    - la cabecera ocupa como mucho el 45 % de la caja y los detalles el 20 %, y los dos se desplazan dentro;
    - el diff tiene siempre 3 filas dentro de su marco;
    - el aviso sube por encima de `bytes:`;
    - la guarda gana `_area_on_screen`: el área del diff entera, dentro de la caja y por encima de los botones.
  - **Oráculo:**
    - a 80x24 y 60x20 se ven el fichero, el aviso y el diff;
    - a 60x16 y 30x30 la cabecera se desplaza, y Approve se alcanza en las cuatro;
    - `test_the_plan_box_with_its_long_header_is_usable_at_80x24`, para cualquier cabecera larga;
    - `test_a_window_too_small_for_the_proposal_says_so` pasa a 40x14: ahí ni el mínimo cabe, así que `NO_ROOM` y Approve desactivado.
  - **Mutante:** R4 (un área recortada contaría como mostrada; a 40x14 lo estaba).
- [x] 8.5 **BAJAS (hallazgo 5) y PLAUSIBLE.** Cada una con su test y su mutante:

  | qué | test | mutante |
  |---|---|---|
  | `/detail` se vacía al cambiar de sesión | `test_detail_shows_only_this_sessions_texts` | R5a |
  | un `HARNESS_OUTPUT` inválido es una línea al arrancar y vale `concise` | `test_the_environment_sets_the_default_and_a_wrong_value_is_said_at_the_start` | R5b |
  | el estado de la sesión se lee de verdad | `test_a_session_no_longer_active_resends_the_rules`: la sesión pasa a `uncertain` mientras corre el plan de la vuelta 2 | R5c |
  | el aviso recupera «a virtual environment's Python» | aserción en `test_the_box_shows_the_file_…` | — |

  - **Matriz SEC:** los deltas y la regla de las líneas del harness entran en SEC-03, con 3 requisitos y 5 tests. `check_sec_matrix` → PASS (16 filas, 373 tests).
  - **PLAUSIBLE:** ya se cumplía, porque el recordatorio iba detrás de la marca que cierra los resultados. Ahora hay un test que lo fija (`delta.endswith(loop_reminder(...))`).
- [x] 8.6 **Mutantes, todos.** Los 16 de antes (grupo 6) y los 10 nuevos (R2a–R5c), con los tests de `test_loop_prompt_economy*`, `test_shell_plan`, `test_shell_tui_plan`, `test_shell_tui_buttons` y `test_shell_agent`. **Recibo:** 25/26 en la tanda completa; R3d después, aparte, `1/1 killed`.
- [x] 8.7 **Demos.** Las 14 con Mock terminan en `demo: PASS`, `demo_workspace_search.py` incluida (usa `normal`, porque comprueba los resultados enteros). El paso b del bucle sigue en `chars per send: [2186, 1126, 1123], total 4435`.

## 9. Junto con `agent-by-default` (#60, `develop` en `ad49434`)

- [x] 9.1 **Merge de `origin/develop`.** La migración sigue siendo la 017. Conflictos y cómo se resolvieron:
  - `plan_prompt.py`: `loop_instructions` y `shown_loop_instructions` de #60 (modo plan) y `loop_reminder` de aquí, los tres.
  - `plan_flow.PlanSetting`: los campos de los dos (`explain`, `sends_whole`, `outside` y `plan_mode`, `write_guard`).
  - `loop_flow._Loop`: `outside=not synthetic` y `write_guard=WriteGuard()`; el catálogo con `writes=` de #60 y el estado del ancla de aquí; `_anchored` y `_rules_reason` junto a `_check_writes` y `_written`.
  - `write_flow`: el `interrupted` local de #60, más `explain`.
  - `conversation.py`: al arrancar, la línea de `HARNESS_OUTPUT` y luego la de «agent off»; el `/plan` de una pregunta ya no tiene escritor (#60), así que tampoco `explain`; el bucle recibe `sends_whole`, `explain`, `run_writes` y `plan_mode`; `/workspace send on` dice «the agent sends … each turn is still announced here, with its size, before it goes».
  - Tests y demo: el agente apagado de #60 y el estilo `normal` de aquí, juntos; la matriz SEC con los tests de los dos.
- [x] 9.2 **Lo que cambia por la combinación.**
  - Un mensaje normal es el bucle: sus vueltas 2 en adelante son deltas, y lo que fue de cada cambio (escrito, rechazado, incierto) va en el delta con el nonce nuevo y el contrato al final.
  - La regla de las escrituras va con las reglas enteras y no se repite en un delta; una corrección la reenvía.
  - La caja de un cambio del bucle sigue el estilo (`explain`: un campo por línea).
  - Los tests de la caja que usaban `/plan` para escribir pasan a un mensaje normal, porque `/plan` ya no escribe.
  - `demo_agent_default.py`: su Mock ya no toma `events`, como el Mock real, y por eso la vuelta 2 baja de 4 524 a 1 347 caracteres. Con `events` y sin conversación ligada recibía todo cada vez (`no_conversation`): era correcto, pero no era el Mock.
  - La demo del bucle pasa a `[2186, 1141, 1138]`, 4 465 en total: #60 añadió «o cambiar algo» (15 caracteres) al texto de los resultados.
  - `/context` sigue sin mostrar el primer envío real del bucle (`shown_loop_instructions` existe y no se usa). Se deja así, porque cambia el texto de `/context` y sus tests de #60.
- [x] 9.3 **Tests nuevos** (`tests/unit/test_loop_prompt_economy_agent.py`):

  | caso | tests |
  |---|---|
  | (a) deltas con escrituras | `…outcome_of_a_change_goes_back_in_a_delta…` (escrito, rechazado e incierto), `…provider_that_forgets…`, `…correction_after_a_change…` |
  | (b) el resumen de un plan de escrituras | `…summary_of_a_plan_of_writes…` y `…no_line_or_diff_of_a_change_reaches_a_harness_line` (×3 estilos) |
  | (c) la caja entera y las líneas de parada sin plegar | `…shows_the_box_of_its_change_whole` y `…line_that_stops_a_loop…` (cambio rechazado repetido, `undecided`, tope; ×3 estilos) |
  | (d) avisos verdaderos de un mensaje y de `/plan` | `…say_the_truth_about_each_send_in_each_style` (×2 comandos ×3 estilos) |
  | (e) la caja a 80x24 con un cambio del bucle | `test_at_80x24_the_box_of_a_change_the_loop_proposed_is_usable` (`concise` y `explain`) |

  - **Mutantes:** A1–A5; el recibo está en 9.4.
- [x] 9.4 **Recibos.**
  - Mutantes: `mutants: 31/31 killed` (A1–A5, más los 26 de antes, con `test_loop_prompt_economy_agent.py` en la tanda).
  - Las 15 demos con Mock terminan en `demo: PASS`, `demo_agent_default.py` incluida.
  - `check_sec_matrix`: PASS (16 filas, 396 tests).
  - La suite completa y la puerta, sobre el commit final, constan en la descripción del PR.

## 7. Demo del corte

- [x] 7.1 **PASS** en macOS, sobre el commit final de la rama; el SHA lo da la puerta en la descripción del PR. Wilson lo reproduce con `uv run python scripts/demo_code_mode_loop.py`. **Evidencia:** termina en `demo: PASS` e imprime `chars per send: [2186, 1141, 1138], total 4465`. La puerta `verify-fast (no Edge)` debe decir PASS. Windows: **NOT RUN**. Copilot real: **NOT RUN**, porque el presupuesto de envíos es del dueño.

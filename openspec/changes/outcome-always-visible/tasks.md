# Tasks

Leyenda: **oráculo** = qué dice SÍ; **control negativo** = la mutación con la que ese oráculo tiene que decir NO antes de marcar la tarea; **recibo** = lo que se pega aquí al marcarla. Sin recibo, no se marca `[x]`. Rama `bugfix/outcome-always-visible` desde `origin/develop` = `5e3a807`. Fechas en hora de Bogotá. Guiones en el scratchpad de la sesión (`outcome/`), nunca en el repositorio.

## 0. Diseño

- [x] 0.1 Las aprobaciones del código, enumeradas: todos los que llaman a `approvals.decide` (`grep -rn "decide(" harness`). Oráculo: la tabla «Context» del design. **Recibo:** `/run` y la orden del modelo (`run_flow`), fichero nuevo y edición (`write_flow`, también `workspace write/edit`), `/undo` (`undo_flow`), `/remember` (`remember_flow`, también `memory remember`), un plan (`plan_flow`), el envío de `/agent` (`loop_flow.consent`) y el paso de una Skill (`skills/engine.py`). La captura de memoria no tiene caja.
- [x] 0.2 Lo que se veía, medido sobre `5e3a807` a 80x24 (guion `probe`, Pilot y el Mock). **Recibo:** con `ok`, `start_failed` y `uncertain`, el bloque de la caja termina igual en `… 7 more lines · enter/click to expand`; con 400 líneas de salida, `ran:` fuera de la vista.
- [x] 0.3 `openspec validate outcome-always-visible --strict`. Oráculo: código 0. **Recibo:** `Change 'outcome-always-visible' is valid`.

## 1. Tests primero (rojo)

- [x] 1.1 `tests/outcome_support.py` y `tests/unit/test_outcome_screen.py`: cada resultado de cada aprobación, leído en la pantalla compuesta y recortada al panel (nunca en las filas de un bloque), tras las palabras de su estado y con el fondo de su estado, a 80x24, 100x30 y 120x40; `/run` también a 60x18 y con 400 líneas de salida. Más: el turno no hecho no se pliega solo, el panel va al resultado aunque la persona haya subido, `/copy` tiene la línea. Sin esperas fijas: el proveedor retenido (`Held`) y una orden que espera un fichero. Oráculo: fallan en `5e3a807` por la pantalla. **Recibo:** con los tests nuevos copiados sobre una exportación de `origin/develop` (y `harness/outcome.py`, que el código viejo no llama): `26 failed` en `test_outcome_screen.py`. Medida aparte con el ayudante cambiado para anotar en lugar de fallar: de 82 resultados, **44 fuera del panel** (80x24: 22 de 28; 100x30: 16 de 26; 120x40: 4 de 26; 60x18: 2 de 2); los 38 visibles, sin estado. `test_outcome_imitation.py` y `test_outcome_lines.py` no importan en el código viejo (`OutcomeTerminal`, `report_line`).
- [x] 1.2 `tests/unit/test_outcome_imitation.py`: una respuesta y una salida que imitan resultados (texto ajeno, sin fondo, sin alerta, un solo bloque de resultado y el último), los estilos del texto ajeno sin fondo y su control negativo, solo el harness llega a `show_outcome`, el modo plano imprime los mismos caracteres, el bloque nunca se pliega. `tests/unit/test_outcome_lines.py`: el estado de cada línea por estado del flujo, el orden de `/run` en el modo plano y el final de una Skill. **Recibo:** `test_outcome_imitation.py` 9 passed; `test_outcome_lines.py` 23 passed.

## 2. Implementación

- [x] 2.1 `harness/outcome.py` (`Outcome`, `of_status`); cada línea de resultado devuelve un `Outcome` (D1); `starting` (D4). Oráculo: `test_outcome_lines.py`. **Recibo:** en verde.
- [x] 2.2 `OutcomeTerminal`, `Conversation._say`, `OutcomeBlock`, roles de la paleta, alerta del turno (D2); la salida antes del resultado en `/run` y `run_step` (D3). Oráculo: 1.1 y 1.2 en verde. **Recibo:** `test_outcome_screen.py` 28 passed; `test_outcome_imitation.py` 9 passed.
- [x] 2.3 Tests existentes que cambian a propósito: tres textos imitados de `approved; running` → `starting` (`test_shell_plan.py`, `test_workspace_run_loop.py`, `tests/fixtures/mcp/synthetic_server.py`) y `test_the_outcome_of_a_skill_run_is_on_the_screen` (`test_shell_tui_blocks.py`), que ahora quita la barra del estado antes de leer la línea. Oráculo: `tests/unit` y `tests/security` sin otro fallo. **Recibo:** `2 failed, 5494 passed, 2 skipped` antes de estos ajustes: el de la Skill (la barra) y `test_a_single_hung_step_ends_as_its_own_timeout`, cuyo texto imitado se cambió mientras corría la batería (solo: `1 passed`).
- [x] 2.4 Mutantes, cada uno en una copia del árbol (guion `mutants.py`), contra los tres ficheros nuevos. **Recibo** (mutante → tests que lo matan):
  - M1 el resultado vuelve al bloque plegado de la caja → los 26 de pantalla, 2 de imitación y 5 de líneas.
  - M13 solo `/run` tiene bloque (la alerta de un solo tipo) → escritura, `/undo`, `/remember`, plan, envío y Skill en los tres tamaños.
  - M2 la escritura dice una línea simple → `test_every_outcome_of_a_write_is_on_the_screen` (3) y 4 de líneas.
  - M3 no hecho e incierto con el color de hecho → los 26 de pantalla.
  - M4 el resultado antes de la salida → `test_a_plain_run_shows_its_output_first_and_its_outcome_last`, `test_a_command_output_imitating_an_outcome_comes_before_the_real_one`.
  - M5 una línea ajena que imita un resultado se acepta como resultado → `test_a_reply_imitating_an_outcome_is_foreign_text` (3), `test_a_command_output_imitating_…` y 20 de pantalla.
  - M6 el bloque se pliega → `test_an_outcome_block_never_folds_and_cannot_be_selected` (vivo en la primera vuelta: el test plegaba y desplegaba antes de mirar; se mira tras cada paso).
  - M7 las palabras del estado sin fondo → los 26 de pantalla y 3 de imitación.
  - M8 el turno no hecho se pliega solo → `test_a_turn_with_an_outcome_not_done_never_folds_by_itself`.
  - M9 `running` otra vez → `test_a_plain_run_shows_its_output_first_and_its_outcome_last`, `test_every_outcome_of_a_run_is_on_the_screen[120x40]`.
  - M10 un plazo vencido es hecho → `test_a_run_outcome_has_the_state_its_words_say` (3), `test_every_outcome_of_a_run_is_on_the_screen` (4).
  - M11 el panel no va al resultado → `test_the_outcome_is_shown_when_the_person_scrolled_up_while_it_ran` (vivo en la primera vuelta; el test se añadió para él).
  - M12 el informe del plan es una línea simple → `test_every_outcome_of_a_plan_is_on_the_screen` (3).

## 3. Verificación

- [x] 3.1 Estabilidad: cada test de pantalla nuevo 20 veces solo y 10 con 4 bucles ocupados (`test_outcome_screen.py` y `test_outcome_imitation.py` enteros en cada vuelta). Oráculo: 0 fallos. **Recibo:** segunda tanda, guardando cada salida: 20/20 solo y 10/10 ocupado, `37 passed` cada vuelta. La primera tanda dio 29 de 30: una vuelta sola con `1 failed` (181 s en lugar de ~128 s), sin el nombre del test porque esa tanda solo guardaba la última línea; la máquina tenía entonces otras baterías corriendo. No se repitió en las 30 vueltas siguientes ni en 3 vueltas en paralelo (`-n auto`, 78 passed). El test de #84 cambiado (3.5): 20/20 solo, 10/10 ocupado.
- [x] 3.2 `scripts/check_public_safety.py` sobre los ficheros cambiados; sin `sys.platform` ni rutas POSIX en el código nuevo; ficheros escritos con `newline="\n"`. **Recibo:** `public-safety: PASS (26 file(s), 5 denylist term(s))`.
- [x] 3.3 Mismo comportamiento antes y después (guion `compare.py`, conversaciones planas sobre `5e3a807` y sobre la rama, 19 casos: `/run` aprobado, rechazado, sin contestar y rechazado por nombre; orden del modelo aprobada y rechazada; fichero nuevo aprobado y rechazado; edición con `/undo` aprobado y rechazado; `/remember` aprobado y rechazado; plan aprobado, rechazado y con el servidor caído; envío aprobado y rechazado; Skill aprobada y rechazada). Se comparan todas las tablas (sin ids, horas ni HMAC), los ficheros escritos (sha256), lo enviado al proveedor y las llamadas MCP. **Recibo:** 18 de 19 iguales; en `remember-approve` la nota difiere solo en su `run_id` (un UUIDv7 por ejecución; mismo nombre, 297 bytes en los dos).
- [x] 3.4 Batería completa `uv run pytest -m "not edge" -q -p no:cacheprovider`, tras fusionar `origin/develop` = `17610a6` (#82, #83, #84). **Recibo:** `5767 passed, 4 skipped, 301 deselected in 909.06s (0:15:09)`.
- [x] 3.5 `test_an_approved_run_that_cannot_start_says_so_on_the_full_screen` (#84, `test_workspace_run_shell.py`) lee la pantalla recortada al panel (`outcome_shown`: `not done` y la línea entera) en lugar de las filas de los bloques; `_rows_said` sale. **Recibo:** el fichero, `18 passed`.

## 4. Demo

- [x] 4.1 Las demos que dicen resultados, en macOS: `demo_code_run.py`, `demo_workspace_write.py`, `demo_workspace_undo.py`, `demo_code_mode.py`, `demo_code_mode_loop.py`, `demo_workspace.py`, `demo_workspace_search.py`, `demo_agent_default.py` y `demo_memory_remember.py`. **Recibo:** ocho `demo: PASS`. `demo_memory_remember.py` da `demo: FAIL - the next question did not count the note` (7 notas antes y después), **igual en `5e3a807`** sin este cambio: queda fuera de este cambio.

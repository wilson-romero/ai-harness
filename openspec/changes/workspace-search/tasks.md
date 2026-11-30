# Tasks

Leyenda: **oráculo** = qué dice SÍ; **control negativo** = la mutación con la que ese oráculo tiene que decir NO antes de marcar la tarea; **recibo** = lo que se pega aquí al marcarla. Sin recibo, no se marca `[x]`.

## 1. Premisas

- [x] 1.1 Medir lo que el diseño da por hecho sobre `origin/develop` = `96bb8b7`: herramientas de `TOOLS`, tamaño del catálogo, `re` en un hilo, la sintaxis de D5 de `workspace-tools` con patrones sin grupos, el arranque de un Python aislado. Hecho: las cifras de `proposal.md` y de `design.md` («Context»).
  - Recibo (scripts del directorio temporal de la sesión, `uv run --frozen python`): `TOOLS` = `list`, `read`, `write`, `edit`; catálogo de las dos lecturas 572 caracteres (el test que lo fija); `(a+)+$` en un hilo con 25 «a»: `main woke after [2.54]` para un `sleep(0.05)`; `a*a*a*b` 0,007/0,086/1,177 s con 100/200/400; `\w*\w*\w*\w*b` 0,014/0,323/8,746 s con 50/100/200; `\w*\w*\w*\w*\w*\w*b` con 200: `TIMEOUT >30s`; arranque de `python -I -S`: 20,5–20,9 ms (5 medidas).
- [x] 1.2 Comprobar que la migración está libre. Oráculo: `ls harness/storage/migrations/` en `origin/develop` (001–014). **Revisado tras la revisión de #55:** `/undo` (#56) se fusiona antes y se queda la 015 (`015_workspace_undos.sql`); esta pasa a ser la **016**. `migrate` salta en silencio un segundo fichero con el mismo número (`harness/storage/database.py`), así que no pueden coincidir.

## 2. Núcleo: `glob` y `grep` (`harness/workspace/search.py`, `matcher.py`)

- [x] 2.1 Tests que fallan primero: `tests/unit/test_workspace_search.py`, `tests/security/test_workspace_search_confinement.py`, `tests/unit/test_workspace_search_shell.py`. Oráculo: salida de pytest antes de la implementación.
  - Recibo: los dos primeros, `ModuleNotFoundError: No module named 'harness.workspace.search'` en la recogida (`2 errors during collection`); el de la conversación, `10 failed, 2 passed` (los dos que pasaban eran los de patrones fuera de sus límites, rechazados entonces como herramienta desconocida; se reescribieron para pedir el motivo exacto).
- [x] 2.2 Implementación hasta que pasan. Oráculo: pytest de los tres ficheros en verde.
  - Recibo: `83 passed` (los tres ficheros, commit `9a8458a`).
- [x] 2.3 Códigos `pattern_invalid`, `pattern_too_slow` y `search_failed` y migración 016. Oráculo: `tests/unit/test_workspace_audit.py` (el `CHECK` de 016 igual a `EVENT_CODES`; 014 sigue igual a `CODES`; `test_016_keeps_the_rows_and_takes_the_search_codes`: antes de 016 `pattern_too_slow` da `IntegrityError`, después entra). `test_the_code_check_lists_exactly_the_write_result_codes` (012) sin cambios.
  - Recibo: `tests/unit/test_workspace_audit.py` en verde en la ejecución de 2.2 (91 passed con los tres de arriba). Los tests que listan las migraciones aplicadas (`test_storage.py`, `test_response_mode.py`, `test_shell_agent.py`, `test_workspace_write_audit.py`) cambian solo para añadir el 15.

## 3. Plan y conversación

- [x] 3.1 Las dos herramientas en `TOOLS`, `auto_read`, con argumentos acotados y descripciones cortas. Oráculo: `test_the_catalogue_offers_both_searches_in_short_lines_without_the_path` (242 y 295 caracteres, medidos; `read` tiene 304) y el tamaño del catálogo de lecturas, que pasa de 572 a **1 111** caracteres (`test_the_catalogue_names_the_two_tools_without_the_path`).
- [x] 3.2 `/plan` y `/agent` por regla, envío y auditoría. Oráculo: `test_grep_in_a_plan_runs_by_rule_and_is_shown_as_foreign_text`, `test_agent_sends_what_glob_and_grep_found_without_a_box`, `test_with_send_off_nothing_of_a_search_leaves` (cuatro casos: coincidencia, `pattern_invalid`, `.env`, glob inválido), `test_an_invalid_pattern_is_audited_as_an_invalid_argument`, `test_a_pattern_outside_its_bounds_refuses_the_plan`, `test_nothing_of_a_search_is_stored`.
  - Recibo: en verde en la ejecución de 2.2.

## 4. Documentación

- [x] 4.1 Runbook «Buscar» y caso de Windows; `SECURITY.md`; deuda conocida 19; filas SEC-01, 03, 04 y 15 con requisitos, tests y control negativo; plan por cortes y plan por hitos. Oráculo: `scripts/check_sec_matrix.py` y `check_public_safety.py` pasan (recibo en 6.1).

## 5. Verificación

- [x] 5.1 Mutaciones: confinamiento, nombres prohibidos, retención con el envío apagado, cada tope ×10 y sin él, el plazo por fichero y la muerte del proceso. Recibo: tabla con el test que mata cada una.
  - Recibo: un script del directorio temporal de la sesión aplica cada mutación al fichero del árbol, ejecuta `pytest -x` de los tests nombrados con `PYTHONDONTWRITEBYTECODE=1` y sin `__pycache__` (una primera tanda con bytecode dio dos falsos supervivientes: un `.pyc` guarda la hora del fuente en segundos y su tamaño, y dos mutaciones del mismo tamaño en el mismo segundo corrían el código de la primera), y restaura los bytes (`cmp` igual después). Las 26, muertas:

    | Mutación | Test que falla |
    |---|---|
    | S1 `path` sin `check_relative` | `tests/security/test_workspace_search_confinement.py::test_a_path_is_refused_with_read_s_own_code[..]` |
    | S2 el recorrido sigue enlaces | `tests/security/test_workspace_search_confinement.py::test_a_folder_link_to_outside_is_not_walked` |
    | S3 sin ver uniones (`is_link`) | `tests/security/test_workspace_search_confinement.py::test_a_junction_is_not_walked` |
    | S4 nombres prohibidos recorridos | `tests/security/test_workspace_search_confinement.py::test_denied_names_and_components_are_never_opened` |
    | S5 `grep` abre sin `read_located` | `tests/security/test_workspace_search_confinement.py::test_files_with_a_second_hard_link_are_skipped` |
    | S6 sin `decode_checked` (credencial) | `tests/unit/test_workspace_search.py::test_a_file_with_a_credential_is_skipped_and_counted` |
    | S7 línea sin `shown_line` | `tests/unit/test_workspace_search.py::test_a_hostile_line_is_made_visible` |
    | S8 `..` aceptado en `glob` | `tests/unit/test_workspace_search.py::test_a_glob_pattern_outside_the_grammar_is_pattern_invalid[../*]` |
    | B1 `GLOB_MAX_RESULTS` ×10 | `tests/unit/test_workspace_search.py::test_more_files_than_the_bound_says_how_many_more` |
    | B2 `GREP_MAX_MATCHES` ×10 | `tests/unit/test_workspace_search.py::test_more_matches_than_the_bound_says_how_many_more` |
    | B3 `GREP_LINE_MAX_CHARS` ×10 | `tests/unit/test_workspace_search.py::test_a_long_line_is_cut_with_its_marker` |
    | B4 `SEARCH_MAX_ENTRIES` ×10 | `tests/unit/test_workspace_search.py::test_the_bounds_are_the_design_s` |
    | B5 sin tope de entradas | `tests/unit/test_workspace_search.py::test_the_walk_stops_at_its_bound_and_says_so` |
    | B6 `GREP_MAX_FILES` ×10 | `tests/unit/test_workspace_search.py::test_the_bounds_are_the_design_s` |
    | B7 sin tope de ficheros | `tests/unit/test_workspace_search.py::test_grep_stops_at_its_file_and_byte_bounds` |
    | B8 sin tope de bytes | `tests/unit/test_workspace_search.py::test_grep_stops_at_its_file_and_byte_bounds` |
    | B9 `GREP_MAX_BYTES` ×10 | `tests/unit/test_workspace_search.py::test_the_bounds_are_the_design_s` |
    | B10 sin tope de tiempo en el recorrido | `tests/unit/test_workspace_search.py::test_the_call_stops_at_its_time_bound` |
    | B11 `SEARCH_SECONDS` ×10 | `tests/unit/test_workspace_search.py::test_the_bounds_are_the_design_s` |
    | B12 sin tope de salida | `tests/unit/test_workspace_search.py::test_the_output_is_cut_at_sixteen_kib` |
    | B13 `SEARCH_MAX_DEPTH` ×10 | `tests/unit/test_workspace_search.py::test_the_bounds_are_the_design_s` |
    | R1 sin plazo por fichero | `tests/unit/test_workspace_search.py::test_catastrophic_backtracking_is_cut_and_its_process_is_gone` |
    | R2 `PATTERN_FILE_SECONDS` ×10 | `tests/unit/test_workspace_search.py::test_the_bounds_are_the_design_s` |
    | R3 el buscador lento no se mata | `tests/unit/test_workspace_search.py::test_catastrophic_backtracking_is_cut_and_its_process_is_gone` |
    | R4 un buscador muerto leído como «sin coincidencias» | `tests/unit/test_workspace_search.py::test_a_matcher_that_dies_while_searching_is_never_read_as_no_match` |
    | W1 el envío apagado olvida `glob` y `grep` | `tests/unit/test_workspace_search_shell.py::test_with_send_off_nothing_of_a_search_leaves[match]` |

    R4 sobrevivió la primera vez: el test que había (`test_a_matcher_that_dies_is_search_failed`) moría antes de decir que estaba listo. Se añadió el test de R4 (muere tras la primera petición, un solo fichero) y R4 murió. R3 colgaba la primera tanda: con el proceso vivo, cerrar su salida esperaba el cerrojo del hilo lector; se corrigió `Matcher.close` (commit `1951376`), que ahora solo cierra la entrada.
- [x] 5.2 Portabilidad: `tests/unit/test_portability.py` pasa (sin `sys.platform` ni `os.name`). Tras la revisión de #55 hay un `os.open` nuevo, el de la carpeta que se lista (7.6): lleva `O_BINARY`, como pide `test_every_os_open_in_the_product_and_scripts_is_binary`, y solo se usa donde `os.listdir in os.supports_fd`.
  - Recibo: `tests/unit/test_portability.py` y `tests/unit/test_check_sec_matrix.py`: `41 passed`; `grep -n "sys.platform\|os.name\|os.open" harness/workspace/search.py harness/workspace/matcher.py` vacío. `scripts/check_sec_matrix.py`: `sec-matrix: PASS (16 rows, 319 tests)`; `openspec validate --all --strict --no-interactive`: `33 passed, 0 failed`; `public-safety: PASS`.

## 6. Puerta y demo

- [ ] 6.1 Tanda sin Edge sobre el SHA final (`verify-fast`). Recibo: sus últimas líneas.
- [ ] 6.2 Windows (confirmación opcional, no puerta). Estado: NOT RUN. Órdenes en `docs/runbook/workspace-tools.md` («Windows»).
- [ ] 6.3 Decisiones del dueño 1–9 de `design.md`: confirmar o cambiar. Estado: **pendientes del dueño**, implementadas por defecto.
- [ ] 6.4 Demo del tramo: `uv run python scripts/demo_workspace_search.py` en una carpeta temporal con datos sintéticos y el Mock: `/plan` con `grep` por regla, `/agent` con `glob` y `grep` enviados sin caja; NO a listar `.env`/`.git`, a encontrar el valor de `.env`, a citar un fichero con credencial, a seguir un enlace, a un patrón catastrófico (`pattern_too_slow`, la sesión sigue), a un patrón que no compila y a enviar con `/workspace send off`; la auditoría sin patrón, ruta ni texto. Termina en `demo: PASS`. Estado: PASS, FAIL, NOT RUN o BLOCKED, con el SHA.
  - Recibo: **PASS** en macOS sobre el código de `9c9b3bb` (`demo: PASS`, sin pasos omitidos). El patrón `(a+)+$` se cortó en 1,04 s (`refused: pattern_too_slow`) y la conversación siguió; la auditoría: `('grep', 'pattern_too_slow')`, `('grep', 'pattern_invalid')`, `('glob', 'ok')` y las demás `ok`, sin patrón, ruta ni texto.

## 7. Revisión independiente de #55 (2026-11-29)

La revisión no encontró fugas de confinamiento ni de contenido. Cada hallazgo se comprobó antes de arreglarlo, con un test que fallaba primero (D10 de `design.md`).

- [x] 7.0 Migración renumerada a la 016: `/undo` (#56) se fusiona antes y se queda la 015. `migrate` salta en silencio un segundo fichero con el mismo número. Commit `4fc8727`. **Hecho tras fusionar `develop` (`82f23e8`, con #56):**
  - `REFUSAL_CODES` = `UNDO_RESULT_CODES` + `SEARCH_CODES` es lo que acepta la aserción de `WorkspaceRefused`.
  - Las listas de migraciones de los tests acaban en `15, 16`.
  - 015 nunca escribe en `workspace_events`: `undo_flow` inserta en `tool_calls` y `workspace_undos`. Y 016 solo reconstruye `workspace_events`, que nada de 015 referencia.
  - `test_016_applies_after_015_and_rebuilds_only_workspace_events[fresh|at-014|with-015]`: el mismo esquema que una base nueva, sin fallos de claves ajenas, y con 015 ya aplicada, 016 no cambia ningún otro objeto.
  - `migrate` ya no admite números repetidos (`MigrationError`, de `develop`), y 015 + 016 pasan.
- [x] 7.1 Buscador huérfano (alta). Comprobado en macOS con el guion del revisor: tras salir el padre, el proceso seguía vivo con `PPID 1` y `%CPU 100.0`. Tests: `test_a_harness_that_exits_mid_search_leaves_no_matcher_behind` (fallaba: «the matcher outlived the harness»), `test_a_matcher_left_searching_ends_itself`, `test_a_matcher_out_of_processor_time_ends_itself`, `test_an_idle_matcher_ends_itself_after_its_idle_time`, `test_an_idle_matcher_ends_when_its_input_closes` y `test_leaving_kills_a_matcher_still_searching`.
  - Recibo: antes de escribir el código, `faulthandler.dump_traceback_later(1, exit=True)` cortó `re.search(r"^(a|aa)*$", "a"*60+"!")` en 1,02 s (`rc=1`), y `RLIMIT_CPU` (1, 2) lo cortó en 1,01 s (`rc=152`, `SIGXCPU`).
  - Después: con una salida normal del padre, el proceso ya no existe a los 0,3 s. Con `os._exit` del padre (sin `atexit`), sigue vivo a 1 s y ya no a los 3,5 s.
- [x] 7.2 Nombre con credencial adivinable (baja). Antes: `glob` del principio acertado → `(1, ('src/[REDACTED:aws]',))`; del equivocado → `(0, ())`. Tests: `test_a_credential_file_name_cannot_be_guessed_with_glob`, `test_a_credential_folder_name_cannot_be_guessed_and_is_not_walked` y `test_a_credential_name_cannot_be_guessed_with_grep_s_glob`. Ahora las dos respuestas son `(0, (), 1)`.
- [x] 7.3 Entorno del proceso. Antes, una variable con un token sintético se veía dentro (`assert [0] == []`). Ahora solo pasa `SYSTEMROOT` (`test_the_matcher_sees_no_variable_of_the_harness`).
- [x] 7.4 Huecos de los tests:
  - `test_a_credential_in_the_start_path_is_shown_redacted`: con el hallazgo 2 arreglado, la única vía de un nombre así a una fila es el `path` que dio el modelo;
  - `test_a_slow_pattern_is_cut_at_what_is_left_of_the_call`;
  - `test_with_send_off_nothing_of_a_failed_search_leaves[pattern_too_slow|search_failed]`, que comprueba antes que el paso terminó con ese código.
- [x] 7.5 Profundidad: el código entraba en 31 carpetas (`depth + 1 >= 32`). `test_the_walk_enters_thirty_two_nested_folders[32-True]` fallaba; ahora entra en 32 y salta la 33.ª con `too_deep`.
- [x] 7.6 Carrera del recorrido, cerrada donde el sistema lista por descriptor y estrechada en Windows (deuda 19). `test_a_folder_swapped_for_a_link_after_its_check_is_not_listed` fallaba: listaba `docs/secret.txt` de fuera. Ahora da `1 changed`, por las dos vías (`descriptor`, `identity-after`), y lo mismo `test_a_folder_replaced_by_another_after_its_check_is_not_listed`.
- [x] 7.7 Mutaciones nuevas, con el mismo script que 5.1. Las 26 de 5.1 siguen muertas (R3 cambió su contexto, porque `kill_live` repite sus líneas, y R4 lleva los dos tests). Las 16 nuevas, muertas: `survivors or not applied: 0`.

    | Mutación | Test que falla |
    |---|---|
    | F1a sin temporizador durante la búsqueda | `tests/unit/test_workspace_search.py::test_a_matcher_left_searching_ends_itself` |
    | F1b sin tope de procesador | `tests/unit/test_workspace_search.py::test_a_matcher_out_of_processor_time_ends_itself` |
    | F1c sin temporizador de espera | `tests/unit/test_workspace_search.py::test_an_idle_matcher_ends_itself_after_its_idle_time` |
    | F1d sin `atexit` | `tests/unit/test_workspace_search.py::test_a_harness_that_exits_mid_search_leaves_no_matcher_behind` |
    | F1e `kill_live` no mata nada | `tests/unit/test_workspace_search.py::test_leaving_kills_a_matcher_still_searching` |
    | F1f los procesos vivos no se apuntan | `tests/unit/test_workspace_search.py::test_leaving_kills_a_matcher_still_searching` |
    | F2 nombres con credencial comparados | `tests/security/test_workspace_search_confinement.py::test_a_credential_file_name_cannot_be_guessed_with_glob` |
    | F3 el proceso hereda el entorno | `tests/unit/test_workspace_search.py::test_the_matcher_sees_no_variable_of_the_harness` |
    | F4a nombres sin redactar | `tests/unit/test_workspace_search.py::test_a_credential_in_the_start_path_is_shown_redacted` |
    | F4b el plazo de la llamada no llega al buscador | `tests/unit/test_workspace_search.py::test_a_slow_pattern_is_cut_at_what_is_left_of_the_call` |
    | F4c el envío apagado olvida los pasos fallidos | `tests/unit/test_workspace_search_shell.py::test_with_send_off_nothing_of_a_failed_search_leaves[pattern_too_slow]` |
    | F5 profundidad uno corta | `tests/unit/test_workspace_search.py::test_the_walk_enters_thirty_two_nested_folders[32-True]` |
    | F5b profundidad uno larga | `tests/unit/test_workspace_search.py::test_the_walk_enters_thirty_two_nested_folders[33-False]` |
    | F6a sin identidad en el descriptor | `tests/security/test_workspace_search_confinement.py::test_a_folder_replaced_by_another_after_its_check_is_not_listed[descriptor]` |
    | F6b listado sin descriptor ni comprobación | `tests/security/test_workspace_search_confinement.py::test_a_folder_swapped_for_a_link_after_its_check_is_not_listed[descriptor]` |
    | F6c sin comprobación tras listar | `tests/security/test_workspace_search_confinement.py::test_a_folder_swapped_for_a_link_after_its_check_is_not_listed[identity-after]` |
- [x] 7.8 Demo otra vez sobre el código de esta revisión: `demo: PASS`. `sec-matrix: PASS (16 rows, 334 tests)`; `openspec validate --all --strict`: `33 passed, 0 failed`.

## 8. Seguimiento de la prueba del dueño (2026-11-30, D11)

- [x] 8.1 Tests primero: `tests/unit/test_workspace_whole_folder.py` (`""`, `.` y `./` en `list`, `glob` y `grep` son el paso sin `path`, por regla y acotado; `..`, `../`, `/`, `/etc`, `~`, `~/`, `.//`, `./src`, ` .`, `. `, `./.` y `...` se siguen rechazando; un `path` obligatorio no cambia; un `path` que no es texto, tampoco; el plan de la prueba corre en `/agent` sin caja). Oráculo: antes del código, 10 fallos (los 9 casos de la carpeta entera y el de `/agent`, con `argument_invalid`: la prueba reproducida); los de «nada más se amplía» ya pasaban.
- [x] 8.2 `WorkspaceServer.plan_arguments` y `plan._spelled`: el paso se escribe sin `path` antes de cualquier comprobación, así que lo que se muestra, se resume con hash y se ejecuta es uno. Oráculo: 8.1 en verde.
- [x] 8.3 La corrección tras un `argument_invalid` de `path` lleva `loop.PATH_HINT`, y `glob` y `grep` terminan su descripción en «; no path: the whole folder». Oráculo: `test_a_refused_path_is_corrected_with_what_a_valid_one_looks_like`; líneas del catálogo medidas: 269 y 322 caracteres (antes 242 y 295); el catálogo de lecturas, 1 165 (antes 1 111), bajo `MAX_CATALOGUE_CHARS`.
- [x] 8.4 Mutantes a mano, cada uno solo: P1 `..` como carpeta entera → `test_nothing_else_is_widened[*-..]`; P2 también con `path` obligatorio → `test_a_required_path_is_unchanged`; P3 sin normalizar → `test_the_whole_folder_named_as_a_path_is_no_path`; P4 el plan entero conserva `path` → el mismo; P5 sin comprobar que es texto → `test_a_non_string_path_is_still_refused`; P6 sin la pista → `test_a_refused_path_is_corrected_with_what_a_valid_one_looks_like`; P7 la pista siempre → el mismo y `test_the_correction_and_closing_turns_carry_the_retraction`. Ninguno sobrevive.
- [x] 8.6 Revisión independiente de #70, BAJA 5: la pista salía con cualquier `argument path` rechazado. Para `read` decía «omite path» aunque `path` es obligatorio, y para un servidor MCP externo describía la carpeta de trabajo. Ahora la da el servidor interno (`InternalServer.refusal_hint`, guardada en `Refusal.hint`): `PATH_HINT_OPTIONAL` para `list`, `glob` y `grep`, y `PATH_HINT_REQUIRED` (sin «omite path») para `read`, `write` y `edit`. Un servidor MCP externo no recibe ninguna, y `PATH_HINT` sale de `loop.py`. Tests: `test_a_refused_optional_path_says_to_omit_it`, `test_a_refused_required_path_never_says_to_omit_it`, `test_another_refusal_has_no_hint`, `test_an_mcp_server_s_path_gets_no_hint`, `test_the_agent_s_correction_says_what_a_valid_path_looks_like` y `test_a_refused_path_is_corrected_with_what_a_valid_one_looks_like`. Mutantes B5b, B5c y B5d muertos (lista en `memory-recall/tasks.md` A.13). P6 y P7 de 8.4 se sustituyen por B5d y B5c.
- [ ] 8.5 Con Copilot real: repetir la búsqueda de la prueba. Estado: **NOT RUN** (el valor exacto del `path` de la prueba no se conoce).

# Tasks

Leyenda: **oráculo** = qué dice SÍ; **control negativo** = la mutación con la que ese oráculo tiene que decir NO antes de marcar la tarea; **recibo** = lo que se pega aquí al marcarla. Sin recibo, no se marca `[x]`.

## 1. Premisas

- [x] 1.1 Medir lo que el diseño da por hecho sobre `origin/develop` = `96bb8b7`: 0 comandos de deshacer en `commands.TABLE`; ningún lector de `workspace-undo/` en `harness/`; campos de la copia previa; la sesión de una escritura por `tool_calls.plan_id` → `plan_runs.session_id`. Oráculo: `grep` y lectura de `undo.py`, `012`, `009`.
  - Recibo (2026-11-28, macOS): `commands.TABLE` sin `undo`; `grep -rn "workspace-undo\|undo_dir" harness/` → solo `harness/workspace/undo.py` y el comentario de `012_workspace_writes.sql`; `undo.keep` escribe `format`, `call_id`, `folder`, `path`, `kind`, `before`, `before_sha256`, `after_sha256`, `mode`, `created_at`; `009_plan_runs.sql` añade `tool_calls.plan_id REFERENCES plan_runs` y `plan_runs.session_id`. `grep -rln -i "undo\|deshacer\|workspace" openspec/specs/` → 3 ficheros, por «segundo».
- [x] 1.2 Comprobar que la migración 015 está libre. Oráculo: `ls harness/storage/migrations/` y `git ls-tree` de las ramas remotas de la carpeta de trabajo, sin ninguna `015_*`.
  - Recibo: en `origin/develop` las migraciones acaban en `014_workspace_codes.sql`; `git ls-tree -r --name-only` de `origin/feature/workspace-write`, `origin/feature/workspace-default-folder` y `origin/bugfix/workspace-launch-followup` acaba también en `014`. `feature/workspace-search` no está en el remoto (2026-11-28).

## 2. Núcleo: elegir, validar y preparar (`undo.py`, `undo_flow.py`)

- [x] 2.1 Tests que fallan primero (`tests/unit/test_workspace_undo.py`, `test_workspace_undo_shell.py`, `test_workspace_undo_audit.py`). Oráculo: salida de pytest con los fallos antes de la implementación.
  - Recibo: escritos antes de `undo_flow.py`, la migración 015 y `_cmd_undo`; primera ejecución: `36 failed, 5 passed, 1 error` (el error: `ImportError: cannot import name 'UNDO_CODES'` al recoger el test de auditoría; los 5 que ya pasaban son los que afirman un NO que el código de antes ya daba: `/u` no es un comando, `workspace.undo` no está en la tabla y un plan que lo nombra es `tool_not_allowed`).
- [x] 2.2 Implementación hasta que pasan. Oráculo: pytest de los ficheros en verde.
  - Recibo: los tres ficheros → `49 passed`; con los de escritura y portabilidad → `136 passed`. Dos tests se corrigieron al implementar, no el código: el del hash construía una `Root` con identidad `0:0` y un fichero sin cambiar (`no_change`), y el de «una escritura nueva» usaba una pregunta que contenía otra del Mock («cambia el saludo otra vez»), así que el Mock contestaba el plan equivocado.

## 3. La caja y la conversación

- [x] 3.1 `write_flow.ask`: la decisión de la caja sacada de `_run_change`, sin cambiar su conducta. Oráculo: los tests de escritura en verde sin tocar ninguno.
  - Recibo: `tests/unit/test_workspace_write.py`, `test_workspace_write_shell.py`, `test_workspace_write_review.py` en verde dentro de los `136 passed` de 2.2, sin editar ningún test de escritura.
- [x] 3.2 `/undo` en la conversación (modo plano). Oráculo: `tests/unit/test_workspace_undo.py` y `test_workspace_undo_shell.py`.
  - Recibo: `test_an_approved_edit_is_undone_with_its_own_box`, `test_a_rejected_box_undoes_nothing`, `test_a_box_answered_after_it_expired_undoes_nothing`, `test_ctrl_c_at_the_box_undoes_nothing`, `test_without_an_interactive_terminal_nothing_is_undone`, `test_undo_is_typed_in_full_only` (`/u` y `/und` no lo ejecutan), `test_undo_takes_no_argument`, `test_undo_is_in_the_help_and_the_completion`, `test_a_plan_naming_undo_is_refused_in_plan_and_in_agent`, `test_a_plan_asking_to_undo_changes_nothing`, `test_agent_cannot_undo`, `test_undo_while_a_plan_is_in_course_is_a_closed_refusal_with_its_row` (en `test_workspace_undo_review.py`, grupo 9).
- [x] 3.3 Pantalla completa. Oráculo: test con el terminal de botones.
  - Recibo: `tests/unit/test_workspace_undo_shell.py::test_the_full_screen_undoes_with_its_buttons` (edita con Approve, `/undo` con Approve, el fichero vuelve a sus bytes y la línea `undone: src/app.py` está en pantalla).

## 4. Auditoría

- [x] 4.1 Migración 015 `workspace_undos`. Oráculo: `tests/unit/test_workspace_undo_audit.py`.
  - Recibo: 8 tests: el `CHECK` de `code` igual a `UNDO_RESULT_CODES` (= los de escritura más `UNDO_CODES`); `path_hmac` de 64 y la ruta en ninguna columna, `tool_calls` con `undo`/`write` y sin plan; refusa sin objetivo; el índice único rechaza un segundo `applying` tras un `applied` (y deja pasar un `refused`); `applied` exige `ok` y `granted`; `applying` con su cerrojo tomado no se toca y sin él pasa a `uncertain`/`interrupted`; `finish_undo`; la 015 entra sobre una base con la 014. Los tests que cuentan migraciones o tablas (`test_storage.py`, `test_response_mode.py`, `test_shell_agent.py`, `test_workspace_audit.py`, `test_workspace_write_audit.py`) y los que cuentan comandos (`test_shell_parser.py`, `test_shell_tui_completion.py`) cambian solo para añadir el 15, `workspace_undos` y `undo` → `230 passed`.

## 5. Verificación

- [x] 5.1 Mutaciones. Recibo: un script del directorio temporal de la sesión aplica cada mutación, ejecuta `pytest -x` del test nombrado y restaura los bytes:

    | Mutación | Test que falla |
    |---|---|
    | M1 sin la comparación con `after_sha256` (cambiado desde la escritura) | `tests/unit/test_workspace_undo.py::test_a_file_changed_after_the_write_is_left_alone` |
    | M2 `/undo` sin la rama «no concedida» (aprobación obligatoria) | `tests/unit/test_workspace_undo.py::test_a_rejected_box_undoes_nothing` |
    | M3 la caja compartida sin caducidad | `tests/unit/test_workspace_undo.py::test_a_box_answered_after_it_expired_undoes_nothing` |
    | M4 sin `writable_parts` en `prepare_undo` (reglas de la ruta) | `tests/unit/test_workspace_undo.py::test_a_path_the_write_rules_refuse_is_not_undone` |
    | M5 sin atar la copia a su fila por `path_hmac` | `tests/unit/test_workspace_undo.py::test_a_pre_image_that_is_not_its_writes_is_refused` |
    | M6 sin `other_folder` | `tests/unit/test_workspace_undo.py::test_another_work_folder_is_not_undone` |
    | M7 sin «ya deshecha» (un nivel) | `tests/unit/test_workspace_undo.py::test_a_second_undo_has_nothing_to_undo` |
    | M8 sin `created_file` | `tests/unit/test_workspace_undo.py::test_a_created_file_is_never_deleted` |
    | M9 `undo` como herramienta de la tabla interna (el modelo podría pedirlo) | `tests/unit/test_workspace_undo_shell.py::test_undo_is_no_tool_of_the_work_folder` |
    | M10 sin `last_write_uncertain` | `tests/unit/test_workspace_undo.py::test_an_uncertain_last_write_is_not_undone` |
    | M12 sin el índice único de 015 | `tests/unit/test_workspace_undo_audit.py::test_the_database_refuses_a_second_applied_undo_of_one_write` |

    11 de 12 muertas. **M11** (sin `check_root_unchanged` en `undo_flow`) **sobrevive**, y también quitando además la comparación de identidad tras `check_root`: el camino real de las lecturas (`paths.locate`, línea 136) vuelve a comprobar la identidad de la raíz y da `workspace_changed` igualmente. Es una tercera capa, de `workspace-tools`, con sus propias mutaciones; las dos de `undo_flow` no tienen test que las mate solas (defensa en profundidad, como el `raise` de `render_diff` en `workspace-write` 8.3). Confinamiento del camino real: lo cubre `test_a_folder_swapped_for_a_link_is_not_written_through` (`link`) con el mismo código de `locate` que las mutaciones M3/M4 de `workspace-write` 7.1.
- [x] 5.2 Portabilidad. Recibo: `grep -rn "sys.platform\|os.name" harness/workspace/` vacío; `tests/unit/test_portability.py` en verde dentro de los `136 passed` de 2.2; `undo.load` abre con `O_RDONLY | O_NOFOLLOW | O_BINARY` por capacidad.
- [ ] 5.3 Tanda rápida sin Edge sobre el SHA final (`verify-fast.sh`). Recibo: sus últimas líneas (en la descripción del PR: el SHA final no puede estar dentro de su propio commit).

## 6. Documentación

- [x] 6.1 Runbook, SEC-16, `SECURITY.md`, deuda conocida, planes. Recibo: runbook «Probar deshacer (tramo B4)» y dos órdenes más para Windows; SEC-16 con su propiedad ampliada, 9 requisitos y 22 tests de este change, el control negativo y los límites; `SECURITY.md` con el apartado de `/undo` y la tabla 015; deuda conocida 18 (la copia de una escritura rechazada) actualizada; paso 2.3 del plan por hitos y Corte 12. `scripts/check_public_safety.py` → `public-safety: PASS`; `openspec validate --all --strict --no-interactive` → `33 passed, 0 failed`; `check_sec_matrix.py` en la tanda de 5.3.

## 7. Decisiones del dueño

- [ ] 7.1 Confirmar o cambiar las decisiones 2–9 de `design.md` («Decisiones del dueño»). Estado: la 1 **tomada por el dueño el 2026-11-29**; las 2–9, pendientes del dueño, implementadas con la opción por defecto:
    1. Un fichero creado no se borra (`created_file`) y el mensaje dice que se borre a mano. **Decisión del dueño del 2026-11-29**, que sustituye la decisión 3 de `workspace-tools` (que permitía borrarlo).
    2. Un segundo `/undo` dice `nothing_to_undo`; nunca deshace la escritura anterior.
    3. Ámbito: la sesión (también tras `/resume`), solo escrituras de `/plan`, nunca de la CLI.
    4. Una última escritura `uncertain`: `last_write_uncertain`, sin saltar a otra.
    5. Otra carpeta: `other_folder`.
    6. Sin forma corta.
    7. Se conservan los bits de permiso actuales.
    8. Tabla nueva `workspace_undos` (015) y SEC-16 ampliada, sin fila nueva.
    9. Sin `main.py workspace undo`.

## 8. Demo

- [x] 8.1 Demo del tramo: `uv run python scripts/demo_workspace_undo.py`. Recibo: **PASS** en macOS sobre el árbol de este change (`demo: PASS`, sin pasos omitidos): NO a `/undo` sin nada (`nothing_to_undo`), a `/u` (`/u is not a command; /undo is typed in full`), a `workspace.undo` pedido por el modelo (`tool_not_allowed`), a la caja rechazada, al segundo `/undo`, al fichero cambiado después (`changed_since_apply`) y al fichero creado (`created_file`); SÍ a deshacer la edición con su caja (SHA-256 de vuelta al original); `workspace_undos` con las 6 filas esperadas y ninguna fila con la ruta ni el texto.
- [ ] 8.2 Windows (confirmación opcional, no puerta). Estado: NOT RUN.

## 9. Revisión independiente de #56 (`236786b`, 2026-11-29)

Cada hallazgo se comprobó primero y tiene su test, visto fallar antes del arreglo, en `tests/unit/test_workspace_undo_review.py`; cada arreglo tiene su mutación (script del directorio temporal de la sesión), todas muertas.

- [x] 9.1 (media) Un error tras publicar terminaba en `write_failed`/«nothing was written» (dos veces) aunque el fichero sí se escribió. Ahora, una vez llamada `apply_change`, cualquier error es `uncertain` con un mensaje cierto (`write_flow.after_publishing`), en `undo_flow` y en `write_flow`; el sufijo ya no se repite. Tests: `test_an_undo_whose_rows_cannot_be_closed_is_uncertain_not_unwritten`, `test_a_write_whose_rows_cannot_be_closed_is_uncertain_not_unwritten`, `test_an_unexpected_error_before_writing_says_nothing_was_written_once`. Mutaciones R1a, R1b: muertas.
- [x] 9.2 Dos ficheros de migración con un número: `migrate` saltaba el segundo sin decirlo. Ahora los rechaza (`MigrationError`) sin aplicar nada. Tests: `test_the_shipped_migrations_have_one_file_per_number`, `test_two_migrations_with_one_number_are_refused`. Mutación R2: muerta.
- [x] 9.3 (baja) El perdedor de dos `/undo` a la vez quedaba `write_failed` sin objetivo y `not_asked`. Ahora el `IntegrityError` del índice único da `already_undone` (código cerrado nuevo, en la `CHECK` de 015), aprobación `granted` y la escritura deshecha en la fila. Test: `test_the_loser_of_two_undos_is_recorded_as_approved_and_already_undone`. Mutación R3: muerta.
- [x] 9.4 (baja) El tope de la copia (`+ 4096`) rechazaba una copia legítima: fichero de 256 KiB y ruta larga no ASCII (`\uXXXX`). Ahora sale de la fórmula del escritor: base64 del tope + 12 bytes por carácter de `MAX_PATH_CHARS` + margen. Test: `test_a_pre_image_of_a_file_at_the_cap_with_a_long_accented_path_is_read_back`. Mutación R4: muerta.
- [x] 9.5 (baja) `check_lines` rechazaba restaurar líneas con tabulador, NFD o bidi, que son bytes que el fichero ya tenía. Regla elegida: las líneas que vuelven se escriben tal cual; la caja las muestra con `<U+XXXX>` y la cabecera lo dice; `check_text` sigue (ninguna credencial). Test: `test_a_returning_line_with_a_tab_is_written_back_and_shown_visible` (falló con `invisible_in_content` antes).
- [x] 9.6 (baja) `workspace_busy` era un `UsageError` sin fila. Ahora es código cerrado de `UNDO_CODES` (y de la `CHECK`) con su fila `refused`. Test: `test_undo_while_a_plan_is_in_course_is_a_closed_refusal_with_its_row`. Mutación R6: muerta.
- [x] 9.7 Endurecimiento: `old_bytes` de la fila igual al tamaño de la copia y `new_bytes` igual al fichero actual, antes de la caja; si no, `pre_image_invalid`. Test: `test_a_write_row_whose_sizes_disagree_with_its_copy_opens_no_box[old_bytes|new_bytes]`. Mutaciones R7a, R7b: muertas.
- [x] 9.8 Las 12 mutaciones de 5.1 otra vez tras los arreglos: 11 muertas, M11 sobrevive como estaba documentado.

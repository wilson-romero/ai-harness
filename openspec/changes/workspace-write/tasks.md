# Tasks

Leyenda: **oráculo** = qué dice SÍ; **control negativo** = la mutación con la que ese oráculo tiene que decir NO antes de marcar la tarea; **recibo** = lo que se pega aquí al marcarla. Sin recibo, no se marca `[x]`.

## 1. Premisas

- [x] 1.1 Medir lo que el diseño da por hecho sobre `origin/develop` = `1f8b275`: herramientas de `TOOLS`, `string_refusal` de `\t`, U+2028 y U+202E, `MAX_CONTENT_BYTES` y `FILE_MAX_BYTES`. Hecho: las cifras de `proposal.md` con su recibo.
  - Recibo (script en el directorio temporal de la sesión, `PYTHONPATH=. uv run --frozen python`): `TOOLS` = `['list', 'read']`; `string_refusal` de `\t`, U+2028 y U+202E = `invisible_character` las tres, de `"ok = 1"` = `None`; `MAX_CONTENT_BYTES` = 32768; `FILE_MAX_BYTES` = 262144.
- [x] 1.2 Comprobar que la migración 012 está libre. Oráculo: `ls harness/storage/migrations/` y `git ls-tree` de las ramas remotas sin ninguna `012_*`.
  - Recibo: en `origin/develop` las migraciones van de `001` a `011` y `013`; `git ls-tree -r --name-only origin/<rama> harness/storage/migrations/` en cada rama remota: ninguna `012_*` (2026-11-28). `tests/unit/test_storage.py` y `tests/unit/test_workspace_audit.py` cambian solo para añadir el 12.

## 2. Núcleo: preparar y aplicar (`harness/workspace/write.py`)

- [x] 2.1 Tests que fallan primero (`tests/unit/test_workspace_write.py`, `tests/security/test_workspace_write_confinement.py`): crear, `exists`, `name_collision`, `parent_missing`, `edit` único, `no_match`, `ambiguous_match`, `no_change`, `not_read`, `changed_since_read`, `hidden_target`, nombres prohibidos, `..`, enlace, enlace duro, contenido con tabulador, bidi, credencial, `too_large`, `diff_too_large`, CRLF, BOM, sin salto final, `read_only`, modo, `changed_since_prepare` (con la caja abierta y para un `write` cuyo nombre aparece), `target_busy` sin temporales, relectura `uncertain`, hash por campo. Oráculo: salida de pytest con los fallos antes de la implementación.
  - Recibo: escritos antes de `harness/workspace/write.py`; la primera ejecución dio `ModuleNotFoundError: No module named 'harness.workspace.write'` en la recogida de los dos ficheros (fallan todos). El orden se rompió en una cosa: los tests de la copia previa (2.3) se escribieron después de `write.py`, junto con `undo.py`.
- [x] 2.2 Implementación hasta que pasan. Oráculo: pytest de los dos ficheros en verde.
  - Recibo: `52 passed` (los dos ficheros, antes de 2.3); con la copia previa, `tests/unit/test_workspace_write.py` `39 passed` (commit `864404b`).
- [x] 2.3 Copia previa (`harness/workspace/undo.py`): fichero privado con el contenido anterior, las 20 últimas. Oráculo: test con el modo 0600 (omitido por capacidad donde no hay bits POSIX) y el tope.
  - Recibo: `test_the_pre_image_is_kept_before_publishing_and_is_owner_only` (los bytes del disco siguen siendo los viejos cuando se guarda; 0600 y 0700), `test_a_new_file_keeps_the_mark_that_it_did_not_exist`, `test_a_pre_image_that_cannot_be_saved_writes_nothing` (`write_failed`, ni cambio ni temporales) y `test_only_the_last_pre_images_are_kept` (25 → 20).

## 3. Plan y conversación

- [x] 3.1 Tipo `lines` (solo en la tabla interna), `mixed_plan`, pasos de escritura del servidor interno, catálogo de `/plan`. Oráculo: tests del lector del plan y de la lista local (`lines` rechazado al cargar; escritura MCP sigue `write_not_allowed`).
  - Recibo: `tests/unit/test_workspace_write_shell.py`: `test_a_write_step_is_read_as_a_write_never_by_rule`, `test_a_plan_mixing_reads_and_writes_is_refused`, `test_agents_view_has_no_write_tool`, `test_plans_catalogue_offers_the_two_writes_only_when_asked`, `test_the_gateway_never_runs_a_write_even_if_asked_directly`, `test_a_local_list_cannot_declare_a_lines_argument` (`reserved_argument_type`). Los tests de `write_not_allowed` de `tests/unit/test_mcp_plan.py` siguen pasando sin cambios; `test_every_reason_has_a_case` cuenta `mixed_plan` con el test de arriba.
- [x] 3.2 `/plan` con `workspace.write` y `workspace.edit`: una caja por fichero, aprobar escribe, rechazar no, caducada no, Ctrl+C no, `auto_read` nunca, registro de lecturas. Oráculo: tests de `tests/unit/test_workspace_write_shell.py`.
  - Recibo: `test_plan_reads_then_edits_with_the_exact_diff_and_one_box` (lee en un `/plan`, edita en otro; la caja muestra `-`/`+` y el aviso; `plan_runs` `completed`), `test_an_edit_of_a_file_not_read_in_this_session_is_refused`, `test_a_rejected_box_writes_nothing`, `test_a_write_plan_asks_each_file_and_stops_at_the_first_not_written`, `test_a_box_answered_after_it_expired_writes_nothing`, `test_ctrl_c_at_the_box_writes_nothing`, `test_no_answer_at_the_box_writes_nothing`, `test_the_auto_read_rule_never_approves_a_write`, `test_a_write_holding_a_credential_is_refused_before_any_box` (lo para el lector del plan, `credential_in_plan`).
- [x] 3.3 `/agent`: un plan con escrituras no escribe nada y para el bucle. Oráculo: test con el Mock y `HARNESS_AUTO_READ` activo.
  - Recibo: `test_agent_cannot_write_even_when_the_model_asks` (el bucle lee y luego pide un `edit`: `tool_not_allowed`, ninguna caja, el fichero igual, ninguna fila en `workspace_writes`) y `test_a_plan_of_writes_inside_a_loop_is_refused_even_with_a_writer` (la segunda capa: `writes_only_in_plan`, el escritor nunca se llama). El test de B2 `test_a_hostile_readme_can_only_propose_and_its_proposals_are_refused` sigue pasando sin cambios.

## 4. CLI

- [x] 4.1 `main.py workspace write|edit` con la caja y el código tecleado. Oráculo: tests de integración (salidas 0/1/2, sin terminal no se escribe, `--read-sha256` obligatorio y comprobado).
  - Recibo: `tests/integration/test_workspace_write_cli.py`, 7 tests: crear con la caja en stderr y stdout vacío (0), `exists` (1), `--read-sha256` equivocado `changed_since_read` y bueno escribe (1 y 0), sin terminal `undecided` (1), rechazo sin texto en la base de datos (1), tabulador `invisible_in_content` (1), `--read-sha256 abc` (2).

## 5. Auditoría

- [x] 5.1 Migración 012 `workspace_writes` y las filas de `tool_calls`. Oráculo: `SELECT` tras un `write` aplicado, uno rechazado y uno refusado; ninguna columna de texto con la ruta ni la línea centinela; el `CHECK` igual a la lista de códigos; recuperación de una fila `applying` sin dueño a `uncertain`.
  - Recibo: `tests/unit/test_workspace_write_audit.py` (5 tests: el `CHECK` de `code` igual a `WRITE_RESULT_CODES`; `path_hmac` de 64 y la ruta en ninguna columna; `applied` exige `ok`; `applying` con su cerrojo tomado no se toca y sin él pasa a `uncertain`/`interrupted`; `finish_write`). La línea centinela, en `test_a_rejection_writes_nothing_and_the_audit_holds_no_text` (bytes de la base de datos).

## 6. Decisiones del dueño

- [ ] 6.1 Confirmar o cambiar las decisiones 1–10 de `design.md` («Decisiones del dueño»). Hecho: cada una dice «tomada por el dueño el …».
  - Estado: **pendientes del dueño**. Implementadas con la opción más segura y fina:
    1. `write` no crea carpetas (`parent_missing`).
    2. `/agent` no escribe: su vista no tiene las escrituras y un plan de escrituras en el bucle se rechaza (`writes_only_in_plan`).
    3. Una credencial en el contenido nuevo se rechaza; nunca se enmascara.
    4. En la CLI, «leído» se prueba con `--read-sha256` (al menos 12 caracteres), sin identidad.
    5. Tras el primer cambio no escrito de un plan, los siguientes no se preparan ni se preguntan.
    6. Copia previa en `HARNESS_DATA_DIR/workspace-undo/<call_id>.json`, privada, las 20 últimas.
    7. Sin tabuladores ni `\r` en lo que se escribe, también desde la CLI (un Makefile no se puede editar en sus líneas con tabulador).
    8. Sin `replace_all`.
    9. Fila nueva SEC-16 (estado `parcial`: Windows NOT RUN y la ventana de la deuda 18).
    10. Sin cerrojo entre procesos.

## 7. Verificación, documentación y demo

- [x] 7.1 Mutaciones: una por propiedad de seguridad (ruta que sale, enlace o enlace duro, nombre prohibido, escribir sin aprobar, mostrado ≠ escrito, editar sin leer o cambiado, pisar con `write`, aprobación por regla o en `/agent`). Recibo: tabla con el test que mata cada una.
  - Recibo: un script del directorio temporal de la sesión aplica cada mutación al fichero del árbol, ejecuta `pytest -x` de los tests nombrados y restaura los bytes (`git diff` vacío después). Las 11, muertas:

    | Mutación | Test que falla |
    |---|---|
    | M1 sin `check_relative` en `writable_parts` (ruta que sale) | `tests/security/test_workspace_write_confinement.py::test_a_write_outside_the_rules_is_refused_and_nothing_changes[../fuera.txt-dot_component]` |
    | M2 sin `check_names` (nombre prohibido) | `tests/security/test_workspace_write_confinement.py::test_a_write_outside_the_rules_is_refused_and_nothing_changes[.env-denied_name]` |
    | M3 sin la identidad de la carpeta antes de publicar (cambiada por un enlace) | `tests/security/test_workspace_write_confinement.py::test_a_folder_swapped_for_a_link_before_publishing_is_refused` |
    | M4 `st_nlink > 1` → `> 99` en `paths.py` (enlace duro) | `tests/security/test_workspace_write_confinement.py::test_a_file_with_a_second_hard_link_is_not_edited` |
    | M5 sin la rama «no concedida» de `run_change` (escribir sin aprobar) | `tests/unit/test_workspace_write_shell.py::test_a_rejected_box_writes_nothing` |
    | M6 sin recalcular el diff al aplicar (mostrado ≠ escrito) | `tests/unit/test_workspace_write.py::test_what_is_applied_must_be_what_was_shown` |
    | M7 sin `reads.check` (editar sin leer o cambiado) | `tests/unit/test_workspace_write.py::test_a_file_not_read_is_not_edited` |
    | M8 sin el «el nombre existe» de `_new_name` (pisar con `write`) | `tests/unit/test_workspace_write.py::test_write_never_overwrites_an_existing_file` |
    | M9 la vista de `/agent` con escrituras | `tests/unit/test_workspace_write_shell.py::test_agent_cannot_write_even_when_the_model_asks` |
    | M10 `approve_and_run` sin el rechazo dentro del bucle | `tests/unit/test_workspace_write_shell.py::test_a_plan_of_writes_inside_a_loop_is_refused_even_with_a_writer` |
    | M11 un plan de escrituras va a la regla o a la caja del plan (aprobación por regla) | `tests/unit/test_workspace_write_shell.py::test_plan_reads_then_edits_with_the_exact_diff_and_one_box` |

    Con M8 el fichero no se pisa igualmente (`os.link` no sobrescribe): el test falla porque el código es `name_collision` en lugar de `exists`. Con M9 o M10 solos sigue sin escribirse nada (la otra capa): cada test mata su capa.
- [x] 7.2 Portabilidad: `tests/unit/test_portability.py` pasa (sin `sys.platform` ni `os.name` en `harness/workspace`, todo `os.open` con `O_BINARY`).
  - Recibo: `grep -rn "sys.platform\|os.name" harness/workspace/` vacío; `tests/unit/test_portability.py` en verde (con los tests de escritura, `89 passed`). `write.py` y `undo.py` abren con `getattr(os, "O_BINARY", 0)` y `O_NOFOLLOW` por capacidad.
- [x] 7.3 Documentación: `SECURITY.md`, fila SEC-16 en `sec-matrix.md` y `sec-states.json`, `scripts/check_sec_matrix.py`, `known-debt.md`, runbook «Probar escribir y editar», plan por cortes y plan por hitos. Oráculo: `check_sec_matrix.py` y `check_public_safety.py` pasan.
  - Recibo: `sec-matrix: PASS (16 rows, 284 tests)`; `ROW_IDS` hasta SEC-16 y sus dos tests ajustados; deuda conocida 18; runbook «Probar escribir y editar (tramo B3)» y dos casos más para Windows; `SECURITY.md` con su apartado; el Corte 12 y el paso 2.2 dicen «en rama, sin fusionar».
- [x] 7.4 Tanda sin Edge sobre el SHA final, `openspec validate --all --strict` y las comprobaciones de `scripts/verify.sh` salvo la batería de Edge. Recibo: las líneas de resultado.
  - Recibo (macOS, 2026-11-28): la primera tanda dio 12 fallos de tests que contaban 15 filas SEC o las migraciones sin la 012 (`tests/unit/test_check_sec_matrix.py`, `tests/unit/test_response_mode.py`), corregidos en `54fc84f`. Sobre `54fc84f`: `caffeinate -i uv run pytest -m "not edge and not copilot" -q -p no:cacheprovider` → `3087 passed, 247 deselected in 463.16s`. Después solo cambian `scripts/demo_hardening.py` (16 filas), un docstring de `scripts/check_sec_matrix.py` y este fichero. Sobre `e29130a`: `sec-matrix: PASS (16 rows, 284 tests)`; `openspec validate --all --strict --no-interactive` → `32 passed, 0 failed`; `public-safety: PASS`; `uv lock --check` sin cambios; demos `demo: PASS` (workspace_write, workspace, code_mode, code_mode_loop, mcp_gateway, interactive_shell, session_core, hardening, skill_engine, project_memory, architecture_skills, mvp_without_ea). No se ejecutó la batería de Edge ni `demo_copilot_provider.py` (Edge).
- [ ] 7.5 Windows (confirmación opcional, no puerta). Estado: NOT RUN. Órdenes en `docs/runbook/workspace-tools.md` («Windows»).
- [x] 7.6 Demo del tramo: `uv run python scripts/demo_workspace_write.py` en una carpeta temporal con datos sintéticos: crea, lee, edita con la caja aprobada y comprueba el SHA-256; rechaza `..`, el enlace, `.env`, `.github/…`, editar sin leer, el `write` sobre un fichero que existe, la caja rechazada y `/agent`. Termina en `demo: PASS`. Estado: PASS, FAIL, NOT RUN o BLOCKED, con el SHA.
  - Recibo: **PASS** en macOS sobre `e29130a` (`demo: PASS`, sin pasos omitidos). La parte 1 corre `main.py` como subproceso, sin terminal: la caja sale por stderr y no se escribe; ocho NO por la CLI (`exists`, `dot_component`, `denied_name`, `denied_component`, `hidden_target`, `changed_since_read`, `link`, `hard_link`) con el árbol igual por SHA-256. La parte 2, la conversación con el Mock: NO a editar sin leer, a la caja rechazada y a `/agent`; SÍ a leer y editar con la caja (diff exacto) y a crear `docs/nota.md`; la auditoría sin ruta ni texto y dos copias previas. El fichero cambiado con la caja abierta y la caja caducada están en los tests (`test_a_file_changed_while_the_box_is_open_is_not_written`, `test_a_box_answered_after_it_expired_writes_nothing`), no en la demo.

## 8. Revisión independiente de `1adfc1f` (2026-11-28)

Nada salió de la carpeta, nada se escribió sin una caja aprobada y `/agent` nunca escribió. Ocho hallazgos; cada test se vio fallar sobre el código de `1adfc1f` antes del arreglo (18 fallos de `tests/unit/test_workspace_write_review.py` en la primera ejecución) y cada arreglo tiene su mutación, que lo hace fallar otra vez (script del directorio temporal de la sesión: aplica, ejecuta el test, restaura los bytes). Las 11 mutaciones de 7.1 se volvieron a ejecutar sobre el código arreglado: todas muertas.

- [x] 8.1 (ALTO) Un cambio del salto final se escribía con el diff vacío y la cabecera al revés. Arreglo: `harness/workspace/write.py` `render_diff` (línea 272) compara líneas con su fin de línea y escribe `\ No newline at end of file` como git; `final_newline` sale de la vista nueva (400) y la cabecera dice `antes -> después` (`write_flow.header_lines`); un diff vacío es `no_change` (395). Tests: `tests/unit/test_workspace_write_review.py::test_an_edit_never_removes_the_final_newline_unseen`, `::test_an_edit_that_adds_the_final_newline_shows_it`, `::test_a_diff_that_changes_the_final_newline_says_so_like_git`, `::test_an_empty_diff_is_never_a_box`. Mutaciones: sin la marca (R1a), el salto final de la vista vieja (R1b), sin `no_change` del diff vacío (R1c): muertas.
- [x] 8.2 (MEDIO) Una línea del cuerpo que empieza por `--- ` o `+++ ` se tomaba por cabecera. Arreglo: solo las dos primeras líneas y las `@@ … @@` de difflib son cabecera (`render_diff` y `_counts`, 272 y 298). Tests: `::test_lines_that_look_like_headers_are_counted_and_made_visible`, `::test_a_deleted_dash_dash_line_is_counted_as_removed`. Mutación R2 (cabecera por prefijo): muerta.
- [x] 8.3 (MEDIO) Contenido hostil tumbaba la sesión (`assert`). Arreglo: el `assert` es un `WorkspaceRefused` (292) y `write_flow.run_change` (104, 115, 186) recoge cualquier error imprevisto: antes de publicar, fila `refused`/`write_failed`; publicando, `uncertain`; la conversación sigue. Tests: `::test_a_hostile_old_line_is_shown_visible_and_never_raises` (U+202E, ESC, tabulador en una línea `-- ` borrada), `::test_an_unexpected_error_in_a_change_closes_its_rows`. Mutación R3 (sin el `except`): muerta. El `raise` de la línea 292 no tiene mutación propia: `visible` no deja nada que lo dispare (defensa en profundidad).
- [x] 8.4 (BAJO) `edit` sustituía una subcadena. Arreglo: `_replace_block` (404) busca bloques de líneas completas, contando los que se solapan; el resto del fichero no cambia, así que las líneas añadidas son exactamente `new_lines`, que ya pasan `check_lines`. Tests: `::test_edit_matches_whole_lines_only`, `::test_overlapping_blocks_count_as_two_matches`, `::test_the_first_and_last_lines_match_too`. Mutaciones R4a (subcadena) y R4b (sin solapes): muertas. Los tests anteriores que editaban `def greet` como subcadena citan ahora la línea entera.
- [x] 8.5 (BAJO) El temporal de un proceso matado quedaba en la carpeta. Arreglo: `sweep_temps` (524), en cada escritura de ese fichero, borra sus temporales (nombre exacto, fichero regular con un enlace) de más de 60 s; uno más joven puede ser otra escritura en curso y se deja. Tests: `::test_a_stale_temporary_of_the_same_file_is_swept_at_the_next_write`, `::test_a_fresh_temporary_is_left_alone`. Mutaciones R5a (sin barrido) y R5b (sin la edad): muertas. Hasta esa escritura, `list` y `read` lo muestran (deuda conocida 18).
- [x] 8.6 (BAJO) `edit` conservaba setuid/setgid. Arreglo: `S_IMODE & 0o777` (400) y la cabecera lo dice. Test: `::test_setuid_and_setgid_bits_are_dropped` (se omite sin bits POSIX). Mutación R6: muerta.
- [x] 8.7 (BAJO) Ficheros que se ejecutan solos. Decisión del dueño 11 (la opción segura y fina): se rechazan `*.pth`, `sitecustomize.py`, `usercustomize.py` y lo que esté bajo `site-packages/`/`dist-packages/` (`auto_run_target`, 226; código nuevo en `codes.py` y en el `CHECK` de 012). El aviso de la caja nombra el Python de un entorno virtual. Test: `::test_files_python_runs_by_itself_are_refused`. Mutación R7: muerta.
- [x] 8.8 Documentación: el comentario de `tests/unit/test_mcp_plan.py` cita `tests/unit/test_workspace_write_shell.py`; el comentario de `013_loops.sql` (y el de `011`) que reserva el 012 para otra rama **no se toca** (`migrate` no comprueba sumas, pero son migraciones ya en `develop` y su texto no cambia el esquema): lo corrige este apunte; la copia previa de una publicación rechazada y `--read-sha256` como bloqueo optimista están en `SECURITY.md` y en la deuda conocida 18; decisión 12 (setuid) en `design.md`.
- [x] 8.9 Comprobación pedida, sin defecto encontrado: la caja de la pantalla completa con un diff largo (150 líneas) no deja aprobar mientras arma ni mientras la última fila está oculta; con `End`, sí. Test: `tests/unit/test_workspace_write_tui.py::test_a_long_diff_arms_late_and_approves_only_once_its_end_is_shown` (pasó al escribirlo: el guardia es el de `approval-buttons`, compartido).


## 9. Fusión de `develop` en `3119acf` (carpeta de arranque por defecto, 2026-11-28)

`develop` trajo la carpeta en la que arrancó `chat` como carpeta de trabajo por defecto (workspace-tools B2-10), la caja de consentimiento de envío `/2` y la migración 014. La fusión no tuvo conflictos de texto.

- [x] 9.1 Orden de migraciones: `migrate` aplica cada versión que falta mirando su propia fila de `schema_migrations`, no la última, así que la 012 entra en una base que ya tiene 013 y 014. Lo cubre `tests/unit/test_workspace_write_audit.py::test_012_applies_on_a_database_that_already_has_014` (en verde tras la fusión).
- [x] 9.2 Interacción sin conflicto de texto: la carpeta de arranque pasa por el mismo `workspace.choose`/`check_root` que `/workspace PATH`, así que escribir sigue pidiendo una carpeta aceptada, una caja con el diff exacto por fichero, y `/agent` sigue sin herramienta de escritura. La línea de arranque decía solo «can read it»; ahora anuncia también que `/plan` puede proponer `workspace.write` y `workspace.edit`, como `/workspace PATH` (y el runbook la copia). Tests nuevos en `tests/unit/test_workspace_write_shell.py`: `test_the_launch_folder_says_plan_may_propose_writes`, `test_a_launch_folder_write_still_asks_one_exact_diff_box_per_file`, `test_a_refused_launch_folder_offers_no_write`, `test_agent_cannot_write_in_the_launch_folder`.
  - Recibo (macOS): tests de workspace, escritura, arranque, almacenamiento y `/agent` → `264 passed`; `openspec validate` de `workspace-write` y `workspace-tools` válidos; `scripts/demo_workspace_write.py` → `demo: PASS`.

## 10. Windows run 14 (C): un `--from` con CRLF

- [x] 10.1 En Windows, `Path.write_text("…\n")` escribe CRLF; los tests y la demo creaban así el fichero de `--from` y la orden lo rechazaba con `invisible_in_content` y un mensaje que no hablaba de fines de línea (5 fallos y `demo_workspace_write` FAIL). Los tests y la demo escriben ahora con `newline="\n"`.
  - Oráculo: `tests/integration/test_workspace_write_cli.py` y `scripts/demo_workspace_write.py` (`demo: PASS` en macOS); en Windows, NOT RUN.
- [x] 10.2 Producto: si una línea nueva se rechaza solo por un `\r` final (todas las demás pasan sin él), el código sigue siendo `invisible_in_content` y el detalle nombra CRLF y dice que se guarde con LF. Cualquier otro carácter rechazado, un `\r` dentro de una línea o dos `\r` seguidos conservan el mensaje de siempre. No se convierte nada.
  - Oráculo: `tests/unit/test_workspace_write.py::test_crlf_line_ends_are_refused_with_a_reason_that_names_them`, `::test_any_other_invisible_character_keeps_the_plain_refusal`, `::test_crlf_with_a_credential_or_a_non_nfc_line_is_not_called_crlf` y `tests/integration/test_workspace_write_cli.py::test_a_crlf_source_is_refused_with_a_reason_that_names_crlf`; la demo añade el NO «write a file with CRLF line ends».
  - Control negativo: mutantes en una copia (sin la rama CRLF; la rama sin mirar las demás líneas; la rama que acepta), los tres muertos.
- [x] 10.3 Decisión del dueño (revisión de #80): un `--from` con CRLF para un fichero nuevo sigue rechazado con el mensaje claro; no se acepta ni se convierte.
- [x] 10.4 Revisión de #80: el mensaje dice lo que el fichero tiene, a partir de sus bytes: un BOM con CRLF (lo que escribe PowerShell 5.1), un CR suelto sin LF y fines mezclados ya no se llaman «CRLF» sin más. El veredicto y el código son los de antes para cada entrada.
  - Oráculo: `tests/unit/test_workspace_write.py::test_the_file_s_bytes_say_which_line_ends_and_bom_it_has`, `::test_the_verdict_and_its_code_are_those_of_before` (17 entradas comparadas con la regla de antes) y `tests/integration/test_workspace_write_cli.py::test_a_crlf_source_is_refused_with_a_reason_that_names_crlf` (cuatro ficheros).
  - Control negativo: mutantes en una copia (sin el BOM; un CR suelto contado como CRLF; sin fines mezclados; la CLI que cambia el código), todos muertos.

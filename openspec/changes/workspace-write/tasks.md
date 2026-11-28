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
    9. Fila nueva SEC-16 (estado `parcial`: Windows NOT RUN y la ventana de la deuda 17).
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
  - Recibo: `sec-matrix: PASS (16 rows, 284 tests)`; `ROW_IDS` hasta SEC-16 y sus dos tests ajustados; deuda conocida 17; runbook «Probar escribir y editar (tramo B3)» y dos casos más para Windows; `SECURITY.md` con su apartado; el Corte 12 y el paso 2.2 dicen «en rama, sin fusionar».
- [x] 7.4 Tanda sin Edge sobre el SHA final, `openspec validate --all --strict` y las comprobaciones de `scripts/verify.sh` salvo la batería de Edge. Recibo: las líneas de resultado.
  - Recibo (macOS, 2026-11-28): la primera tanda dio 12 fallos de tests que contaban 15 filas SEC o las migraciones sin la 012 (`tests/unit/test_check_sec_matrix.py`, `tests/unit/test_response_mode.py`), corregidos en `54fc84f`. Sobre `54fc84f`: `caffeinate -i uv run pytest -m "not edge and not copilot" -q -p no:cacheprovider` → `3087 passed, 247 deselected in 463.16s`. Después solo cambian `scripts/demo_hardening.py` (16 filas), un docstring de `scripts/check_sec_matrix.py` y este fichero. Sobre `e29130a`: `sec-matrix: PASS (16 rows, 284 tests)`; `openspec validate --all --strict --no-interactive` → `32 passed, 0 failed`; `public-safety: PASS`; `uv lock --check` sin cambios; demos `demo: PASS` (workspace_write, workspace, code_mode, code_mode_loop, mcp_gateway, interactive_shell, session_core, hardening, skill_engine, project_memory, architecture_skills, mvp_without_ea). No se ejecutó la batería de Edge ni `demo_copilot_provider.py` (Edge).
- [ ] 7.5 Windows (confirmación opcional, no puerta). Estado: NOT RUN. Órdenes en `docs/runbook/workspace-tools.md` («Windows»).
- [x] 7.6 Demo del tramo: `uv run python scripts/demo_workspace_write.py` en una carpeta temporal con datos sintéticos: crea, lee, edita con la caja aprobada y comprueba el SHA-256; rechaza `..`, el enlace, `.env`, `.github/…`, editar sin leer, el `write` sobre un fichero que existe, la caja rechazada y `/agent`. Termina en `demo: PASS`. Estado: PASS, FAIL, NOT RUN o BLOCKED, con el SHA.
  - Recibo: **PASS** en macOS sobre `e29130a` (`demo: PASS`, sin pasos omitidos). La parte 1 corre `main.py` como subproceso, sin terminal: la caja sale por stderr y no se escribe; ocho NO por la CLI (`exists`, `dot_component`, `denied_name`, `denied_component`, `hidden_target`, `changed_since_read`, `link`, `hard_link`) con el árbol igual por SHA-256. La parte 2, la conversación con el Mock: NO a editar sin leer, a la caja rechazada y a `/agent`; SÍ a leer y editar con la caja (diff exacto) y a crear `docs/nota.md`; la auditoría sin ruta ni texto y dos copias previas. El fichero cambiado con la caja abierta y la caja caducada están en los tests (`test_a_file_changed_while_the_box_is_open_is_not_written`, `test_a_box_answered_after_it_expired_writes_nothing`), no en la demo.

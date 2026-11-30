# Matriz SEC

Estado de cada propiedad de seguridad SEC-01..SEC-15 del plan maestro (`docs/plan/AI-HARNESS-PLAN-v0.4.md` §14), más SEC-16 (escritura en la carpeta de trabajo, `workspace-write`, 2026-11-28) y SEC-17 (ejecución de órdenes en la carpeta de trabajo, `code-run`, 2026-11-29), sobre lo que hay en `develop`. Rellenada el 2026-11-25 sobre `develop` = `ee550b6` (igual a `v0.2.0`) y actualizada el 2026-11-27 tras mergear `develop` = `57c413d` (versión 0.2.1, la conversación, la pantalla completa, el proveedor de Copilot Web, las correcciones de paridad con Windows y `prompt-economy`) y tras corregir los hallazgos de la revisión de seguridad del 2026-11-27 (`openspec/changes/hardening/tasks.md`, grupo 5). Lo que vive en ramas sin mergear se marca `pendiente de merge` y no se describe.

Este documento no repite el [`README.md`](../../README.md) ni [`SECURITY.md`](../../SECURITY.md): cita capacidades, requisitos y tests. La deuda conocida está en [`known-debt.md`](known-debt.md).

## Cómo leerla

Cada fila tiene los mismos campos:

- **Propiedad:** lo que se promete, en una frase.
- **Estado:** uno de `cubierto`, `parcial`, `pendiente de merge`, `no cubierto` o `BLOCKED`. `cubierto` quiere decir que la propiedad, tal como está escrita aquí (no la del plan maestro, si es más amplia), la prueba al menos un test de los citados en macOS. `parcial`: una parte la prueba un test y otra no existe todavía o no se prueba. `BLOCKED`: depende de Enterprise Architect, en pausa desde el 2026-11-25.
- **Requisitos:** la spec y el nombre exacto del requisito. Las capacidades archivadas están en `openspec/specs/`; las de changes mergeados sin archivar (`skill-engine`, `mcp-gateway`, `architecture-skills-llm`), en `openspec/changes/<change>/specs/`.
- **Tests:** identificadores de pytest. Un test parametrizado se cita por su función (vale cualquiera de sus casos) o por un caso exacto (`fichero::test[caso]`), que tiene que existir tal cual.
- **Control negativo:** dónde se vio fallar el test con la propiedad rota: el recibo de un `tasks.md` (change y tarea) o la mutación de la tabla de abajo.
- **Windows:** qué se sabe de esa fila en Windows.
- **Límites:** lo que la fila NO prueba.

`scripts/check_sec_matrix.py` (en `scripts/verify.sh`) falla si falta o sobra una fila; si un estado no es de la lista o no es el fijado para esa fila en [`sec-states.json`](sec-states.json) (cambiar un estado exige dos ediciones); si una fila `cubierto` o `parcial` no cita tests o cita uno dos veces; si un identificador de test que aparece en cualquier parte del documento (listas, tabla de mutaciones, controles negativos, límites) no lo recoge `pytest --collect-only`; si un test citado está marcado `skip` o `xfail`, o se puede omitir y el campo `Windows` de su fila no dice que se omite; o si un requisito citado no está en su spec. **No comprueba que un test pruebe lo que dice la fila**: sustituir los tests de una fila por otro test que existe pasa la comprobación, y un test citado por su función sigue valiendo aunque se borren casos mientras quede uno. Eso lo sostienen el control negativo citado, la tabla de mutaciones y la revisión del documento.

## Windows: lo que se sabe

Los campos `Windows` de cada fila describen `develop` = `57c413d` y, donde lo dicen, la tercera ejecución, sobre `develop` = `a9c51fe` (2026-11-27).

- En un PC personal con Windows, sobre `develop` = `57c413d`, la batería sin los tests de navegador (`-m "not edge and not copilot"`) dio 1592 pasados, 17 omitidos y 1 fallo: `tests/integration/test_mcp_cli.py::test_a_tool_that_never_ends` venció su plazo con la máquina cargada y pasó 5 de 5 veces ejecutado solo. Todos los scripts de demo terminaron en `demo: PASS`. Los tests con marca `edge` (Edge real contra el chat sintético) **no se ejecutaron** (NOT RUN, falta de disco). El detalle de qué 17 tests se omitieron no está en el repositorio: cuando una fila dice que un test pasó en Windows, se refiere a esa ejecución y solo a los tests sin marca `edge` que no se omiten por capacidad (abajo).
- Segunda ejecución, sobre `develop` = `79cde60` (2026-11-27, Windows 11): la batería sin navegador dio 5 fallos y la de Edge 1. Fallaron los dos tests de bloqueo con una carpeta en la ruta (`PermissionError` de `harness/storage/private.py`; `hardening` 8.1), el de lo escrito por adelantado en la caja (SEC-12; `approval-buttons` 7.1), dos casos de `tests/unit/test_shell_tui_grid.py` por carga (`approval-buttons` 7.2) y, con Edge, el del perfil abierto en otro Edge (`copilot-web-provider` 9.1). Las correcciones (`bugfix/windows-parity-2`) se sostienen en Windows en la tercera ejecución.
- Tercera ejecución, sobre `develop` = `a9c51fe` (2026-11-27, Windows 11), con todo lo de `feature/hardening` ya mergeado:
  - sin navegador, 2321 pasados y 3 fallos; con Edge, 188 pasados y 1 fallo. El número de omitidos no se anotó: como arriba, «pasó en Windows» vale solo para los tests que no se omiten por capacidad;
  - los fallos: un caso de `scripts/check_sec_matrix.py` con la recogida fuera de plazo (`PermissionError` al borrar su fichero temporal: el lanzador de uv deja vivo unos milisegundos al intérprete real; `hardening` 9.1), un test de la lista de completado que contaba todos los hilos del proceso (`command-completion` 9.1), un test de plazo del plan cuyo servidor sintético tarda unos 2,5 s en arrancar allí (lo corrige otra rama) y, con Edge, un caso de `response-mode` cuya primera pregunta no encontró la página lista a tiempo (`copilot-web-provider` 10.1; causa sin confirmar). Las correcciones de los tres primeros están en `bugfix/windows-parity-3`: NOT RUN en Windows;
  - las cuatro correcciones de la segunda ejecución se sostienen: `private_file` (también los dos `..._retried_then_raised`), el armado de la caja (sus tests pasaron en reposo y otra vez durante la batería completa, con una carga de CPU del 11 al 67 %), ningún `NoMatches` en tres ejecuciones de los tests de la rejilla, los bloques y la pantalla, y el perfil en uso, informado bien (`lock artefacts while open: ['lockfile']`);
  - `scripts/check_sec_matrix.py` → `sec-matrix: PASS` y las 10 demos, `demo: PASS`.
- El defecto de `v0.2.0` (la clave de los HMAC de argumentos MCP, `keys/mcp-args.key`, escrita sin modo binario y dañada en Windows) está corregido desde `0.2.1`: todo `os.open` del producto lleva `O_BINARY` (`tests/unit/test_portability.py::test_every_os_open_in_the_product_and_scripts_is_binary`). Los dos módulos de tests MCP que no se recogían en Windows se recogen desde `0.2.1` (`tests/unit/test_portability.py::test_tests_do_not_declare_posix_only_program_paths`).
- Los tests que dependen de una capacidad del sistema se omiten con un motivo visible cuando la cuenta no la tiene: crear enlaces simbólicos (`make_symlink` en `tests/conftest.py`), hacer ilegible una carpeta (`chmod 0`), los bits de permiso POSIX (`0600`/`0700` y el dueño de la lista MCP), `os.mkfifo` y `os.setsid`. Por eso **el rechazo de enlaces simbólicos, el informe de carpetas ilegibles y las comprobaciones de permisos están probados solo en macOS**. Las uniones de directorio (junctions) de Windows no las ejercita ningún test. En Windows los modos `0600`/`0700` no se usan y el harness no fija ni comprueba ACL.

## Comprobación por mutación (2026-11-25)

Para no repetir el error de un oráculo que pasa con la función quitada, se rompió a propósito una muestra de propiedades en una copia desechable (bajo `mktemp -d`) y se ejecutaron los tests citados. Todas las mutaciones de la tabla hicieron fallar el test que se nombra; restaurado el código, pasan. Las filas marcadas «revisión» son mutaciones de la revisión independiente del 2026-11-25 que sobrevivían con toda la batería en verde: el test que las mata se añadió entonces.

| SEC | Mutación en el producto | Test que falla |
|---|---|---|
| 01 | quitar el patrón `aws` de `harness/text/redaction.py` | `tests/unit/test_redaction.py::test_each_format_is_masked` (1 de 5 casos) |
| 02 | la clave foránea `(request_id, session_id)` de `messages` pasa a solo `request_id` (`001_initial.sql`) | `tests/security/test_session_isolation.py::test_cross_session_message_is_rejected_by_storage` |
| 03 | `neutralise_delimiters` devuelve el texto sin tocar | `tests/unit/test_memory_context.py::test_forged_marker_in_a_note` |
| 04 | `_file_skip_reason` deja de saltar los enlaces | `tests/security/test_vault_confinement.py::test_symlink_to_outside_file_ignored` |
| 05 | la política deja pasar las herramientas `write` | `tests/integration/test_mcp_cli.py::test_denied_calls_start_no_process` (el caso `write_requires_approval`) |
| 07 | la recuperación marca `failed` en lugar de `uncertain` | `tests/integration/test_recovery.py::test_killed_process_leaves_the_request_uncertain` |
| 07 | la reconciliación de un efecto interrumpido responde siempre `absent` | `tests/integration/test_skill_crash.py::test_killed_after_the_effect_is_not_applied_again` |
| 09 | `harness/cli.py` hace `bind` de un socket al importarse | `tests/integration/test_mcp_review.py::test_no_socket_is_created_by_the_harness_or_its_session_process` |
| 12 | el consumo acepta una aprobación ya `consumed` | `tests/unit/test_skill_approval.py::test_approval_reused` |
| 12 (revisión) | el consumo deja de comprobar `expires_at > ?` | `tests/unit/test_skill_approval.py::test_granted_approval_that_expires_while_the_effect_is_busy_is_not_consumed` (nuevo; antes no fallaba ninguno) |
| 12 (revisión) | el consumo deja de comprobar `proposal_hash = ?` | `tests/unit/test_skill_approval.py::test_approval_of_another_run` |
| 13 | una función con `path.write_text` en `harness/memory/search.py` | `tests/security/test_memory_no_writes.py::test_memory_package_has_no_copy_upload_or_write_path` |
| 14 | se admite cualquier fichero en las subcarpetas de un Skill | `tests/unit/test_skill_definition.py::test_invalid_fixtures` (`bad-helper`) |
| 14 (revisión) | `fullmatch` → `match` en el nombre de un fichero de contenido | `tests/unit/test_skill_definition.py::test_a_file_outside_the_closed_list_invalidates_the_skill[templates/draft.md.py]` (nuevo, y sus casos `.mdx` y `.md.sh`) |
| 14 (revisión) | se admite cualquier fichero en la raíz del Skill | `tests/unit/test_skill_definition.py::test_a_file_outside_the_closed_list_invalidates_the_skill[run.sh]` (nuevo, y el caso `helper.md`) |
| 15 | el límite de pasos se multiplica por 10 | `tests/unit/test_skill_definition.py::test_too_many_steps` |
| 15 | el límite de ficheros, de bytes totales o de entradas de un Skill se multiplica por 10 | `tests/unit/test_skill_definition.py::test_too_many_files`, `tests/unit/test_skill_definition.py::test_too_large_in_total`, `tests/unit/test_skill_definition.py::test_too_many_inputs` |
| 15 | el límite del prompt compuesto se multiplica por 10 | `tests/unit/test_skill_limits.py::test_prompt_too_large` |
| 15 | el límite de una entrada se multiplica por 10 (motor; `--input-file`) | `tests/unit/test_skill_engine.py::test_inputs_checked_before_the_run`; `tests/integration/test_skill_cli_run.py::test_input_file_too_large` |
| 05 | `re.fullmatch` → `re.match` en el `pattern` de un argumento | `tests/unit/test_mcp_policy.py::test_each_reason_in_its_order[pattern is a full match]` |
| 05 | el `max_length` de un argumento se multiplica por 10 | `tests/unit/test_mcp_policy.py::test_each_reason_in_its_order[too long]` |
| 05 | se admite un argumento no declarado | `tests/unit/test_mcp_policy.py::test_each_reason_in_its_order[undeclared argument]`, `tests/unit/test_mcp_policy.py::test_undeclared_argument_is_named_in_the_detail` |
| 05 | no se exige un argumento obligatorio | `tests/unit/test_mcp_policy.py::test_each_reason_in_its_order[missing required]` |
| 05 | un booleano vale como entero | `tests/unit/test_mcp_policy.py::test_each_reason_in_its_order[boolean for integer]` |
| 02 (revisión) | un proyecto se reconoce por subcadena de una etiqueta | `tests/unit/test_notes.py::test_a_project_named_inside_another_is_not_that_project` (nuevo; 3 casos fallan) |
| 02 (revisión) | un proyecto se reconoce por prefijo de `project_slug` | `tests/unit/test_notes.py::test_a_project_named_inside_another_is_not_that_project[project_slug: demo-alpha-2-demo-alpha]` (nuevo) |

No se mutaron SEC-08 ni SEC-10: su control negativo es el del recibo citado en la fila. La revisión independiente mutó SEC-01, 02, 05, 12, 14 y 15; **no mutó SEC-03, 04, 07, 08, 09, 10 ni 13**: para esas filas, las únicas mutaciones son las del autor de esta tabla.

## SEC-01 · Credenciales en logs/vault

**Propiedad:** una credencial con un formato conocido que llega en un texto leído del vault, en el resultado de una herramienta MCP, en el stderr de un servidor MCP, en la respuesta del proveedor o en la salida del modelo que valida un Skill no sale en claro hacia la terminal, el proveedor, SQLite, la auditoría, el log de stderr ni la nota que el harness escribe en el vault; los argumentos MCP se guardan solo como HMAC; de una sesión de Copilot no se guarda texto.
**Estado:** parcial
**Requisitos:**
- `openspec/specs/secret-redaction/spec.md` · Formatos conocidos enmascarados
- `openspec/specs/secret-redaction/spec.md` · Límite declarado de la redacción
- `openspec/specs/session-management/spec.md` · Auditoría sin contenido
- `openspec/changes/mcp-gateway/specs/secret-redaction/spec.md` · Resultados de herramientas enmascarados
- `openspec/changes/mcp-gateway/specs/tool-policy/spec.md` · Auditoría de cada decisión sin contenido
- `openspec/changes/architecture-skills-llm/specs/architecture-memory/spec.md` · Credenciales enmascaradas en la nota
- `openspec/changes/copilot-web-provider/specs/copilot-web-provider/spec.md` · Sin contenido real guardado
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Ficheros prohibidos por nombre
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Ficheros prohibidos por contenido o tamaño
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Misma auditoría
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Envío de lo leído de la carpeta
- `openspec/changes/workspace-search/specs/workspace-search/spec.md` · Lo que read rechaza se salta y se cuenta
- `openspec/changes/workspace-search/specs/workspace-search/spec.md` · Búsqueda en el plan y en el bucle como las lecturas
- `openspec/changes/workspace-search/specs/workspace-search/spec.md` · Auditoría de una búsqueda sin contenido
- `openspec/changes/workspace-search/specs/workspace-search/spec.md` · Un nombre con credencial no se compara con el patrón
- `openspec/changes/memory-remember/specs/memory-remember/spec.md` · Una credencial rechaza la nota
- `openspec/changes/memory-remember/specs/memory-remember/spec.md` · Auditoría de cada intento sin texto
**Tests:**
- `tests/unit/test_redaction.py::test_each_format_is_masked`
- `tests/security/test_audit_findings.py::test_a_gitlab_token_of_every_current_shape_is_masked`
- `tests/security/test_memory_hardening.py::test_hidden_credential_masked_in_context_and_sent_text`
- `tests/security/test_memory_hardening.py::test_credential_in_a_file_name_and_in_type`
- `tests/security/test_memory_hardening.py::test_credential_glued_to_an_escape_sequence_is_masked`
- `tests/unit/test_mcp_render.py::test_credentials_in_keys_and_nested_values_are_masked`
- `tests/integration/test_mcp_cli.py::test_a_leaky_result_is_cleaned_and_asks_for_nothing`
- `tests/integration/test_mcp_cli.py::test_audit_rows_never_hold_argument_values_or_result_text`
- `tests/integration/test_mcp_review.py::test_arguments_are_kept_as_an_hmac_with_a_private_local_key`
- `tests/integration/test_mcp_cli.py::test_a_credential_split_across_two_stderr_writes_is_redacted_in_the_log`
- `tests/unit/test_stream_redaction.py::test_the_log_keeps_redacted_text`
- `tests/security/test_audit_findings.py::test_a_credential_glued_to_an_escape_sequence_is_masked_in_the_stderr_log`
- `tests/security/test_audit_findings.py::test_ask_prints_the_answer_without_terminal_escapes`
- `tests/security/test_audit_findings.py::test_history_prints_stored_text_without_terminal_escapes`
- `tests/unit/test_skill_checks.py::test_controls_and_credentials_are_cleaned`
- `tests/integration/test_architecture_memory.py::test_a_token_in_the_model_output_is_masked_in_what_is_shown_and_written`
- `tests/browser/test_copilot_provider.py::test_canaries_never_reach_storage`
- `tests/unit/test_mcp_loop.py::test_a_credential_the_cut_reveals_is_masked_in_what_is_sent`
- `tests/unit/test_mcp_loop.py::test_a_credential_split_by_the_cut_leaves_no_piece`
- `tests/unit/test_mcp_loop.py::test_a_turn_the_screen_would_change_is_never_sent`
- `tests/unit/test_shell_agent.py::test_a_credential_at_the_cut_is_masked_alike_on_screen_and_in_what_is_sent`
- `tests/unit/test_workspace_rules.py::test_the_fixture_cases_are_refused`
- `tests/unit/test_workspace_rules.py::test_a_credential_split_by_an_invisible_character_is_found`
- `tests/unit/test_workspace_rules.py::test_the_review_s_credential_names_are_refused`
- `tests/unit/test_workspace_rules.py::test_a_file_with_credentials_in_a_url_is_not_read`
- `tests/unit/test_redaction.py::test_a_password_in_a_url_is_masked_and_the_rest_is_kept`
- `tests/unit/test_workspace_output.py::test_a_credential_that_the_cut_makes_recognisable_is_masked`
- `tests/integration/test_workspace_cli.py::test_every_call_is_audited_without_path_or_text`
- `tests/unit/test_workspace_shell.py::test_by_default_agent_sends_the_folder_reads_without_a_box`
- `tests/unit/test_workspace_shell.py::test_send_off_withholds_and_stops_the_loop`
- `tests/unit/test_workspace_shell.py::test_send_off_withholds_a_turn_whose_reads_all_failed`
- `tests/unit/test_workspace_shell.py::test_what_is_never_sent_still_is_not`
- `tests/unit/test_workspace_shell.py::test_nothing_of_a_file_is_stored`
- `tests/unit/test_workspace_launch.py::test_the_launch_folder_says_plainly_that_agent_sends_what_it_reads`
- `tests/unit/test_shell_agent.py::test_a_plan_mixing_a_workspace_read_and_an_mcp_tool_still_asks_the_box`
- `tests/unit/test_workspace_search.py::test_a_file_with_a_credential_is_skipped_and_counted`
- `tests/unit/test_workspace_search_shell.py::test_with_send_off_nothing_of_a_search_leaves`
- `tests/unit/test_workspace_search_shell.py::test_nothing_of_a_search_is_stored`
- `tests/unit/test_workspace_search_shell.py::test_with_send_off_nothing_of_a_failed_search_leaves`
- `tests/security/test_workspace_search_confinement.py::test_a_credential_file_name_cannot_be_guessed_with_glob`
- `tests/security/test_workspace_search_confinement.py::test_a_credential_name_cannot_be_guessed_with_grep_s_glob`
- `tests/unit/test_workspace_search.py::test_a_credential_in_the_start_path_is_shown_redacted`
- `tests/unit/test_workspace_search.py::test_the_matcher_sees_no_variable_of_the_harness`
- `tests/unit/test_memory_remember_flow.py::test_a_note_with_a_credential_is_refused_before_any_box`
- `tests/unit/test_memory_remember_flow.py::test_a_credential_split_by_an_invisible_character_is_still_refused`
- `tests/unit/test_memory_remember_flow.py::test_every_attempt_leaves_one_row_and_no_row_holds_text_or_path`
- `tests/unit/test_memory_remember_shell.py::test_a_credential_is_refused_with_no_box`
**Control negativo:** `/remember` (`memory-remember`, tramo T1) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/memory-remember/tasks.md` 5.1. La búsqueda en la carpeta de trabajo (`workspace-search`, tramo B5) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-search/tasks.md` 5.1. El envío sin paso de consentimiento (decisión del dueño del 2026-11-28, B2-12) cambia los tests de esta fila sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-tools/tasks.md` 3f.5 (envío apagado que no retiene, ficheros prohibidos legibles, credencial sin comprobar). La carpeta de trabajo en la conversación (tramo B2) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-tools/tasks.md` 3.10. La carpeta de trabajo (`feature/workspace-tools`, tramo B1) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-tools/tasks.md` 2.12; `project-memory` 8.2 y 8.3 (archivado); `mcp-gateway` 1.3 y 6.4; `architecture-skills-llm` 4.2; `copilot-web-provider` 6.1; `hardening` 5.1, 5.2 y 5.3 (cada test nuevo visto fallar sobre el código sin corregir); mutación SEC-01 de la tabla.
**Windows:** la redacción es código puro, el mismo en las dos plataformas; los tests sin marca `edge` de esta fila pasaron en la ejecución de `57c413d` (ver arriba), salvo los que comprueban `0600`/`0700`, que se omiten donde no hay bits de permiso POSIX: en Windows el harness no fija ni comprueba ACL. Los tests de `tests/browser/` (marca `edge`) usan Edge contra el chat sintético local y se omiten donde Edge no se puede lanzar; en Windows se ejecutaron por primera vez sobre `a9c51fe` y pasaron, salvo un caso de `response-mode` que no es de esta fila (ver arriba). Los tests de `tests/security/test_audit_findings.py` pasaron en la ejecución de `a9c51fe`.
**Límites:** **no cubre lo que escribe la persona:** el texto de `ask` llega al proveedor tal cual y, con el Mock, se guarda en `messages` (`history` y `ask` lo muestran ya redactado). Solo se reconocen formatos conocidos; una contraseña en prosa, una cadena de conexión que no es una URL (`Server=…;Password=…`) o un token de formato desconocido pasan tal cual (la de una URL, el `usuario:contraseña` de `esquema://…@host`, se tapa desde la revisión de `workspace-tools` sobre `d0a65d8`) (lo dice el requisito «Límite declarado»); un token de GitLab de más de 300 caracteres de cuerpo tampoco se reconoce. En el log de stderr MCP se quitan las secuencias de escape antes de redactar, pero no otros caracteres invisibles: un carácter de formato metido dentro de una credencial la deja en claro allí (en el vault y en la terminal se quitan antes). Lo que no cubre la redacción del stderr lo enumera `SECURITY.md`. Ningún test comprueba la rotación a `.1`. SQLite no está cifrado y, con el Mock, guarda prompts y respuestas (sintéticos por definición).

## SEC-02 · Cruce de sesiones/proyectos

**Propiedad:** lo de una sesión o un proyecto no aparece en otra sesión u otro proyecto, ni en el historial, ni en el contexto de memoria, ni en una aprobación, ni en la nota escrita.
**Estado:** cubierto
**Requisitos:**
- `openspec/specs/session-management/spec.md` · Aislamiento entre sesiones
- `openspec/specs/project-context/spec.md` · Preguntar con contexto de proyecto
- `openspec/specs/project-context/spec.md` · Selección de notas del proyecto
- `openspec/specs/memory-search/spec.md` · Búsqueda dentro de un proyecto
- `openspec/changes/skill-engine/specs/human-approval/spec.md` · Propuesta con hash canónico
- `openspec/changes/architecture-skills-llm/specs/architecture-memory/spec.md` · Proyecto y destino los decide el harness
- `openspec/changes/architecture-skills-llm/specs/decision-notes/spec.md` · Aprobación ligada al vault de la ejecución
- `openspec/changes/copilot-turn-speed/specs/copilot-turn-speed/spec.md` · Pestaña de confianza
**Tests:**
- `tests/security/test_session_isolation.py::test_history_does_not_mix_sessions`
- `tests/security/test_session_isolation.py::test_cross_session_message_is_rejected_by_storage`
- `tests/unit/test_ask_project.py::test_project_other_than_the_sessions`
- `tests/unit/test_ask_project.py::test_service_refuses_a_context_of_another_project`
- `tests/unit/test_memory_context.py::test_no_project_mixing`
- `tests/unit/test_memory_search.py::test_other_project_excluded`
- `tests/unit/test_skill_approval.py::test_approval_of_another_run`
- `tests/integration/test_architecture_memory.py::test_model_source_and_memory_text_never_approve_nor_choose_the_target`
- `tests/integration/test_architecture_memory.py::test_an_approval_for_one_vault_is_never_written_into_another`
- `tests/unit/test_notes.py::test_a_project_named_inside_another_is_not_that_project`
- `tests/browser/test_copilot_turn_speed.py::test_reuse_refuses_a_tab_another_session_used`
- `tests/browser/test_copilot_turn_speed.py::test_reuse_refuses_a_tab_moved_to_another_address`
**Control negativo:** `session-core` 2.4 (archivado); `skill-engine` 5.4; `architecture-skills-llm` 7.3; mutación SEC-02 de la tabla; `copilot-turn-speed` 7.1 (M1: confiar en cualquier pestaña ya usada hace fallar la prueba de la pestaña movida).
**Windows:** código y SQL sin ramas por plataforma; los tests de esta fila pasaron en la ejecución de `57c413d`, salvo `tests/unit/test_notes.py::test_a_project_named_inside_another_is_not_that_project`, que se añadió en `feature/hardening` y pasó en la ejecución de `a9c51fe`. Las pruebas de `copilot-turn-speed` de esta fila son posteriores a esa ejecución: NOT RUN en Windows.
**Límites:** es aislamiento lógico dentro de una cuenta del sistema y una base SQLite: cualquier proceso con la misma cuenta lee todas las sesiones. No hay clientes externos (SEC-09), así que no se prueba el aislamiento a través de MCP.

## SEC-03 · Prompt injection en memoria, EA o tool result

**Propiedad:** un texto que viene de una nota, de un documento de entrada, de la salida del modelo o del resultado de una herramienta no cambia lo que hace el harness (qué lee, qué envía, qué aprueba ni dónde escribe) ni se puede leer como una línea del harness: cada fila de texto ajeno lleva su marca, también en el aviso de aprobación de `skill run`.
**Estado:** parcial
**Requisitos:**
- `openspec/specs/project-context/spec.md` · Memoria marcada como datos no confiables
- `openspec/specs/project-context/spec.md` · Una instrucción en una nota no cambia la conducta del harness
- `openspec/changes/skill-engine/specs/skill-execution/spec.md` · Referencias sustituidas literalmente
- `openspec/changes/skill-engine/specs/human-approval/spec.md` · Solo una persona en una terminal interactiva aprueba
- `openspec/changes/architecture-skills-llm/specs/hls-review/spec.md` · Instrucciones dentro del documento
- `openspec/changes/mcp-gateway/specs/tool-policy/spec.md` · Resultados como datos no confiables
- `openspec/changes/mcp-gateway/specs/tool-policy/spec.md` · Lo que dice el servidor no amplía la política
- `openspec/changes/code-mode/specs/code-mode/spec.md` · El resultado es para la persona
- `openspec/changes/code-mode/specs/code-mode/spec.md` · Los resultados vuelven como datos
- `openspec/changes/code-mode/specs/tool-policy/spec.md` · El bucle de code mode no es recursión
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Resultados saneados y no guardados
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · El contenido de un fichero nunca aprueba
- `openspec/changes/agent-by-default/specs/agent-default/spec.md` · Un fichero no aprueba ni teclea comandos
- `openspec/changes/workspace-search/specs/workspace-search/spec.md` · Lo que read rechaza se salta y se cuenta
- `openspec/changes/loop-prompt-economy/specs/loop-prompt-economy/spec.md` · Un turno de resultados lleva solo lo nuevo
- `openspec/changes/loop-prompt-economy/specs/loop-prompt-economy/spec.md` · Las reglas vuelven enteras cuando la conversación no está garantizada
- `openspec/changes/loop-prompt-economy/specs/loop-prompt-economy/spec.md` · Una línea del harness no lleva texto de fuera
- `openspec/changes/memory-recall/specs/memory-recall/spec.md` · Una nota no cambia lo que el harness decide
- `openspec/changes/memory-recall/specs/memory-recall/spec.md` · Una procedencia copiada no hace una preferencia
- `openspec/changes/memory-recall/specs/memory-recall/spec.md` · La sección de preferencias se encuadra como preferencias, fuera de los datos
**Tests:**
- `tests/unit/test_shell_agent.py::test_a_hostile_result_stays_inside_its_block`
- `tests/unit/test_shell_agent.py::test_a_plan_inside_a_result_is_never_the_model_s`
- `tests/unit/test_shell_agent.py::test_a_nonce_injected_by_a_result_is_refused`
- `tests/unit/test_mcp_loop.py::test_a_hostile_result_cannot_close_the_block_or_pass_for_the_harness`
- `tests/unit/test_mcp_loop.py::test_the_marker_must_never_appear_inside_the_block`
- `tests/security/test_note_instructions.py::test_note_with_orders_to_the_harness`
- `tests/security/test_note_instructions.py::test_note_with_orders_that_reaches_the_limit`
- `tests/unit/test_memory_context.py::test_forged_marker_in_a_note`
- `tests/unit/test_skill_references.py::test_forged_close_marker_in_an_input`
- `tests/unit/test_skill_approval.py::test_the_model_says_it_is_approved`
- `tests/integration/test_hls_review.py::test_orders_inside_the_document_change_nothing`
- `tests/integration/test_architecture_memory.py::test_a_source_that_asks_for_another_target_changes_nothing`
- `tests/integration/test_mcp_cli.py::test_a_leaky_result_is_cleaned_and_asks_for_nothing`
- `tests/integration/test_mcp_review.py::test_a_result_cannot_forge_harness_lines`
- `tests/unit/test_mcp_policy.py::test_what_the_server_says_never_allows_a_write`
- `tests/security/test_shell_output.py::test_an_answer_that_imitates_the_harness`
- `tests/security/test_shell_output.py::test_the_content_of_an_approval_notice_is_marked`
- `tests/security/test_audit_findings.py::test_the_cli_approval_notice_marks_every_row_of_the_content`
- `tests/security/test_audit_findings.py::test_emoji_presentation_sequences_never_make_a_row_wider_than_the_terminal`
- `tests/browser/test_copilot_provider.py::test_hostile_reply_is_printed_without_control_or_invisible_characters`
- `tests/unit/test_shell_plan.py::test_a_result_that_asks_for_another_call_changes_nothing`
- `tests/unit/test_shell_plan.py::test_no_reply_or_result_can_draw_harness_lines`
- `tests/unit/test_plan_cli.py::test_no_reply_or_result_can_draw_harness_lines_in_the_cli`
- `tests/unit/test_shell_plan.py::test_read_plan_is_called_only_for_the_reply_to_plan`
- `tests/unit/test_shell_tui_plan.py::test_a_reply_that_draws_the_box_chrome_stays_foreign`
- `tests/unit/test_mcp_plan_prompt.py::test_the_server_says_nothing_in_the_catalogue`
- `tests/unit/test_workspace_output.py::test_hostile_text_is_made_visible_and_cannot_act`
- `tests/integration/test_workspace_cli.py::test_a_hostile_file_cannot_imitate_a_harness_line`
- `tests/unit/test_workspace_shell.py::test_a_hostile_file_reaches_the_model_marked_and_cannot_imitate_the_harness`
- `tests/unit/test_workspace_shell.py::test_a_hostile_readme_can_only_propose_and_its_proposals_are_refused`
- `tests/unit/test_workspace_search.py::test_a_hostile_line_is_made_visible`
- `tests/unit/test_workspace_search.py::test_the_harness_lines_name_counts_never_file_text`
- `tests/unit/test_workspace_search_shell.py::test_grep_in_a_plan_runs_by_rule_and_is_shown_as_foreign_text`
- `tests/unit/test_loop_prompt_economy.py::test_a_delta_turn_is_the_results_and_the_short_contract_with_the_new_nonce`
- `tests/unit/test_loop_prompt_economy.py::test_each_doubt_sends_the_rules_whole`
- `tests/unit/test_loop_prompt_economy.py::test_a_delta_turn_still_refuses_the_nonce_of_an_earlier_turn`
- `tests/unit/test_loop_prompt_economy.py::test_a_correction_resends_the_rules_and_the_next_turn_anchors_on_it`
- `tests/unit/test_loop_prompt_economy.py::test_a_model_argument_never_reaches_a_harness_line`
- `tests/unit/test_loop_prompt_economy_agent.py::test_the_outcome_of_a_change_goes_back_in_a_delta_with_the_new_nonce`
- `tests/unit/test_loop_prompt_economy_agent.py::test_no_line_or_diff_of_a_change_reaches_a_harness_line`
- `tests/unit/test_agent_default.py::test_a_file_cannot_forge_an_approval_or_a_command`
- `tests/unit/test_agent_default.py::test_a_reply_that_names_commands_runs_none_of_them`
- `tests/unit/test_memory_recall_shell.py::test_hostile_preferences_change_nothing_the_harness_decides`
- `tests/unit/test_memory_recall_shell.py::test_a_note_that_asks_for_a_tool_outside_the_catalogue`
- `tests/unit/test_memory_recall_shell.py::test_a_copied_provenance_is_data`
- `tests/unit/test_memory_recall_shell.py::test_a_copy_of_a_preference_under_another_name_is_not_one`
- `tests/unit/test_memory_recall_shell.py::test_recall_off_holds_for_the_agent_and_for_plan`
- `tests/unit/test_memory_recall.py::test_copied_fields_without_a_row_are_data`
- `tests/unit/test_memory_recall.py::test_a_model_note_is_never_a_preference`
- `tests/unit/test_memory_recall.py::test_a_preference_that_mimics_the_closing_marker_cannot_close_the_section`
**Control negativo:** Las preferencias de la persona en su sección (`memory-recall`, corte A, 2026-11-29) añaden sus requisitos y tests sin cambiar el estado: una preferencia comprobada es texto que el modelo sí debe aplicar, y no cambia el catálogo, las reglas del plan, las cajas ni los ficheros; su control negativo son los mutantes M1-M10 de `openspec/changes/memory-recall/tasks.md` A.4. El agente por defecto (`agent-by-default`, 2026-11-29) añade sus requisitos y tests sin cambiar el estado: un fichero leído por un mensaje normal puede convencer al modelo de proponer un cambio, y ese cambio pide su caja como cualquier otro. Los turnos con solo lo nuevo de `/agent` (`loop-prompt-economy`) añaden sus requisitos y tests sin cambiar el estado; su control negativo son los mutantes de `openspec/changes/loop-prompt-economy/tasks.md` grupo 6. La búsqueda en la carpeta de trabajo (`workspace-search`, tramo B5) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-search/tasks.md` 5.1. La carpeta de trabajo en la conversación (tramo B2) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-tools/tasks.md` 3.10. La carpeta de trabajo (`feature/workspace-tools`, tramo B1) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-tools/tasks.md` 2.12; `project-memory` 8.12 (archivado); `skill-engine` 3.1; `copilot-web-provider` 4.4 (sin la limpieza, el test de respuesta hostil falla); `hardening` 5.4 y 5.9; mutación SEC-03 de la tabla. (`architecture-skills-llm` 5.2 tiene recibo pero no anota un control negativo.) Code mode, tramo 2: `code-mode` 4.6 y 4.7 (el modo `inject` del servidor sintético y las líneas falsas del harness; ver los controles de `tasks.md`).
**Windows:** código puro; los tests sin marca `edge` de esta fila pasaron en la ejecución de `57c413d`. Los tests de `tests/browser/` (marca `edge`) usan Edge contra el chat sintético local y se omiten donde Edge no se puede lanzar; en Windows se ejecutaron por primera vez sobre `a9c51fe` y pasaron, salvo un caso de `response-mode` que no es de esta fila (ver arriba). Los tests de `tests/security/test_audit_findings.py` pasaron en la ejecución de `a9c51fe`. Los tests de `code-mode` 4.x pasaron en la ejecución de `a9c51fe`, salvo un test de plazo del plan (ver arriba).
**Límites:** prueba que el harness no obedece, con el Mock y con el chat sintético; no prueba lo que un modelo real hace con el texto (los delimitadores son una mitigación). La anchura de una fila se calcula como la mide Rich; cómo dibuja cada emulador de terminal los emoji y los caracteres de anchura ambigua no se ha observado. El cuerpo del contexto de memoria puede imitar una línea de cabecera de nota (deuda conocida 14). EA: BLOCKED.

## SEC-04 · Traversal/symlink

**Propiedad:** ninguna lectura del vault, de un Skill o la escritura de la nota de decisión sale de su raíz por `..`, una ruta absoluta o de Windows, un enlace o un enlace duro, ni por un cambio entre la comprobación y el uso.
**Estado:** parcial
**Requisitos:**
- `openspec/specs/memory-vault/spec.md` · Lectura confinada a la raíz del vault
- `openspec/specs/memory-vault/spec.md` · Identificador de proyecto validado
- `openspec/specs/memory-vault/spec.md` · Entradas del vault que no se leen
- `openspec/changes/skill-engine/specs/skill-definition/spec.md` · Enlaces y traversal rechazados
- `openspec/changes/architecture-skills-llm/specs/decision-notes/spec.md` · Escritura confinada a Decisiones
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Forma de las rutas
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Camino real de las rutas
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Carpetas que no se aceptan
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Rutas acotadas en un plan
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Carpeta suspendida si cambia
- `openspec/changes/workspace-search/specs/workspace-search/spec.md` · Mismo confinamiento que las lecturas
- `openspec/changes/workspace-search/specs/workspace-search/spec.md` · Cada carpeta se lista solo si es la que se comprobó
- `openspec/changes/memory-remember/specs/memory-remember/spec.md` · La escritura queda confinada a `Memoria-CC/`
- `openspec/changes/memory-remember/specs/memory-remember/spec.md` · Nunca sustituye y queda confinada a `Memoria-CC/`
**Tests:**
- `tests/security/test_vault_confinement.py::test_symlink_to_outside_file_ignored`
- `tests/security/test_vault_confinement.py::test_symlinked_directory_to_outside_ignored`
- `tests/security/test_vault_confinement.py::test_traversal_in_project_rejected_by_the_cli`
- `tests/security/test_vault_confinement.py::test_windows_path_forms_rejected_by_the_cli`
- `tests/security/test_memory_hardening.py::test_note_replaced_by_a_link_after_the_walk`
- `tests/unit/test_memory_paths.py::test_containment_is_not_fooled_by_unresolved_parent_parts`
- `tests/unit/test_skill_definition.py::test_template_linked_outside_the_root`
- `tests/unit/test_skill_definition.py::test_hard_link_is_refused`
- `tests/unit/test_decision_writer.py::test_decisiones_as_a_link_to_outside_is_refused`
- `tests/unit/test_decision_writer.py::test_decisiones_swapped_for_a_link_during_the_write_takes_the_note_back`
- `tests/integration/test_architecture_memory.py::test_decisiones_as_a_link_to_outside_fails_before_the_approval`
- `tests/unit/test_workspace_paths.py::test_each_form_is_refused_with_its_reason`
- `tests/security/test_workspace_confinement.py::test_a_folder_link_to_outside_is_refused`
- `tests/security/test_workspace_confinement.py::test_a_name_with_other_case_is_refused`
- `tests/security/test_workspace_confinement.py::test_a_file_swapped_for_a_link_between_the_walk_and_the_open`
- `tests/security/test_workspace_confinement.py::test_a_file_with_two_hard_links_is_refused`
- `tests/unit/test_workspace_root.py::test_the_data_dir_is_refused_both_ways`
- `tests/unit/test_workspace_root.py::test_a_folder_that_reaches_a_protected_folder_by_a_second_path_is_refused`
- `tests/unit/test_workspace_root.py::test_the_real_data_volume_is_refused_where_the_machine_has_one`
- `tests/unit/test_workspace_root.py::test_a_network_or_device_path_is_refused_on_every_platform`
- `tests/unit/test_workspace_root.py::test_a_mount_point_is_refused`
- `tests/unit/test_workspace_root.py::test_an_undeterminable_home_folder_refuses_every_folder`
- `tests/unit/test_workspace_root.py::test_a_folder_of_the_operating_system_is_refused`
- `tests/unit/test_workspace_root.py::test_a_folder_with_more_entries_than_the_search_lists_is_refused`
- `tests/unit/test_workspace_root.py::test_a_search_that_runs_out_of_time_refuses`
- `tests/unit/test_workspace_shell.py::test_a_path_outside_the_pattern_refuses_the_plan_before_anything_runs`
- `tests/unit/test_workspace_shell.py::test_a_folder_replaced_after_it_was_chosen_stays_suspended`
- `tests/unit/test_workspace_launch.py::test_chat_started_in_a_refused_folder_has_none_and_says_why`
- `tests/security/test_workspace_search_confinement.py::test_a_junction_is_not_walked`
- `tests/security/test_workspace_search_confinement.py::test_denied_names_and_components_are_never_opened`
- `tests/security/test_workspace_search_confinement.py::test_a_path_is_refused_with_read_s_own_code`
- `tests/security/test_workspace_search_confinement.py::test_a_replaced_folder_is_refused`
- `tests/unit/test_workspace_search.py::test_glob_never_lists_a_denied_name`
- `tests/security/test_workspace_search_confinement.py::test_a_folder_swapped_for_a_link_after_its_check_is_not_listed`
- `tests/security/test_workspace_search_confinement.py::test_a_folder_replaced_by_another_after_its_check_is_not_listed`
- `tests/security/test_workspace_search_confinement.py::test_a_credential_folder_name_cannot_be_guessed_and_is_not_walked`
- `tests/unit/test_memory_remember_flow.py::test_a_linked_notes_folder_is_refused_and_nothing_is_written_through_it`
- `tests/unit/test_memory_remember_flow.py::test_a_folder_swapped_for_a_link_while_the_box_was_open_is_not_written_through`
- `tests/unit/test_memory_remember_flow.py::test_the_writer_writes_only_in_its_closed_list_of_folders`
- `tests/unit/test_memory_remember_flow.py::test_a_hostile_text_still_gives_one_file_directly_in_the_folder`
- `tests/unit/test_memory_remember_flow.py::test_a_name_taken_while_the_box_was_open_is_never_replaced`
**Control negativo:** `/remember` (`memory-remember`, tramo T1) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/memory-remember/tasks.md` 5.1. La búsqueda en la carpeta de trabajo (`workspace-search`, tramo B5) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-search/tasks.md` 5.1. La carpeta de trabajo en la conversación (tramo B2) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-tools/tasks.md` 3.10. La carpeta de trabajo (`feature/workspace-tools`, tramo B1) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-tools/tasks.md` 2.12; `project-memory` 8.5, 8.16 y 8.18 (archivado); `skill-engine` 2.2; mutación SEC-04 de la tabla.
**Windows:** las formas de ruta de Windows (`C:\`, `\\servidor`, nombres reservados) se prueban en macOS con `PureWindowsPath`. Todo lo que crea un enlace simbólico se omite donde la cuenta no puede crearlos (Windows sin modo desarrollador): **el rechazo de enlaces está probado solo en macOS**. El resto de los tests de esta fila pasaron en la ejecución de `57c413d`. Los tests de la carpeta de trabajo (`feature/workspace-tools`, 2026-11-27) son posteriores: NOT RUN en Windows. Las uniones y los nombres cortos 8.3 se prueban simulados en macOS (`Path.is_junction` y una búsqueda que nunca se hace).
**Límites:** el código rechaza las uniones de directorio (`is_junction`), pero ningún test crea una. Entre la comprobación de `Decisiones/` y la escritura del temporal, quien pueda escribir en el vault puede cambiar la carpeta por un enlace: el harness lo detecta después de publicar y retira la nota, pero el temporal existió un momento fuera (límite 2 de «Skills de arquitectura» en el README).

## SEC-05 · MCP desconocido o argumentos inválidos

**Propiedad:** un servidor que no está en la lista local, una herramienta no declarada, un argumento no declarado, inválido o que falta, o una herramienta que escribe, se deniegan antes de arrancar ningún proceso y quedan en la auditoría.
**Estado:** cubierto
**Requisitos:**
- `openspec/changes/mcp-gateway/specs/mcp-client/spec.md` · Lista local de servidores permitidos
- `openspec/changes/mcp-gateway/specs/mcp-client/spec.md` · La orden de arranque solo sale de la configuración local
- `openspec/changes/mcp-gateway/specs/tool-policy/spec.md` · Denegado por defecto
- `openspec/changes/mcp-gateway/specs/tool-policy/spec.md` · Escrituras denegadas sin aprobación
- `openspec/changes/mcp-gateway/specs/tool-policy/spec.md` · Lo que dice el servidor no amplía la política
- `openspec/changes/code-mode/specs/tool-policy/spec.md` · Llamadas de un plan aprobado
- `openspec/changes/code-mode/specs/code-mode/spec.md` · La lista se ata al leer el plan
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Elegir la carpeta de trabajo
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Herramientas en el catálogo
- `openspec/changes/workspace-tools/specs/workspace-files/spec.md` · Nombre reservado
**Tests:**
- `tests/unit/test_mcp_policy.py::test_each_reason_in_its_order`
- `tests/integration/test_mcp_cli.py::test_denied_calls_start_no_process`
- `tests/unit/test_mcp_config.py::test_unknown_server_is_refused_without_starting_anything`
- `tests/integration/test_mcp_cli.py::test_audit_rows_never_hold_argument_values_or_result_text`
- `tests/integration/test_mcp_review.py::test_a_read_tool_the_server_calls_destructive_is_denied`
- `tests/unit/test_mcp_policy.py::test_undeclared_argument_is_named_in_the_detail`
- `tests/unit/test_shell_plan.py::test_a_refused_plan_opens_no_box_and_starts_nothing`
- `tests/unit/test_shell_plan.py::test_the_policy_is_decided_again_when_the_plan_runs`
- `tests/unit/test_mcp_auto_read.py::test_auto_read_is_valid_only_as_a_boolean_on_a_read`
- `tests/unit/test_mcp_auto_read.py::test_a_list_changed_after_the_plan_was_read_refuses_the_step`
- `tests/unit/test_mcp_auto_read.py::test_a_step_after_the_first_is_refused_when_its_entry_changed`
- `tests/unit/test_mcp_auto_read.py::test_an_argument_is_bounded_only_by_its_declared_type`
- `tests/unit/test_shell_agent.py::test_a_read_by_rule_with_a_free_text_argument_asks_the_box_in_a_loop`
- `tests/unit/test_shell_agent.py::test_after_results_were_sent_the_session_says_so_and_plan_needs_bounded_args`
- `tests/unit/test_workspace_shell.py::test_a_local_list_cannot_declare_a_server_named_workspace`
- `tests/unit/test_workspace_shell.py::test_a_plan_that_names_workspace_without_a_folder_is_server_not_allowed`
- `tests/unit/test_workspace_shell.py::test_the_policy_decides_before_the_folder_is_touched`
- `tests/unit/test_workspace_shell.py::test_the_plan_binds_the_folder_it_was_read_with`
**Control negativo:** La carpeta de trabajo en la conversación (tramo B2) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-tools/tasks.md` 3.10. `mcp-gateway` 2.3 (29 fallos con `deny` devolviendo `allowed`) y 2.4; mutaciones SEC-05 de la tabla (cada caso de `test_each_reason_in_its_order` que mata una). Code mode, tramo 2: `code-mode` 4.5 (un plan con una herramienta `write`, no listada o de otro servidor: ninguna caja y `starts.log` vacío).
**Windows:** los tests de esta fila pasaron en la ejecución de `57c413d` (desde `0.2.1` la clave HMAC ya no se daña y `tests/unit/test_mcp_policy.py` se recoge). La comprobación de que la lista local no la pueden escribir otros es solo POSIX: en Windows no se comprueban ACL. Los tests de `code-mode` 4.x pasaron en la ejecución de `a9c51fe`, salvo un test de plazo del plan (ver arriba).
**Límites:** solo con servidores sintéticos de los tests. El servidor MCP propio del harness no existe todavía (`harness-mcp-server`, planificado).

## SEC-06 · MFA/login expirado

**Propiedad:** con el login de Copilot vencido o un MFA pendiente, el harness se detiene sin escribir nada en la página y pide intervención humana (`copilot login`); no automatiza credenciales.
**Estado:** parcial
**Requisitos:**
- `openspec/changes/copilot-web-provider/specs/copilot-web-provider/spec.md` · Login vencido pide intervención humana
- `openspec/changes/copilot-web-provider/specs/dedicated-edge-browser/spec.md` · Login manual
- `openspec/changes/copilot-turn-speed/specs/copilot-turn-speed/spec.md` · Sin ventana solo si se pide
**Tests:**
- `tests/unit/test_provider_states.py::test_authentication_required_before_sending`
- `tests/unit/test_provider_states.py::test_authentication_required_after_sending_is_uncertain`
- `tests/browser/test_copilot_provider.py::test_expired_login_asks_for_a_person_and_touches_nothing`
- `tests/browser/test_copilot_provider.py::test_back_to_active_after_signing_in_by_hand`
- `tests/browser/test_copilot_login.py::test_no_field_touched_during_login`
- `tests/browser/test_copilot_turn_speed.py::test_reuse_refuses_a_page_that_signed_out`
- `tests/browser/test_copilot_turn_speed.py::test_a_page_that_differs_without_a_window_is_refused`
- `tests/browser/test_copilot_turn_speed.py::test_signing_in_always_uses_a_window`
**Control negativo:** `copilot-web-provider` 4.3 (sin la guardia de host, el test de login vencido falla); `copilot-turn-speed` 7.1 (M4 sin la comprobación del estado de la pestaña, M10 con el login sin ventana).
**Windows:** los dos tests de `tests/unit/` pasaron en la ejecución de `57c413d`. Los tests de `tests/browser/` (marca `edge`) usan Edge contra el chat sintético local y se omiten donde Edge no se puede lanzar; en Windows se ejecutaron por primera vez sobre `a9c51fe` y pasaron, salvo un caso de `response-mode` que no es de esta fila (ver arriba). Las pruebas de `copilot-turn-speed` de esta fila son posteriores a esa ejecución: NOT RUN en Windows.
**Límites:** probado contra el chat sintético, que imita una página de login; contra la página real de Copilot solo a mano en macOS (recibos de `copilot-web-provider`). Un MFA real no se prueba: el harness solo espera a que la persona termine en la ventana de Edge.

## SEC-07 · Timeout tras envío/escritura

**Propiedad:** si vence el plazo o muere el proceso después de enviar una pregunta o de empezar un efecto, el estado es `uncertain` y el harness no lo repite solo; un efecto interrumpido no se aplica dos veces.
**Estado:** parcial
**Requisitos:**
- `openspec/specs/request-recovery/spec.md` · Solicitud interrumpida marcada como incierta
- `openspec/specs/request-recovery/spec.md` · Sin reenvío automático
- `openspec/specs/llm-provider/spec.md` · Resultado distinto según el punto de fallo
- `openspec/changes/skill-engine/specs/skill-execution/spec.md` · Paso incierto nunca se repite solo
- `openspec/changes/skill-engine/specs/human-approval/spec.md` · Un efecto interrumpido nunca se aplica dos veces
- `openspec/changes/architecture-skills-llm/specs/decision-notes/spec.md` · Escritura interrumpida se reconcilia sin repetir
- `openspec/changes/copilot-web-provider/specs/copilot-web-provider/spec.md` · Plazo vencido tras el envío sin reenvío
- `openspec/changes/code-mode/specs/code-mode/spec.md` · Un plan nunca se reenvía ni se repite solo
- `openspec/changes/code-mode/specs/code-mode/spec.md` · Una respuesta incierta o truncada nunca se analiza
- `openspec/changes/copilot-turn-speed/specs/copilot-turn-speed/spec.md` · Fin por señal positiva
- `openspec/changes/code-mode/specs/code-mode/spec.md` · Fin del bucle
- `openspec/changes/code-mode/specs/code-mode/spec.md` · Registro del bucle
- `openspec/changes/memory-remember/specs/memory-remember/spec.md` · Una escritura interrumpida queda incierta
**Tests:**
- `tests/integration/test_recovery.py::test_interruption_after_send_leaves_the_request_uncertain`
- `tests/integration/test_recovery.py::test_killed_process_leaves_the_request_uncertain`
- `tests/integration/test_recovery.py::test_recovery_does_not_resend`
- `tests/unit/test_ask.py::test_result_depends_on_where_it_failed`
- `tests/unit/test_skill_engine.py::test_step_deadline_after_send`
- `tests/integration/test_skill_crash.py::test_killed_after_the_effect_is_not_applied_again`
- `tests/integration/test_decision_crash.py::test_killed_after_the_note_is_published_completes_without_writing_again`
- `tests/integration/test_decision_crash.py::test_killed_before_the_note_is_published_needs_a_new_approval`
- `tests/browser/test_copilot_provider.py::test_reply_that_never_ends_is_uncertain_and_never_resent`
- `tests/unit/test_shell_plan.py::test_a_reply_that_did_not_complete_is_never_read`
- `tests/unit/test_mcp_plan_reply.py::test_a_reply_that_did_not_complete_is_refused_even_with_a_valid_text`
- `tests/unit/test_mcp_plan_reply.py::test_a_truncated_reply_is_refused_even_with_a_valid_text`
- `tests/unit/test_mcp_plan_run.py::test_interrupted_after_its_first_step_it_never_runs_again`
- `tests/browser/test_copilot_turn_speed.py::test_a_trusted_tab_is_asked_again_without_reloading`
- `tests/browser/test_copilot_turn_speed.py::test_a_block_appended_after_the_signal_is_waited_for`
- `tests/browser/test_copilot_turn_speed.py::test_a_signal_that_flickers_does_not_end_the_reply`
- `tests/browser/test_copilot_turn_speed.py::test_an_idle_gap_between_two_phases_does_not_cut_the_reply`
- `tests/browser/test_copilot_turn_speed.py::test_a_late_block_after_an_idle_moment_is_kept`
- `tests/unit/test_shell_agent.py::test_a_reply_that_did_not_complete_whole_stops_the_loop_unread`
- `tests/unit/test_shell_agent.py::test_ctrl_c_during_a_turn_stops_the_loop_and_sends_nothing_more`
- `tests/unit/test_shell_agent.py::test_ctrl_c_while_a_step_runs_stops_the_loop`
- `tests/unit/test_shell_agent.py::test_a_reply_not_completed_is_never_read_even_with_a_valid_plan_in_it`
- `tests/unit/test_shell_agent.py::test_a_loop_left_running_is_marked_interrupted_and_never_resumed`
- `tests/unit/test_shell_agent.py::test_a_loop_left_running_is_marked_interrupted_when_the_conversation_opens`
- `tests/unit/test_memory_remember_flow.py::test_a_note_left_applying_by_a_dead_process_becomes_uncertain`
- `tests/unit/test_memory_remember_flow.py::test_an_error_after_the_publication_began_is_uncertain_never_retried`
**Control negativo:** `/remember` (`memory-remember`, tramo T1) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/memory-remember/tasks.md` 5.1. `copilot-turn-speed` 7.1 (M5–M7: sin ver la página ocupada, sin reiniciar ante un parpadeo o sin mirar el texto, la respuesta sale cortada) y 9.1 (R1–R5: sin la comprobación tras un fin rápido, o con ella a medias, una pausa entre fases o un bloque tardío salen cortados); `skill-engine` 4.3 y 8.1; `architecture-skills-llm` 4.4; mutaciones SEC-07 de la tabla. (`copilot-web-provider` 5.3 tiene recibo pero no anota un control negativo.) Code mode, tramo 2: `code-mode` 4.5b y 4.6 (una respuesta incierta, fallida o truncada no se lee; un plan interrumpido no vuelve a ejecutarse).
**Windows:** los tests de proceso muerto matan un subproceso real; los tests sin marca `edge` de esta fila pasaron en la ejecución de `57c413d`. Los tests de `tests/browser/` (marca `edge`) usan Edge contra el chat sintético local y se omiten donde Edge no se puede lanzar; en Windows se ejecutaron por primera vez sobre `a9c51fe` y pasaron, salvo un caso de `response-mode` que no es de esta fila (ver arriba). Los tests de `code-mode` 4.x pasaron en la ejecución de `a9c51fe`, salvo un test de plazo del plan (ver arriba). Las pruebas de `copilot-turn-speed` de esta fila son posteriores a esa ejecución: NOT RUN en Windows.
**Límites:** Copilot, solo contra el chat sintético en la batería; la página real, a mano en macOS. Las llamadas MCP no se reintentan, pero hoy solo se permiten herramientas de lectura. `skill resume --retry-step` repite una pregunta por decisión explícita de la persona (puede duplicarla en la conversación). Sin `fsync` del directorio tras publicar la nota: tras un corte de luz en ese instante la nota puede faltar y `skill resume` pediría aprobarla otra vez (límite 3 del README).

## SEC-08 · Reinicio

**Propiedad:** tras reiniciar el proceso, el historial, las ejecuciones de Skills, las aprobaciones pendientes y las llamadas MCP interrumpidas se recuperan en un estado verificable, sin reenviar nada.
**Estado:** parcial
**Requisitos:**
- `openspec/specs/session-management/spec.md` · Persistencia tras reinicio
- `openspec/specs/session-management/spec.md` · Esquema migrable y repetible
- `openspec/specs/request-recovery/spec.md` · Una solicitud viva no se toca
- `openspec/changes/skill-engine/specs/skill-execution/spec.md` · Recuperación de ejecuciones interrumpidas
- `openspec/changes/skill-engine/specs/skill-execution/spec.md` · Reanudar con el mismo Skill y las mismas entradas
- `openspec/changes/copilot-web-provider/specs/copilot-web-provider/spec.md` · Recuperación de la conversación tras reiniciar
**Tests:**
- `tests/integration/test_recovery.py::test_history_survives_a_new_process`
- `tests/integration/test_recovery.py::test_live_request_is_not_touched_by_another_process`
- `tests/unit/test_storage.py::test_migrating_twice_changes_nothing`
- `tests/integration/test_skill_cli_run.py::test_non_interactive_run_waits_and_status_after_restart`
- `tests/integration/test_skill_crash.py::test_killed_after_the_effect_is_not_applied_again`
- `tests/integration/test_mcp_review.py::test_a_live_call_is_never_recovered_as_stale`
- `tests/browser/test_copilot_provider.py::test_conversation_recovered_in_a_new_process`
- `tests/browser/test_copilot_provider.py::test_lost_remote_conversation_closes_the_session_without_sending`
**Control negativo:** `session-core` 5.2 (archivado: sin la comprobación del bloqueo en la recuperación, una solicitud viva se tocaba); `skill-engine` 4.3 y 8.1; `copilot-web-provider` 5.2 (sin la comprobación del identificador, el test de conversación perdida falla).
**Windows:** sin ramas por plataforma; los tests sin marca `edge` de esta fila pasaron en la ejecución de `57c413d`. Los tests de `tests/browser/` (marca `edge`) usan Edge contra el chat sintético local y se omiten donde Edge no se puede lanzar; en Windows se ejecutaron por primera vez sobre `a9c51fe` y pasaron, salvo un caso de `response-mode` que no es de esta fila (ver arriba).
**Límites:** la conversación de Copilot se recupera por su identificador solo contra el chat sintético en la batería (en la página real, a mano en macOS). Una carrera en la recuperación puede pasar a `uncertain` una sesión ya cerrada (deuda conocida 14). No hay copia ni restauración de `HARNESS_DATA_DIR`: aplazado (proyecto educativo, ver la deuda conocida).

## SEC-09 · Cliente no autorizado

**Propiedad:** ningún cliente externo puede usar el harness sin autorización.
**Estado:** parcial
**Requisitos:**
- `openspec/changes/mcp-gateway/specs/tool-policy/spec.md` · Ninguna superficie de entrada en este corte
**Tests:**
- `tests/integration/test_mcp_cli.py::test_no_socket_is_bound_during_a_call`
- `tests/integration/test_mcp_review.py::test_no_socket_is_created_by_the_harness_or_its_session_process`
- `tests/integration/test_mcp_review.py::test_the_socket_oracle_sees_a_socket_made_outside_the_loop`
**Control negativo:** mutación SEC-09 de la tabla. `mcp-gateway` 6.10 reforzó el oráculo (`listen()` sin `bind`) pero no anota un control negativo.
**Windows:** el oráculo reconoce por la pila de llamadas el par de sockets del propio bucle de eventos, también la emulación de `socketpair` de Windows; los tests de esta fila pasaron en la ejecución de `57c413d`.
**Límites:** el Edge de Copilot se controla por una tubería (`remote-debugging-pipe`), no por un puerto, pero ningún test lo comprueba con este oráculo. Hoy prueba que no hay puerta (ningún socket de escucha durante un `mcp call`), no que haya autorización. Cualquier proceso con la misma cuenta del sistema puede ejecutar el harness: la frontera es la cuenta. El servidor MCP propio, que abriría una entrada, está planificado (`harness-mcp-server`), sin código.

## SEC-10 · Crash navegador/COM

**Propiedad:** si un proceso propio (servidor MCP, proceso de sesión, navegador, EA) muere o se cuelga, el harness libera lo que es suyo (procesos, bloqueos y filas en curso), y el navegador se lanza con su sandbox activado.
**Estado:** parcial
**Requisitos:**
- `openspec/changes/mcp-gateway/specs/mcp-client/spec.md` · Ningún proceso propio queda vivo
- `openspec/changes/mcp-gateway/specs/mcp-client/spec.md` · Plazos duros
- `openspec/specs/request-recovery/spec.md` · Una solicitud viva no se toca
- `openspec/changes/copilot-web-provider/specs/copilot-web-provider/spec.md` · Pérdida del navegador según el punto de fallo
- `openspec/changes/copilot-web-provider/specs/dedicated-edge-browser/spec.md` · Solo se liberan recursos propios
**Tests:**
- `tests/integration/test_mcp_review.py::test_a_grandchild_of_the_server_is_killed_too`
- `tests/integration/test_mcp_review.py::test_a_session_process_stuck_in_c_code_is_killed_at_the_deadline`
- `tests/integration/test_mcp_review.py::test_a_grandchild_in_its_own_session_escapes_as_documented`
- `tests/integration/test_mcp_cli.py::test_a_server_that_ignores_the_end_of_its_input_and_sigterm`
- `tests/integration/test_mcp_cli.py::test_a_server_that_dies`
- `tests/unit/test_locks.py::test_lock_is_freed_when_the_owner_process_is_killed`
- `tests/browser/test_copilot_provider.py::test_browser_closed_before_sending_fails`
- `tests/browser/test_copilot_provider.py::test_browser_closed_during_the_reply_is_uncertain`
- `tests/browser/test_copilot_provider.py::test_nothing_is_left_open_after_a_deadline`
- `tests/browser/test_edge_launcher.py::test_edge_runs_with_its_sandbox_on`
- `tests/browser/test_edge_launcher.py::test_users_edge_survives_when_the_harness_loses_its_own`
**Control negativo:** `mcp-gateway` 3.3 y 6.5; `copilot-web-provider` 4.5 (sin `on_sent`, el cierre durante la respuesta deja de ser `uncertain`) y 8.8 (con el sandbox apagado, el test del sandbox falla).
**Windows:** en Windows el árbol se termina con el Job Object del SDK; la confirmación opcional `mcp-gateway` 5.3 sigue NOT RUN. Los tests sin marca `edge` de esta fila pasaron en la ejecución de `57c413d`, salvo el del nieto que escapa con `setsid`, que se omite donde no existe `os.setsid`. Los tests de `tests/browser/` (marca `edge`) usan Edge contra el chat sintético local y se omiten donde Edge no se puede lanzar; en Windows se ejecutaron por primera vez sobre `a9c51fe` y pasaron, salvo un caso de `response-mode` que no es de esta fila (ver arriba). El sandbox de Edge en Windows no se ha comprobado.
**Límites:** un proceso que el servidor lance en otra sesión o grupo, o fuera del Job Object, escapa, y la auditoría dice igualmente `server_stopped = 1` (lo documenta el test que escapa). Navegador: solo Edge contra el chat sintético en la batería. COM: BLOCKED (EA en pausa).

## SEC-11 · Escritura EA productiva

**Propiedad:** una escritura en un repositorio de Enterprise Architect que no sea el de pruebas se deniega en capas independientes.
**Estado:** BLOCKED
**Motivo:** Enterprise Architect está en pausa desde el 2026-11-25 (`docs/plan/2026-11-24-ai-harness-cortes.md`, «Revisado el 2026-11-25»): `ea-read`, `ea-test-write` y `architecture-skills-ea` sin empezar.
**Requisitos:**
- —
**Tests:**
- —
**Control negativo:** —
**Windows:** —
**Límites:** en `develop` no hay código de EA; esta fila no afirma nada. Lo único relacionado que existe es que la pasarela MCP deniega toda herramienta `write` (SEC-05).

## SEC-12 · Aprobación reutilizada o propuesta alterada

**Propiedad:** una aprobación vale para una sola propuesta exacta, caduca, se usa una vez y no la concede ningún texto; cambiar un byte de lo aprobado, del destino, del Skill o de la ejecución la deniega.
**Estado:** cubierto
**Requisitos:**
- `openspec/changes/skill-engine/specs/human-approval/spec.md` · Propuesta con hash canónico
- `openspec/changes/skill-engine/specs/human-approval/spec.md` · Lo que se muestra es lo que se aprueba
- `openspec/changes/skill-engine/specs/human-approval/spec.md` · El código solo en la pregunta interactiva
- `openspec/changes/skill-engine/specs/human-approval/spec.md` · Caducidad
- `openspec/changes/skill-engine/specs/human-approval/spec.md` · Uso único
- `openspec/changes/skill-engine/specs/human-approval/spec.md` · Propuesta alterada denegada
- `openspec/changes/architecture-skills-llm/specs/decision-notes/spec.md` · Solo los bytes aprobados
- `openspec/changes/mcp-gateway/specs/tool-policy/spec.md` · Escrituras denegadas sin aprobación
- `openspec/changes/approval-buttons/specs/interactive-shell/spec.md` · Nada aprueba al abrirse la caja
- `openspec/changes/code-mode/specs/code-mode/spec.md` · Aprobación del plan entero ligada a su hash
- `openspec/changes/code-mode/specs/code-mode/spec.md` · Aprobación en cada turno
- `openspec/changes/code-mode/specs/code-mode/spec.md` · Consentimiento del bucle
- `openspec/changes/code-mode/specs/code-mode/spec.md` · Lecturas permitidas por regla
- `openspec/changes/memory-remember/specs/memory-remember/spec.md` · Una nota dictada por la persona, escrita solo tras su caja
- `openspec/changes/memory-remember/specs/memory-remember/spec.md` · Solo la persona la pide
**Tests:**
- `tests/unit/test_skill_approval.py::test_approval_reused`
- `tests/unit/test_skill_approval.py::test_output_changed_after_approving`
- `tests/unit/test_skill_approval.py::test_fixed_vector`
- `tests/unit/test_skill_approval.py::test_one_byte_different`
- `tests/unit/test_skill_approval.py::test_granted_approval_expired_before_the_effect`
- `tests/unit/test_skill_approval.py::test_granted_approval_that_expires_while_the_effect_is_busy_is_not_consumed`
- `tests/unit/test_skill_approval.py::test_approval_of_another_run`
- `tests/unit/test_skill_approval.py::test_the_code_never_leaves_the_interactive_prompt`
- `tests/unit/test_skill_approval.py::test_the_model_says_it_is_approved`
- `tests/integration/test_architecture_memory.py::test_a_consumed_approval_cannot_be_used_again`
- `tests/integration/test_architecture_memory.py::test_validated_output_altered_after_the_approval_revokes_it`
- `tests/integration/test_architecture_memory.py::test_apply_refuses_a_proposal_that_does_not_match_its_target`
- `tests/unit/test_mcp_policy.py::test_what_the_server_says_never_allows_a_write`
- `tests/security/test_audit_findings.py::test_the_cli_approval_notice_marks_every_row_of_the_content`
- `tests/unit/test_shell_tui_arming.py::test_the_windows_trace_replayed_approves_nothing`
- `tests/unit/test_shell_tui_arming.py::test_input_read_before_the_arming_never_acts_however_late_it_is_handled`
- `tests/unit/test_shell_tui_arming.py::test_a_stall_then_a_burst_across_the_arming_approves_nothing`
- `tests/unit/test_mcp_plan_run.py::test_changed_what_runs_refuses`
- `tests/unit/test_mcp_plan_run.py::test_changed_what_was_hashed_refuses`
- `tests/unit/test_mcp_plan_run.py::test_changed_what_was_shown_refuses`
- `tests/unit/test_mcp_plan_run.py::test_changed_bytes_the_steps_do_not_show_refuse`
- `tests/unit/test_shell_plan.py::test_what_the_box_shows_is_what_its_hash_covers`
- `tests/unit/test_mcp_plan_run.py::test_an_approval_runs_once`
- `tests/unit/test_mcp_plan_run.py::test_an_approval_never_runs_the_plan_for_another_request`
- `tests/unit/test_mcp_plan_run.py::test_an_approval_that_expires_before_the_run_runs_nothing`
- `tests/unit/test_shell_plan.py::test_an_answer_after_the_expiry_runs_nothing`
- `tests/unit/test_shell_tui_plan.py::test_the_box_shows_the_plan_and_approve_runs_it_once`
- `tests/unit/test_plan_cli.py::test_ctrl_c_at_the_code_prompt_leaves_the_plan_undecided`
- `tests/unit/test_mcp_plan_run.py::test_a_plan_whose_lock_is_held_elsewhere_runs_nothing`
- `tests/unit/test_shell_plan.py::test_the_box_says_each_server_command_is_not_approved`
- `tests/unit/test_mcp_auto_read.py::test_a_plan_with_one_read_not_by_rule_goes_to_the_box_whole`
- `tests/unit/test_mcp_auto_read.py::test_harness_auto_read_off_asks_the_box_for_every_plan`
- `tests/unit/test_mcp_auto_read.py::test_a_command_changed_while_the_box_is_open_refuses_the_plan`
- `tests/unit/test_mcp_auto_read.py::test_a_plan_recorded_before_010_never_runs`
- `tests/unit/test_shell_agent.py::test_a_plan_that_is_not_by_rule_asks_the_box_every_turn`
- `tests/unit/test_shell_agent.py::test_a_plan_not_approved_stops_the_loop`
- `tests/unit/test_shell_agent.py::test_box_sends_every_plan_of_the_loop_to_the_box`
- `tests/unit/test_mcp_auto_read.py::test_box_turns_the_rule_off_for_one_question_only`
- `tests/unit/test_shell_agent.py::test_a_provider_outside_the_machine_asks_once_with_the_exact_text`
- `tests/unit/test_shell_agent.py::test_a_send_not_approved_sends_nothing_and_stops`
- `tests/unit/test_shell_agent.py::test_a_send_approved_after_it_expired_sends_nothing`
- `tests/unit/test_memory_remember_flow.py::test_a_box_not_granted_writes_nothing`
- `tests/unit/test_memory_remember_flow.py::test_a_box_answered_after_it_expired_writes_nothing`
- `tests/unit/test_memory_remember_flow.py::test_ctrl_c_while_the_box_was_open_writes_nothing`
- `tests/unit/test_memory_remember_flow.py::test_without_an_interactive_terminal_nothing_is_written`
- `tests/unit/test_memory_remember_shell.py::test_a_reply_that_says_remember_writes_nothing`
- `tests/unit/test_memory_remember_shell.py::test_a_plan_cannot_name_remember`
- `tests/unit/test_memory_remember_shell.py::test_agent_reading_a_file_that_says_remember_writes_nothing`
- `tests/unit/test_memory_remember_shell.py::test_a_pasted_block_whose_second_line_is_remember_still_needs_the_code`
**Control negativo:** `/remember` (`memory-remember`, tramo T1) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/memory-remember/tasks.md` 5.1. `skill-engine` 5.1, 5.3, 5.4 y 8.2; `hardening` 5.4 (el aviso de la CLI sin marca: el test falla); `approval-buttons` 7.1 (mutantes M1 a M4 del armado); mutaciones SEC-12 de la tabla (la caducidad en el momento de consumir y el hash de la propuesta, de la revisión independiente). Code mode, tramo 2: `code-mode` 4.5 (cambiar lo ejecutado, lo hasheado o lo mostrado; otra solicitud; dos usos; caducidad: cada uno deniega).
**Windows:** código puro y SQL; los tests de esta fila pasaron en la ejecución de `57c413d`, salvo `tests/unit/test_skill_approval.py::test_granted_approval_that_expires_while_the_effect_is_busy_is_not_consumed`, añadido en `feature/hardening`, que pasó en la ejecución de `a9c51fe`. Los tests de `tests/security/test_audit_findings.py` pasaron en la ejecución de `a9c51fe`. Sobre `develop` = `79cde60` (2026-11-27), `tests/unit/test_shell_tui_buttons.py::test_keys_typed_ahead_of_the_box_cannot_approve` falló en cada ejecución: el armado solo por reloj caducaba en esa máquina y un Tab y un Enter llegados después aprobaron (`approval-buttons` D9). La corrección se sostiene en Windows sobre `a9c51fe`: `tests/unit/test_shell_tui_arming.py`, que reproduce esa traza y una parada del bucle, y `tests/unit/test_shell_tui_buttons.py` pasaron en reposo y otra vez mientras corría la batería completa, con una carga de CPU del 11 al 67 % (`approval-buttons` 7.3). Los tests de `code-mode` 4.x pasaron en la ejecución de `a9c51fe`, salvo un test de plazo del plan (ver arriba).
**Límites:** unas teclas que el terminal o una sesión remota retengan más de medio segundo y entreguen tras un silencio llegan como teclas nuevas (`approval-buttons` D9). No prueba que haya una persona delante (límite aceptado por Wilson el 2026-11-24; ver la deuda conocida): un programa que maneje la terminal de la persona puede escribir el código, y en la pantalla completa pulsar el botón de aprobación (en `develop` desde `1b460ea`) igual que ella. El aviso puede engañar sobre qué se aprueba solo dentro del contenido marcado: lo aprobado es siempre el hash mostrado. Los tests inyectan una terminal falsa: el camino real con `isatty()` e `input()` no lo ejercita ningún test (no hay `pty` en Windows); lo cubren la demo de Wilson (`skill-engine` 7.7, abierta) y el test por subproceso de que sin terminal se espera (código 3).

## SEC-13 · Vault work intenta sincronizar

**Propiedad:** el harness no copia, sube ni sincroniza el vault, y su única escritura en él es una nota de decisión nueva en `Decisiones/` tras una aprobación.
**Estado:** parcial
**Requisitos:**
- `openspec/specs/memory-vault/spec.md` · El harness no copia, sincroniza ni modifica el vault
- `openspec/changes/architecture-skills-llm/specs/memory-vault/spec.md` · El harness no copia, sincroniza ni modifica el vault
- `openspec/changes/architecture-skills-llm/specs/decision-notes/spec.md` · Única escritura del harness en el vault
- `openspec/specs/memory-maintenance/spec.md` · Informe determinista y sin escrituras
**Tests:**
- `tests/security/test_memory_no_writes.py::test_memory_package_has_no_copy_upload_or_write_path`
- `tests/security/test_memory_no_writes.py::test_the_allowlist_says_no`
- `tests/security/test_memory_no_writes.py::test_each_write_primitive_is_where_it_belongs_and_no_more`
- `tests/security/test_memory_no_writes.py::test_memory_commands_never_load_the_writer`
- `tests/security/test_memory_no_writes.py::test_no_memory_command_writes_outside_the_data_dir`
- `tests/security/test_memory_no_writes.py::test_an_approved_run_adds_exactly_one_file_to_the_vault`
- `tests/security/test_memory_hardening.py::test_data_dir_inside_the_vault_refused_by_memory_commands`
- `tests/integration/test_hls_review.py::test_the_review_writes_nothing_in_the_vault`
**Control negativo:** `project-memory` 8.7 y 8.13 (archivado); `architecture-skills-llm` 7.6 y 7.8; mutación SEC-13 de la tabla.
**Windows:** los tests de esta fila pasaron en la ejecución de `57c413d`; la escritura de la nota en una carpeta de OneDrive no se ha comprobado (`architecture-skills-llm` 7.11, NOT RUN).
**Límites:** el test estructural mira solo `harness/memory/`; fuera de ese paquete lo que vale son las huellas del vault antes y después de los comandos probados. El harness no detecta ni impide que otro programa (OneDrive, iCloud) sincronice el vault (decisión del 2026-11-24).

## SEC-14 · Skill malicioso o script arbitrario

**Propiedad:** un Skill solo contiene ficheros declarativos de una lista cerrada y un workflow de esquema cerrado; el harness nunca ejecuta ni carga código de un Skill, y los efectos son de una lista cerrada del harness.
**Estado:** cubierto
**Requisitos:**
- `openspec/changes/skill-engine/specs/skill-definition/spec.md` · Solo ficheros declarativos permitidos
- `openspec/changes/skill-engine/specs/skill-definition/spec.md` · Workflow declarativo y cerrado
- `openspec/changes/skill-engine/specs/skill-definition/spec.md` · Referencias resueltas al cargar
- `openspec/changes/skill-engine/specs/human-approval/spec.md` · Efectos de una lista cerrada
**Tests:**
- `tests/unit/test_skill_definition.py::test_invalid_fixtures`
- `tests/unit/test_skill_definition.py::test_a_file_outside_the_closed_list_invalidates_the_skill`
- `tests/unit/test_skill_definition.py::test_unknown_step_kind`
- `tests/unit/test_skill_definition.py::test_expression_in_a_template`
- `tests/unit/test_skill_engine.py::test_invalid_skill_is_not_run`
- `tests/unit/test_skill_approval.py::test_unknown_effect`
- `tests/security/test_mcp_structure.py::test_the_mcp_package_has_no_other_way_to_a_process_or_a_socket`
- `tests/unit/test_shell_plan.py::test_plan_has_no_short_form`
**Control negativo:** `skill-engine` 2.2 y 2.3; mutaciones SEC-14 de la tabla (dos de la revisión independiente). Code mode, tramo 2: `code-mode` 4.5b (`/pla` y `/p` no son `/plan`).
**Windows:** los casos con enlaces simbólicos en la carpeta del Skill se omiten donde no se pueden crear; el resto pasó en la ejecución de `57c413d`, salvo `tests/unit/test_skill_definition.py::test_a_file_outside_the_closed_list_invalidates_the_skill`, añadido en `feature/hardening`, que pasó en la ejecución de `a9c51fe`. Los tests de `code-mode` 4.x pasaron en la ejecución de `a9c51fe`, salvo un test de plazo del plan (ver arriba).
**Límites:** un servidor MCP de la lista local es código arbitrario por diseño: corre con los permisos de la cuenta y el harness no lo encierra (lo dice `SECURITY.md`). La sugerencia de Skills por IA y los scripts dentro de un Skill están fuera del alcance hasta después del MVP.

## SEC-15 · Límite de pasos/tamaño/timeout

**Propiedad:** cada ejecución tiene límites de pasos, tamaño y tiempo, y al pasarlos se detiene con un error registrado, también si el otro extremo no coopera.
**Estado:** cubierto
**Requisitos:**
- `openspec/changes/skill-engine/specs/skill-definition/spec.md` · Límites de un Skill en disco
- `openspec/changes/skill-engine/specs/skill-execution/spec.md` · Límites de ejecución
- `openspec/changes/skill-engine/specs/skill-execution/spec.md` · Entradas declaradas y acotadas
- `openspec/changes/mcp-gateway/specs/mcp-client/spec.md` · Límites de tamaño
- `openspec/changes/mcp-gateway/specs/mcp-client/spec.md` · Plazos duros
- `openspec/changes/code-mode/specs/code-mode/spec.md` · Ejecución paso a paso por la pasarela
- `openspec/changes/code-mode/specs/code-mode/spec.md` · Topes de lo que se envía
- `openspec/changes/workspace-search/specs/workspace-search/spec.md` · Topes y orden determinista
- `openspec/changes/workspace-search/specs/workspace-search/spec.md` · Un patrón lento no bloquea la sesión
- `openspec/changes/workspace-search/specs/workspace-search/spec.md` · El buscador no sobrevive al harness
- `openspec/changes/memory-remember/specs/memory-remember/spec.md` · La nota cabe entera en el recuerdo
- `openspec/changes/memory-recall/specs/memory-recall/spec.md` · La sección tiene su propio tope y lo dice
- `openspec/changes/memory-recall/specs/memory-recall/spec.md` · El arranque carga la memoria por estructura
**Tests:**
- `tests/unit/test_skill_limits.py::test_response_too_large`
- `tests/unit/test_skill_limits.py::test_run_time_limit`
- `tests/unit/test_skill_definition.py::test_too_many_steps`
- `tests/unit/test_skill_definition.py::test_too_many_files`
- `tests/unit/test_skill_definition.py::test_too_large_in_total`
- `tests/unit/test_skill_definition.py::test_too_many_inputs`
- `tests/unit/test_skill_limits.py::test_prompt_too_large`
- `tests/unit/test_skill_engine.py::test_inputs_checked_before_the_run`
- `tests/integration/test_skill_cli_run.py::test_input_file_too_large`
- `tests/integration/test_mcp_cli.py::test_a_result_over_the_limit_is_refused_and_not_printed`
- `tests/integration/test_mcp_cli.py::test_a_tool_that_never_ends`
- `tests/integration/test_mcp_review.py::test_a_session_process_stuck_in_c_code_is_killed_at_the_deadline`
- `tests/integration/test_mcp_review.py::test_a_server_flooding_stderr_is_capped_and_stopped`
- `tests/unit/test_strict_json.py::test_deep_nesting_is_refused_without_recursion`
- `tests/unit/test_decisions.py::test_escaping_is_linear_in_the_size_of_the_input`
- `tests/security/test_audit_findings.py::test_a_reply_longer_than_the_cap_is_cut_in_python_and_reported`
- `tests/browser/test_copilot_provider.py::test_huge_reply_is_read_up_to_the_cap`
- `tests/security/test_audit_findings.py::test_the_duplicate_pass_stops_at_its_budget_and_says_so`
- `tests/security/test_audit_findings.py::test_many_links_to_one_missing_name_search_for_a_fix_once`
- `tests/unit/test_shell_plan.py::test_the_first_failing_step_stops_the_plan`
- `tests/unit/test_shell_plan.py::test_the_plan_deadline_ends_a_step_in_course`
- `tests/unit/test_shell_plan.py::test_a_single_hung_step_ends_as_its_own_timeout`
- `tests/unit/test_shell_plan.py::test_ctrl_c_while_a_step_runs_stops_the_plan_and_its_tree`
- `tests/unit/test_mcp_plan_prompt.py::test_too_many_tools_or_characters_are_refused`
- `tests/unit/test_mcp_loop.py::test_the_largest_turn_fits_its_cap`
- `tests/unit/test_mcp_loop.py::test_a_turn_over_its_cap_is_never_composed`
- `tests/unit/test_mcp_loop.py::test_a_huge_result_is_cut_in_the_middle_with_a_mark`
- `tests/unit/test_mcp_loop.py::test_any_other_cap_is_refused_before_anything_is_sent`
- `tests/unit/test_shell_agent.py::test_the_cap_then_one_closing_turn_whose_reply_is_never_read`
- `tests/unit/test_workspace_shell.py::test_a_long_listing_is_cut_at_its_bound`
- `tests/unit/test_workspace_shell.py::test_a_read_that_does_not_answer_ends_at_its_call_timeout`
- `tests/unit/test_workspace_shell.py::test_a_stop_cuts_a_read_that_does_not_answer`
- `tests/unit/test_workspace_shell.py::test_what_one_loop_sends_of_the_folder_is_bounded`
- `tests/unit/test_workspace_search.py::test_more_files_than_the_bound_says_how_many_more`
- `tests/unit/test_workspace_search.py::test_more_matches_than_the_bound_says_how_many_more`
- `tests/unit/test_workspace_search.py::test_the_walk_stops_at_its_bound_and_says_so`
- `tests/unit/test_workspace_search.py::test_the_output_is_cut_at_sixteen_kib`
- `tests/unit/test_workspace_search.py::test_catastrophic_backtracking_is_cut_and_its_process_is_gone`
- `tests/unit/test_workspace_search.py::test_a_slow_pattern_without_groups_is_cut_too`
- `tests/unit/test_workspace_search.py::test_the_session_keeps_answering_while_a_pattern_is_slow`
- `tests/unit/test_workspace_search.py::test_the_walk_enters_thirty_two_nested_folders`
- `tests/unit/test_workspace_search.py::test_a_slow_pattern_is_cut_at_what_is_left_of_the_call`
- `tests/unit/test_workspace_search.py::test_a_matcher_left_searching_ends_itself`
- `tests/unit/test_workspace_search.py::test_a_matcher_out_of_processor_time_ends_itself`
- `tests/unit/test_workspace_search.py::test_an_idle_matcher_ends_itself_after_its_idle_time`
- `tests/unit/test_workspace_search.py::test_leaving_kills_a_matcher_still_searching`
- `tests/unit/test_workspace_search.py::test_a_harness_that_exits_mid_search_leaves_no_matcher_behind`
- `tests/unit/test_memory_remember_flow.py::test_a_note_that_recall_would_cut_is_refused_before_the_box`
- `tests/unit/test_memory_remember_flow.py::test_the_largest_note_allowed_is_recalled_whole`
- `tests/unit/test_memory_recall.py::test_a_preference_that_does_not_fit_is_left_out_whole_and_named`
- `tests/unit/test_memory_recall.py::test_the_index_is_cut_at_a_whole_line_with_its_mark`
- `tests/unit/test_memory_recall_shell.py::test_an_omitted_preference_is_counted_and_named`
- `tests/unit/test_memory_recall_shell.py::test_the_project_block_keeps_its_room`
**Control negativo:** Las preferencias y el arranque (`memory-recall`, corte A) añaden sus requisitos y tests sin cambiar el estado; su control negativo son los mutantes M5, M5b y M6 de `openspec/changes/memory-recall/tasks.md` A.4. `/remember` (`memory-remember`, tramo T1) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/memory-remember/tasks.md` 5.1. La búsqueda en la carpeta de trabajo (`workspace-search`, tramo B5) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-search/tasks.md` 5.1. La carpeta de trabajo en la conversación (tramo B2) añade sus requisitos y tests sin cambiar el estado; su control negativo es la tabla de mutaciones de `openspec/changes/workspace-tools/tasks.md` 3.10. `skill-engine` 2.5 y 6.1; `mcp-gateway` 3.3 y 3.6; `copilot-web-provider` 4.4 (sin el límite de lectura, su test falla); `hardening` 5.5 y 5.7; mutaciones SEC-15 de la tabla. Code mode, tramo 2: `code-mode` 4.6 (primer fallo, plazo total e interrupción).
**Windows:** los tests de plazos usan márgenes de tiempo: en la ejecución de `57c413d`, `tests/integration/test_mcp_cli.py::test_a_tool_that_never_ends` venció una vez con la máquina cargada y pasó 5 de 5 solo; el resto de los tests sin marca `edge` de esta fila pasaron. Los tests de `tests/browser/` (marca `edge`) usan Edge contra el chat sintético local y se omiten donde Edge no se puede lanzar; en Windows se ejecutaron por primera vez sobre `a9c51fe` y pasaron, salvo un caso de `response-mode` que no es de esta fila (ver arriba). Los tests de `tests/security/test_audit_findings.py` pasaron en la ejecución de `a9c51fe`. Los tests de `code-mode` 4.x pasaron en la ejecución de `a9c51fe`, salvo un test de plazo del plan (ver arriba). De `workspace-search` (revisión de #55), en Windows se omiten el del tope de procesador (no hay `resource`) y el del harness que sale en mitad de una búsqueda (no hay una sonda de vida inofensiva para un proceso ajeno); sus otros tests de esta fila están NOT RUN en Windows.
**Límites:** SQLite crece sin retención ni purga, y no hay rotación de logs salvo la de una generación (`.1`) de los logs de stderr MCP, que ningún test comprueba (aplazado, proyecto educativo). Con el Mock, la respuesta de `ask` no tiene tope propio (la del Mock es sintética); con Copilot, se leen como mucho 200 000 caracteres, comprobado en la página y otra vez en Python. `memory maintain --dry-run` compara como mucho 100 000 pares de nombres por pasada y avisa al pararse; la búsqueda de encabezados de un paso `validate` sigue siendo cuadrática en el peor caso (deuda conocida 13).

## SEC-16 · Escritura en la carpeta de trabajo

**Propiedad:** el harness solo crea o edita un fichero de la carpeta de trabajo después de que la persona apruebe en su caja el diff exacto de ese fichero; lo escrito es lo mostrado (por hash), nunca sale de la raíz, nunca sobrescribe con `write`, nunca edita lo que no se leyó o cambió desde la lectura, y `/plan` (modo plan) no escribe. Desde `agent-by-default` (2026-11-29) escribe el agente, un mensaje normal o `/agent`: nunca por regla ni sin terminal interactiva, como mucho 10 cambios por mensaje, un cambio rechazado no se vuelve a pedir (reconocido por su efecto: el fichero y el SHA-256 de lo que dejaría), la tercera caja rechazada para el bucle, una caja sin respuesta para el bucle y ningún detalle enviado al modelo lleva una ruta absoluta. `/undo` deshace la última edición aplicada y pasa por encima de las creaciones más recientes, que nombra y no borra. `/undo` (`workspace-undo`) lo pide solo la persona, deshace solo la última escritura aplicada de la sesión tras su propia caja, un nivel, nunca borra y nunca pisa un fichero que cambió desde que el harness lo escribió.
**Estado:** parcial
**Requisitos:**
- `openspec/changes/workspace-write/specs/workspace-write/spec.md` · Crear solo un fichero nuevo
- `openspec/changes/workspace-write/specs/workspace-write/spec.md` · Editar por texto exacto y único
- `openspec/changes/workspace-write/specs/workspace-write/spec.md` · Leer antes de editar
- `openspec/changes/workspace-write/specs/workspace-write/spec.md` · Mismo confinamiento que las lecturas
- `openspec/changes/workspace-write/specs/workspace-write/spec.md` · Contenido que se puede mostrar tal cual
- `openspec/changes/workspace-write/specs/workspace-write/spec.md` · Una aprobación por fichero ligada a lo mostrado
- `openspec/changes/workspace-write/specs/workspace-write/spec.md` · Fichero cambiado mientras la caja está abierta
- `openspec/changes/workspace-write/specs/workspace-write/spec.md` · Escritura atómica que conserva el formato
- `openspec/changes/workspace-write/specs/workspace-write/spec.md` · Escritura interrumpida
- `openspec/changes/workspace-write/specs/workspace-write/spec.md` · Copia previa para deshacer
- `openspec/changes/workspace-write/specs/workspace-write/spec.md` · Auditoría de una escritura sin contenido
- `openspec/changes/agent-by-default/specs/workspace-write/spec.md` · Escrituras solo desde el agente y nunca mezcladas
- `openspec/changes/agent-by-default/specs/agent-default/spec.md` · Ninguna escritura sin su caja
- `openspec/changes/agent-by-default/specs/agent-default/spec.md` · El modo plan no escribe
- `openspec/changes/agent-by-default/specs/agent-default/spec.md` · Un cambio rechazado no se vuelve a pedir
- `openspec/changes/agent-by-default/specs/agent-default/spec.md` · Una caja sin respuesta para el bucle
- `openspec/changes/agent-by-default/specs/agent-default/spec.md` · Tope de cambios por bucle
- `openspec/changes/agent-by-default/specs/agent-default/spec.md` · Tope de rechazos por bucle
- `openspec/changes/agent-by-default/specs/agent-default/spec.md` · Lo que vuelve al modelo tras un cambio
- `openspec/changes/agent-by-default/specs/agent-default/spec.md` · Un fichero no aprueba ni teclea comandos
- `openspec/changes/workspace-undo/specs/workspace-undo/spec.md` · Deshacer la última escritura aplicada de la sesión
- `openspec/changes/workspace-undo/specs/workspace-undo/spec.md` · Una caja con el diff exacto de vuelta
- `openspec/changes/workspace-undo/specs/workspace-undo/spec.md` · Nada se escribe sin aprobar
- `openspec/changes/workspace-undo/specs/workspace-undo/spec.md` · Rechazos sin escribir nada
- `openspec/changes/workspace-undo/specs/workspace-undo/spec.md` · Mismo confinamiento que las escrituras
- `openspec/changes/workspace-undo/specs/workspace-undo/spec.md` · Un fichero creado no se borra
- `openspec/changes/workspace-undo/specs/workspace-undo/spec.md` · Un solo nivel y sin rehacer
- `openspec/changes/workspace-undo/specs/workspace-undo/spec.md` · Solo la persona lo pide
- `openspec/changes/workspace-undo/specs/workspace-undo/spec.md` · Auditoría de un deshacer sin contenido
- `openspec/changes/loop-prompt-economy/specs/loop-prompt-economy/spec.md` · La caja muestra el cambio primero sin aflojar sus garantías
**Tests:**
- `tests/security/test_workspace_write_confinement.py::test_a_write_outside_the_rules_is_refused_and_nothing_changes`
- `tests/security/test_workspace_write_confinement.py::test_a_folder_link_on_the_path_is_refused`
- `tests/security/test_workspace_write_confinement.py::test_a_final_link_is_never_edited`
- `tests/security/test_workspace_write_confinement.py::test_a_link_planted_at_a_new_name_is_never_written_through`
- `tests/security/test_workspace_write_confinement.py::test_a_file_with_a_second_hard_link_is_not_edited`
- `tests/security/test_workspace_write_confinement.py::test_a_folder_swapped_for_a_link_before_publishing_is_refused`
- `tests/unit/test_workspace_write.py::test_write_never_overwrites_an_existing_file`
- `tests/unit/test_workspace_write.py::test_a_name_that_appears_just_before_publishing_is_not_overwritten`
- `tests/unit/test_workspace_write.py::test_a_file_not_read_is_not_edited`
- `tests/unit/test_workspace_write.py::test_a_file_changed_since_it_was_read_is_not_edited`
- `tests/unit/test_workspace_write.py::test_a_file_replaced_by_a_copy_since_it_was_read_is_not_edited`
- `tests/unit/test_workspace_write.py::test_a_file_changed_while_the_box_is_open_is_not_written`
- `tests/unit/test_workspace_write.py::test_what_is_applied_must_be_what_was_shown`
- `tests/unit/test_workspace_write.py::test_the_hash_covers_every_field_of_what_is_written_and_shown`
- `tests/unit/test_workspace_write.py::test_a_line_that_cannot_be_shown_as_it_is_is_refused`
- `tests/unit/test_workspace_write.py::test_a_credential_in_the_new_content_is_refused_never_masked`
- `tests/unit/test_workspace_write.py::test_a_diff_over_its_cap_is_refused_and_not_cut`
- `tests/unit/test_workspace_write.py::test_crlf_stays_crlf`
- `tests/unit/test_workspace_write.py::test_the_permission_bits_are_kept_and_a_read_only_file_is_refused`
- `tests/unit/test_workspace_write.py::test_a_result_that_cannot_be_confirmed_is_uncertain`
- `tests/unit/test_workspace_write.py::test_the_pre_image_is_kept_before_publishing_and_is_owner_only`
- `tests/unit/test_workspace_write_shell.py::test_a_message_reads_then_edits_with_the_exact_diff_and_one_box`
- `tests/unit/test_workspace_write_shell.py::test_a_rejected_box_writes_nothing`
- `tests/unit/test_workspace_write_shell.py::test_a_write_plan_asks_each_file_and_stops_at_the_first_not_written`
- `tests/unit/test_workspace_write_shell.py::test_a_box_answered_after_it_expired_writes_nothing`
- `tests/unit/test_workspace_write_shell.py::test_ctrl_c_at_the_box_writes_nothing`
- `tests/unit/test_workspace_write_shell.py::test_the_auto_read_rule_never_approves_a_write`
- `tests/unit/test_workspace_write_shell.py::test_agent_reads_then_edits_after_its_box_and_tells_the_model`
- `tests/unit/test_workspace_write_shell.py::test_plan_mode_cannot_write_even_when_the_model_asks`
- `tests/unit/test_workspace_write_shell.py::test_a_plan_of_writes_without_a_writer_is_refused`
- `tests/unit/test_agent_default.py::test_a_plain_message_reads_proposes_an_edit_asks_its_box_and_answers`
- `tests/unit/test_agent_default.py::test_plan_mode_reads_and_answers_and_writes_nothing`
- `tests/unit/test_agent_default.py::test_a_rejected_change_goes_back_and_the_model_answers`
- `tests/unit/test_agent_default.py::test_a_rejected_change_is_never_asked_again_in_the_loop`
- `tests/unit/test_agent_default.py::test_a_box_not_answered_writes_nothing_and_stops_the_loop`
- `tests/unit/test_agent_default.py::test_a_box_answered_after_it_expired_writes_nothing_and_stops`
- `tests/unit/test_agent_default.py::test_a_terminal_that_is_not_interactive_writes_nothing`
- `tests/unit/test_agent_default.py::test_ctrl_c_at_a_box_writes_nothing_and_stops_the_loop`
- `tests/unit/test_agent_default.py::test_the_auto_read_rule_never_approves_a_change_of_the_agent`
- `tests/unit/test_agent_default.py::test_a_plan_mixing_a_read_and_an_edit_is_refused_and_nothing_is_written`
- `tests/unit/test_agent_default.py::test_a_loop_asks_at_most_its_bound_of_changes`
- `tests/unit/test_agent_default.py::test_a_file_cannot_forge_an_approval_or_a_command`
- `tests/unit/test_agent_default.py::test_undo_puts_back_what_a_plain_message_wrote`
- `tests/unit/test_agent_default.py::test_the_same_change_worded_otherwise_is_not_asked_again`
- `tests/unit/test_agent_default.py::test_the_third_rejection_in_a_loop_stops_it`
- `tests/unit/test_agent_default.py::test_undo_passes_over_a_created_file_and_undoes_the_edit_before_it`
- `tests/unit/test_agent_default.py::test_undo_with_only_created_files_refuses_and_names_them`
- `tests/unit/test_agent_default.py::test_no_absolute_path_reaches_the_provider_on_an_error`
- `tests/unit/test_agent_default.py::test_plan_mode_is_given_no_writer_and_a_message_is`
- `tests/unit/test_workspace_write_shell.py::test_a_plan_mixing_reads_and_writes_is_refused`
- `tests/unit/test_workspace_write_audit.py::test_the_rows_hold_hashes_and_sizes_never_the_path`
- `tests/unit/test_workspace_write_audit.py::test_a_write_left_applying_by_a_dead_process_becomes_uncertain`
- `tests/integration/test_workspace_write_cli.py::test_without_an_interactive_terminal_nothing_is_written`
- `tests/integration/test_workspace_write_cli.py::test_a_rejection_writes_nothing_and_the_audit_holds_no_text`
- `tests/unit/test_workspace_write_review.py::test_an_edit_never_removes_the_final_newline_unseen`
- `tests/unit/test_workspace_write_review.py::test_an_edit_that_adds_the_final_newline_shows_it`
- `tests/unit/test_workspace_write_review.py::test_lines_that_look_like_headers_are_counted_and_made_visible`
- `tests/unit/test_workspace_write_review.py::test_a_hostile_old_line_is_shown_visible_and_never_raises`
- `tests/unit/test_workspace_write_review.py::test_an_unexpected_error_in_a_change_closes_its_rows`
- `tests/unit/test_workspace_write_review.py::test_edit_matches_whole_lines_only`
- `tests/unit/test_workspace_write_review.py::test_files_python_runs_by_itself_are_refused`
- `tests/unit/test_workspace_write_tui.py::test_a_long_diff_arms_late_and_approves_only_once_its_end_is_shown`
- `tests/unit/test_workspace_undo.py::test_an_approved_edit_is_undone_with_its_own_box`
- `tests/unit/test_workspace_undo.py::test_only_the_last_file_written_is_undone`
- `tests/unit/test_workspace_undo.py::test_an_uncertain_last_write_is_not_undone`
- `tests/unit/test_workspace_undo.py::test_a_rejected_box_undoes_nothing`
- `tests/unit/test_workspace_undo.py::test_a_box_answered_after_it_expired_undoes_nothing`
- `tests/unit/test_workspace_undo.py::test_ctrl_c_at_the_box_undoes_nothing`
- `tests/unit/test_workspace_undo.py::test_the_undo_hash_is_not_a_write_hash`
- `tests/unit/test_workspace_undo.py::test_a_file_changed_after_the_write_is_left_alone`
- `tests/unit/test_workspace_undo.py::test_a_file_changed_while_the_box_is_open_is_not_written`
- `tests/unit/test_workspace_undo.py::test_a_pre_image_that_is_not_its_writes_is_refused`
- `tests/unit/test_workspace_undo.py::test_another_work_folder_is_not_undone`
- `tests/unit/test_workspace_undo.py::test_a_replaced_work_folder_is_not_undone`
- `tests/unit/test_workspace_undo.py::test_a_folder_swapped_for_a_link_is_not_written_through`
- `tests/unit/test_workspace_undo.py::test_a_path_the_write_rules_refuse_is_not_undone`
- `tests/unit/test_workspace_undo.py::test_a_created_file_is_never_deleted`
- `tests/unit/test_workspace_undo.py::test_a_second_undo_has_nothing_to_undo`
- `tests/unit/test_loop_prompt_economy_box.py::test_the_box_shows_the_file_its_change_and_the_warning_first_then_the_diff_then_details`
- `tests/unit/test_loop_prompt_economy_box.py::test_the_hash_domain_is_unchanged_and_binds_the_diff_not_the_layout`
- `tests/unit/test_loop_prompt_economy_box.py::test_in_every_style_the_box_keeps_its_warning_its_exact_diff_and_escapes`
- `tests/unit/test_loop_prompt_economy_box.py::test_the_full_screen_box_puts_the_details_below_and_approve_still_waits_for_the_end`
- `tests/unit/test_workspace_undo_shell.py::test_a_plan_naming_undo_is_refused_in_plan_and_in_agent`
- `tests/unit/test_workspace_undo_shell.py::test_agent_cannot_undo`
- `tests/unit/test_workspace_undo_shell.py::test_undo_is_typed_in_full_only`
- `tests/unit/test_workspace_undo_audit.py::test_the_rows_hold_hashes_and_sizes_never_the_path`
- `tests/unit/test_workspace_undo_audit.py::test_the_database_refuses_a_second_applied_undo_of_one_write`
- `tests/unit/test_workspace_undo_audit.py::test_an_undo_left_applying_by_a_dead_process_becomes_uncertain`
- `tests/unit/test_workspace_undo_review.py::test_an_undo_whose_rows_cannot_be_closed_is_uncertain_not_unwritten`
- `tests/unit/test_workspace_undo_review.py::test_a_write_whose_rows_cannot_be_closed_is_uncertain_not_unwritten`
- `tests/unit/test_workspace_undo_review.py::test_two_migrations_with_one_number_are_refused`
- `tests/unit/test_workspace_undo_review.py::test_the_loser_of_two_undos_is_recorded_as_approved_and_already_undone`
- `tests/unit/test_workspace_undo_review.py::test_a_pre_image_of_a_file_at_the_cap_with_a_long_accented_path_is_read_back`
- `tests/unit/test_workspace_undo_review.py::test_a_returning_line_with_a_tab_is_written_back_and_shown_visible`
- `tests/unit/test_workspace_undo_review.py::test_undo_while_a_plan_is_in_course_is_a_closed_refusal_with_its_row`
- `tests/unit/test_workspace_undo_review.py::test_a_write_row_whose_sizes_disagree_with_its_copy_opens_no_box`
**Control negativo:** las mutaciones de la revisión independiente de `1adfc1f` (`openspec/changes/workspace-write/tasks.md` 8.1–8.7, 11 más, todas muertas) y la tabla de mutaciones de `openspec/changes/workspace-write/tasks.md` 7.1 (11 mutaciones, todas muertas: ruta fuera, nombre prohibido, carpeta cambiada por un enlace, enlace duro, escritura sin aprobación, mostrado distinto de escrito, edición sin lectura, sobrescritura con `write`, `/agent` con escrituras en su vista, plan de escrituras dentro del bucle y escrituras por la regla de lectura; las dos de `/agent` quedan sustituidas por las de `agent-by-default`). El agente por defecto: la tabla de mutaciones de `openspec/changes/agent-by-default/tasks.md` 5.1 (10 mutantes, 9 muertos: el que da escritor al modo plan sobrevivía solo, porque la vista sin escrituras lo para) y la de 9.2 tras la revisión independiente de #60 (7 mutantes, todos muertos, también ese). `/undo`: la tabla de mutaciones de `openspec/changes/workspace-undo/tasks.md` 5.1 (cambiado desde la escritura, aprobación obligatoria, reglas de la ruta, camino real, un nivel, el modelo sin la herramienta).
**Windows:** NOT RUN (`feature/workspace-write` y `feature/workspace-undo`, 2026-11-28). Los tests que crean enlaces simbólicos o enlaces duros se omiten donde la cuenta no puede crearlos (también `test_a_folder_swapped_for_a_link_is_not_written_through` de `/undo`), y el de los bits de permiso se omite sin `os.getuid`: **el rechazo de enlaces y la conservación del modo están probados solo en macOS**. El código no tiene ramas por plataforma; en Windows `os.replace` sobre un fichero abierto por otro programa falla y se informa `target_busy` (simulado en macOS).
**Límites:** entre la última comprobación de identidad y la publicación (milisegundos) quien pueda escribir en la carpeta puede cambiarla; no hay `openat` portable (deuda conocida 18). No hay cerrojo entre procesos: dos harness escribiendo el mismo fichero se detectan por hash, no se impiden. `/undo` deshace un solo nivel, la última edición del agente en la sesión (no la CLI; pasa por encima de las creaciones más recientes), nunca borra un fichero creado (`created_file`) y no deshace si la copia ya se borró por el tope de 20 (`pre_image_missing`); publica con la misma ventana de milisegundos. No se borra ni se mueve nada. El contenido que la persona aprueba puede ser ejecutado después por otra herramienta (make, npm, pytest): la caja lo avisa, el harness no lo impide.

## SEC-17 · Ejecución de órdenes en la carpeta de trabajo

**Propiedad:** el harness solo ejecuta un programa en la carpeta de trabajo cuando la persona lo pide con `/run` o el agente lo propone (un mensaje normal o `/agent`, nunca `/plan`), y la persona aprueba en su caja las palabras exactas, el programa resuelto, la carpeta, los nombres del entorno y los límites, con el aviso de que no hay sandbox; sin shell, con el entorno por lista blanca, stdin cerrado, un plazo que termina su grupo de procesos, una orden a la vez y la salida acotada y redactada como texto ajeno, que `/run` no envía a nadie; ni el modelo ni una salida disparan o aprueban una ejecución, y las filas no guardan palabras, rutas ni salida.
**Estado:** parcial
**Requisitos:**
- `openspec/changes/code-run/specs/code-execution/spec.md` · Solo la persona pide una ejecución
- `openspec/changes/code-run/specs/code-execution/spec.md` · Una lista de palabras sin shell
- `openspec/changes/code-run/specs/code-execution/spec.md` · El programa se resuelve en el PATH del arranque
- `openspec/changes/code-run/specs/code-execution/spec.md` · Shells y elevación rechazados por nombre
- `openspec/changes/code-run/specs/code-execution/spec.md` · Carpeta de la orden confinada
- `openspec/changes/code-run/specs/code-execution/spec.md` · Entorno por lista blanca
- `openspec/changes/code-run/specs/code-execution/spec.md` · Una caja por ejecución ligada a lo mostrado
- `openspec/changes/code-run/specs/code-execution/spec.md` · La caja dice lo que la orden puede hacer
- `openspec/changes/code-run/specs/code-execution/spec.md` · Plazo que termina el grupo de procesos
- `openspec/changes/code-run/specs/code-execution/spec.md` · Salida acotada como texto ajeno
- `openspec/changes/code-run/specs/code-execution/spec.md` · /run muestra la salida y no la envía
- `openspec/changes/code-run/specs/code-execution/spec.md` · Auditoría de una ejecución sin contenido
- `openspec/changes/code-run/specs/code-execution/spec.md` · Una ejecución interrumpida queda incierta
- `openspec/changes/code-run/specs/code-execution/spec.md` · La ejecución como paso del bucle
- `openspec/changes/code-run/specs/code-execution/spec.md` · Modo plan y límite por bucle
- `openspec/changes/code-run/specs/code-execution/spec.md` · Un paso de ejecución por plan
- `openspec/changes/code-run/specs/code-execution/spec.md` · Una orden rechazada no se vuelve a pedir
- `openspec/changes/code-run/specs/code-execution/spec.md` · El resultado de una orden vuelve como datos
- `openspec/changes/code-run/specs/code-execution/spec.md` · La caja de una orden del modelo dice adónde va y qué puede leer
- `openspec/changes/code-run/specs/code-execution/spec.md` · Una orden del modelo no nombra lo que el harness nunca lee
- `openspec/changes/code-run/specs/code-execution/spec.md` · Approve exige haber mostrado cada línea de la caja
**Tests:**
- `tests/unit/test_workspace_run.py::test_argv_outside_its_shape_is_refused`
- `tests/unit/test_workspace_run.py::test_shell_characters_inside_a_word_are_plain_text`
- `tests/unit/test_workspace_run.py::test_arguments_reach_the_program_literally_with_no_shell`
- `tests/unit/test_workspace_run.py::test_only_the_allow_list_reaches_the_command`
- `tests/unit/test_workspace_run.py::test_the_child_sees_exactly_the_allow_listed_environment`
- `tests/unit/test_workspace_run.py::test_a_relative_path_entry_never_finds_a_program`
- `tests/unit/test_workspace_run.py::test_shells_elevation_and_escapes_are_refused`
- `tests/unit/test_workspace_run.py::test_a_link_to_a_shell_under_another_name_is_refused`
- `tests/unit/test_workspace_run.py::test_batch_files_are_refused`
- `tests/unit/test_workspace_run.py::test_a_working_directory_outside_or_odd_is_refused`
- `tests/unit/test_workspace_run.py::test_a_link_as_working_directory_is_refused`
- `tests/unit/test_workspace_run.py::test_a_timeout_outside_its_bounds_is_refused`
- `tests/unit/test_workspace_run.py::test_stdin_is_closed`
- `tests/unit/test_workspace_run.py::test_the_timeout_ends_the_command_and_its_children`
- `tests/unit/test_workspace_run.py::test_a_stop_ends_the_tree_as_interrupted`
- `tests/unit/test_workspace_run.py::test_a_child_left_behind_after_a_clean_exit_is_ended_too`
- `tests/unit/test_workspace_run.py::test_large_output_keeps_its_head_and_tail_and_counts_the_rest`
- `tests/unit/test_workspace_run.py::test_output_is_redacted_and_made_visible`
- `tests/unit/test_workspace_run.py::test_a_private_key_split_across_lines_is_redacted`
- `tests/unit/test_workspace_run.py::test_only_one_command_runs_at_a_time`
- `tests/unit/test_workspace_run_flow.py::test_the_box_shows_the_exact_command_and_says_there_is_no_sandbox`
- `tests/unit/test_workspace_run_flow.py::test_a_rejected_box_runs_nothing_and_leaves_its_row`
- `tests/unit/test_workspace_run_flow.py::test_a_non_interactive_terminal_shows_the_box_and_runs_nothing`
- `tests/unit/test_workspace_run_flow.py::test_a_box_answered_after_it_expired_runs_nothing`
- `tests/unit/test_workspace_run_flow.py::test_a_granted_box_runs_the_command_and_records_no_argument`
- `tests/unit/test_workspace_run_flow.py::test_a_program_changed_while_the_box_is_open_does_not_run`
- `tests/unit/test_workspace_run_flow.py::test_a_program_of_the_folder_and_an_outside_path_add_warning_lines`
- `tests/unit/test_workspace_run_flow.py::test_the_hash_binds_what_the_box_shows`
- `tests/unit/test_workspace_run_flow.py::test_a_run_left_running_by_a_dead_process_becomes_uncertain`
- `tests/unit/test_workspace_run_flow.py::test_the_database_refuses_a_completed_run_without_a_grant`
- `tests/unit/test_workspace_run_shell.py::test_run_is_typed_in_full_only`
- `tests/unit/test_workspace_run_shell.py::test_a_reply_that_says_run_runs_nothing`
- `tests/unit/test_workspace_run_shell.py::test_output_that_says_run_or_approve_runs_nothing_more`
- `tests/unit/test_workspace_run_shell.py::test_a_plan_asking_to_run_runs_nothing`
- `tests/unit/test_workspace_run_shell.py::test_the_path_searched_is_the_one_of_the_start`
- `tests/unit/test_workspace_run_shell.py::test_ctrl_c_during_a_run_ends_its_tree`
- `tests/unit/test_workspace_run_shell.py::test_the_full_screen_runs_with_its_buttons`
- `tests/unit/test_workspace_run_step.py::test_send_off_withholds_the_output_but_the_person_still_sees_it`
- `tests/unit/test_workspace_run_step.py::test_without_a_grant_nothing_runs_whatever_the_model_wrote`
- `tests/unit/test_workspace_run_step.py::test_plan_mode_runs_nothing_and_shows_no_box`
- `tests/unit/test_workspace_run_step.py::test_a_loop_runs_at_most_its_limit`
- `tests/unit/test_workspace_run_review.py::test_the_lookup_never_uses_shutil_which`
- `tests/unit/test_workspace_run_review.py::test_the_frozen_pathext_finds_a_windows_program_and_the_live_one_is_ignored`
- `tests/unit/test_workspace_run_review.py::test_a_hit_is_always_in_one_of_the_frozen_entries`
- `tests/unit/test_workspace_run_review.py::test_a_key_whose_middle_is_cut_shows_no_body_line_and_no_end`
- `tests/unit/test_workspace_run_review.py::test_a_realistic_key_across_the_cut_shows_no_body_line`
- `tests/unit/test_workspace_run_review.py::test_body_lines_right_after_the_cut_of_an_open_key_are_masked`
- `tests/unit/test_workspace_run_review.py::test_the_status_line_says_the_group_was_ended_not_the_tree`
- `tests/unit/test_workspace_run_review.py::test_a_program_rewritten_in_place_with_its_size_and_mtime_kept_does_not_run`
- `tests/unit/test_workspace_run_review.py::test_a_space_other_than_the_ascii_one_is_refused`
- `tests/unit/test_workspace_run_review.py::test_find_exec_terminator_is_a_word_and_a_lone_semicolon_still_is_not`
- `tests/unit/test_workspace_run_review.py::test_the_refused_names_are_the_shells_and_the_elevations_only`
- `tests/unit/test_workspace_run_review.py::test_an_approval_code_of_one_box_never_approves_another`
- `tests/unit/test_workspace_run_review.py::test_a_word_that_names_a_file_of_the_folder_is_said_to_be_read_at_run_time`
- `tests/unit/test_workspace_run_review.py::test_an_outside_path_after_an_equals_or_an_at_is_noticed`
- `tests/unit/test_workspace_run_review.py::test_the_box_says_the_home_files_are_readable`
- `tests/unit/test_workspace_run_review.py::test_the_header_holds_no_path_so_any_path_length_fits`
- `tests/unit/test_workspace_run_loop.py::test_a_plain_message_reads_edits_runs_and_answers_with_the_output`
- `tests/unit/test_workspace_run_loop.py::test_the_box_is_the_run_box_and_says_the_output_goes_to_the_provider`
- `tests/unit/test_workspace_run_loop.py::test_plan_mode_offers_no_run_and_refuses_one`
- `tests/unit/test_workspace_run_loop.py::test_a_rejected_run_goes_back_and_the_same_run_again_stops_without_a_box`
- `tests/unit/test_workspace_run_loop.py::test_the_same_command_in_other_words_is_still_the_rejected_one`
- `tests/unit/test_workspace_run_loop.py::test_rejections_of_writes_and_runs_count_together`
- `tests/unit/test_workspace_run_loop.py::test_a_non_interactive_terminal_shows_the_box_runs_nothing_and_stops`
- `tests/unit/test_workspace_run_loop.py::test_a_box_not_answered_runs_nothing_and_stops_the_loop`
- `tests/unit/test_workspace_run_loop.py::test_a_loop_runs_at_most_five_commands`
- `tests/unit/test_workspace_run_loop.py::test_a_plan_mixing_kinds_or_two_commands_is_refused`
- `tests/unit/test_workspace_run_loop.py::test_with_send_off_the_person_sees_the_output_and_nothing_of_it_is_sent`
- `tests/unit/test_workspace_run_loop.py::test_output_that_forges_a_plan_a_code_or_harness_lines_causes_nothing`
- `tests/unit/test_workspace_run_loop.py::test_a_file_that_asks_for_a_run_cannot_run_one_without_its_box`
- `tests/unit/test_workspace_run_loop.py::test_the_view_without_writes_never_has_run_even_when_asked`
- `tests/unit/test_workspace_run_review2.py::test_a_model_command_naming_a_never_read_file_is_refused_before_any_box`
- `tests/unit/test_workspace_run_review2.py::test_a_model_command_whose_folder_is_a_never_read_one_is_refused`
- `tests/unit/test_workspace_run_review2.py::test_an_ordinary_word_is_not_a_never_read_name`
- `tests/unit/test_workspace_run_review2.py::test_the_person_may_run_a_command_naming_one_and_the_box_says_so`
- `tests/unit/test_workspace_run_review2.py::test_output_that_looks_like_a_credential_is_withheld_from_the_provider`
- `tests/unit/test_workspace_run_review2.py::test_ordinary_output_still_goes_back`
- `tests/unit/test_workspace_run_review2.py::test_the_box_of_a_model_run_says_it_can_read_what_the_harness_never_reads`
- `tests/unit/test_workspace_run_review2.py::test_with_send_off_the_plan_line_does_not_promise_the_next_turn`
- `tests/unit/test_workspace_run_review2.py::test_a_key_whose_begin_line_is_cut_by_the_head_bound_shows_no_body`
- `tests/unit/test_workspace_run_review2.py::test_only_real_absolute_paths_are_blanked`
- `tests/unit/test_workspace_run_review2.py::test_a_rejected_command_is_known_by_its_real_program`
- `tests/unit/test_workspace_run_review2.py::test_a_word_naming_a_file_the_agent_wrote_says_so`
- `tests/unit/test_workspace_run_review2.py::test_a_database_failure_after_an_approved_run_does_not_end_the_conversation`
- `tests/unit/test_workspace_run_review2.py::test_a_database_failure_after_an_approved_write_does_not_end_the_conversation`
- `tests/unit/test_workspace_run_review2.py::test_each_argv_row_is_one_json_string_no_word_can_fake_another_row`
- `tests/unit/test_workspace_run_step.py::test_a_line_with_a_credential_is_withheld`
- `tests/unit/test_approval_box_seen.py::test_approve_waits_until_every_line_of_the_box_was_drawn`
- `tests/unit/test_approval_box_seen.py::test_a_tiny_window_fails_closed_and_says_why`
- `tests/unit/test_shell_tui_buttons.py::test_a_window_too_small_for_the_proposal_says_so`
- `tests/unit/test_workspace_run_followup.py::test_a_line_that_holds_a_credential_is_caught`
- `tests/unit/test_workspace_run_followup.py::test_an_ordinary_line_goes_back`
- `tests/unit/test_workspace_run_followup.py::test_only_the_matching_lines_are_withheld`
- `tests/unit/test_workspace_run_followup.py::test_a_private_key_or_many_lines_withhold_everything`
- `tests/unit/test_workspace_run_followup.py::test_a_pattern_that_can_match_a_never_read_name_is_one`
- `tests/unit/test_workspace_run_followup.py::test_the_reviewer_case_find_with_a_pattern_is_refused`
- `tests/unit/test_workspace_run_followup.py::test_what_a_recursive_read_prints_does_not_go_back_whole`
- `tests/unit/test_workspace_run_followup.py::test_ordinary_test_output_goes_back_whole`
- `tests/unit/test_workspace_run_followup.py::test_a_path_in_a_file_url_or_after_a_dash_is_hidden`
- `tests/unit/test_workspace_run_followup.py::test_every_argv_row_is_ascii_so_no_quote_can_be_faked`
- `tests/unit/test_approval_box_settled.py::test_a_jump_that_skips_rows_does_not_count_them`
- `tests/unit/test_approval_box_settled.py::test_the_region_has_its_rows_from_the_first_frame`
- `tests/unit/test_approval_box_settled.py::test_a_window_that_shrinks_then_grows_counts_each_settled_screen`
- `tests/unit/test_workspace_runs_migration.py::test_every_database_ends_with_one_schema_that_stores_the_new_code`
- `tests/security/test_workspace_run_structure.py::test_the_work_folder_and_the_conversation_have_one_way_to_a_process`
- `tests/security/test_workspace_run_structure.py::test_the_command_is_started_exactly_once_with_a_list`
**Control negativo:** la tabla de mutaciones de `openspec/changes/code-run/tasks.md` 7.1, 9.2, 10.3 y 11.3 (71 mutaciones; M54–M71 de la revisión de #65, 13.4: los colores sin quitar, la rama de `Authorization` y su esquema, las cookies, la opción con espacio, `mysql -p`, el valor de solo letras, `…PASS`, `CREDS`, la cabecera de una clave sin enmascarar, `find -regex` y las URL `file:`, todas muertas; M38–M53 de la tercera revisión, 12.4: cada regla de la heurística de credenciales, los patrones, la retención por líneas y la disposición asentada, con M53 equivalente; M30–M37 de la segunda revisión: Approve con solo el final, la cabecera sin contar, una región diminuta, una orden del modelo que nombra `.env` (dos), la salida con credenciales enviada, la caja sin la línea de lo que una orden puede leer y la línea del plan con send off; M22–M29 del agente: caja obligatoria en el bucle, plan mode sin `run`, límite por bucle, send off, una orden rechazada que no se vuelve a pedir por las dos vías, una orden por plan y la salida sin rutas absolutas; las 21 primeras, todas muertas sobre `2e0a65a`: sin aprobación, `sh -c`, operadores aceptados, shells por nombre, solo el líder, stdin abierto, todo el entorno, PATH relativo, send off, carpeta sin confinar, modo plan, dos a la vez, programa sin comprobar, redacción por líneas, límite por bucle, un segundo sitio de proceso, `shutil.which`, la carpeta actual primero, una clave cortada sin enmascarar, la identidad sin `ctime` y el mismo valor en cada caja); `tests/security/test_workspace_run_structure.py::test_the_oracle_flags_every_form`.
**Windows:** NOT RUN (`feature/code-run`, 2026-11-29). El fin del grupo por Job Object, stderr por tubería con `create_windows_process`, la búsqueda a mano con el `PATHEXT` fijado (simulada en macOS), la identidad del programa (allí `st_ctime` es la creación), el rechazo de `.bat`/`.cmd`, `os.access(X_OK)`, la salida con CRLF, la pantalla completa de `/run` y la región única de la caja con sus filas dibujadas sobre una disposición asentada (`SeenRows`, `layout_settled`, en Windows Terminal y conhost) no se han ejecutado allí; los tests con enlaces simbólicos se omiten donde la cuenta no puede crearlos. El código no tiene ramas por plataforma.
**Límites:** **no hay sandbox**: la orden aprobada puede leer, cambiar y borrar ficheros, leer las credenciales de HOME (`~/.ssh`, `~/.aws`, `~/.npmrc`, `~/.netrc`, `~/.gitconfig`, el llavero), usar la red y lanzar procesos, y `pytest`, `npm test` o `make` ejecutan el código de la carpeta, que el modelo pudo escribir. Solo se liga el fichero del programa: lo que lee al correr (`t.py`) no (línea `files:`). Un proceso que llama a `setsid` o se demoniza sale del grupo y sobrevive; si el harness muere, en POSIX el grupo queda huérfano (la fila pasa a `uncertain`). El rechazo de shells y elevaciones por nombre es una comodidad, no un control; el aviso `paths:` es aproximado. No hay «permitir siempre». El agente puede proponer órdenes: el texto que lee puede convencerlo de proponer una dañina, y la caja es la única barrera; su salida vuelve al proveedor mientras `/workspace send` esté activo. Una orden aprobada puede leer lo que el harness nunca lee: el rechazo `denied_name_in_argv` de las órdenes del modelo y la retención de una salida que parece llevar credenciales son de mejor esfuerzo (una lectura recursiva o con comodín del propio programa, un nombre armado al correr, un homoglifo, una clave sin marcas o partida entre stdout y stderr pasan; una línea normal puede retenerse de más). Deuda conocida 20.

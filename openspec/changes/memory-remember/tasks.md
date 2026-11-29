# Tasks

Leyenda: **oráculo** = qué dice SÍ; **control negativo** = la mutación con la que ese oráculo tiene que decir NO antes de marcar la tarea; **recibo** = lo que se pega aquí al marcarla. Sin recibo, no se marca `[x]`.

## 1. Premisas

- [x] 1.1 Medir lo que el diseño da por hecho sobre `origin/develop` = `fff5708`: el escritor y sus tablas de colocación, quién importa `harness.memory.decisions`, la caja pública `write_flow.ask`, `render_diff(relative, None, text)`, `secret_kinds` y que el recuerdo ya cuenta una nota de `Memoria-CC/` con el proyecto en `tags`. Oráculo: `grep` y lectura (tabla «Context» del design).
  - Recibo (2026-11-29, macOS): `grep -rn "harness.memory.decisions" harness/` → solo `harness/skills/decision_effect.py`; `WRITER_PLACEMENT` fija `os.mkdir` en `write_decision`; `write_flow.ask(asker, header, rows, approval_hash, asked, button_question=…)` lo usa ya `/undo`; `notes.project_section` incluye `Memoria-CC/` por `tags`; la demo lo confirma (7 → 8 notas).
- [x] 1.2 Comprobar que la migración 017 está libre (revisado en 7.1: es la 019). Oráculo: `ls harness/storage/migrations/` en `develop` y en los árboles de trabajo de las ramas abiertas.
  - Recibo (2026-11-29): `develop` acaba en `016_workspace_search_codes.sql`; los árboles de `feature/agent-by-default` y `feature/loop-prompt-economy` acaban en 015/016, el de `feature/code-run` en 007; ninguna de las tres está en el remoto. **Riesgo de carrera:** si otra rama añade una 017 antes del merge, la segunda en mergear renumera (el test de números duplicados de `migrate` lo detecta).

## 2. El escritor y el render

- [x] 2.1 Generalizar el escritor a `write_note` con `NOTE_FOLDERS` cerrada y mover el slug y el inertizado a `note_text.py` sin cambiarlos. Oráculo: los tests de decisiones y de la lista blanca sin tocar ninguno salvo el nombre de la función en las tablas de colocación.
  - Recibo: `tests/security/test_memory_no_writes.py`, `tests/unit/test_decision_writer.py`, `tests/unit/test_decisions.py`, `tests/integration/test_architecture_memory.py` → `208 passed`; el único cambio de esos tests es `write_decision` → `write_note` en `WRITER_PLACEMENT` y `WRITER_CALLS`, y el docstring.
- [x] 2.2 `harness/memory/remember.py`, puro: tipos, máquina, normalización, `memory_id`, nombre y `render_note`. Oráculo: `tests/unit/test_memory_remember.py` y la nota de referencia `tests/fixtures/memory-remember/referencia.md` byte a byte.
  - Recibo: `test_memory_remember.py` en verde (dentro de los `110 passed` de 3.1). Los tests se escribieron junto a cada función; la primera ejecución en rojo no se guardó.

## 3. El flujo, la caja y la conversación

- [x] 3.1 `harness/remember_flow.py` y `/remember` en la conversación (plano y pantalla completa) y `memory remember` en la CLI. Oráculo: `tests/unit/test_memory_remember_flow.py` y `test_memory_remember_shell.py`.
  - Recibo: los tres ficheros nuevos → `110 passed`. Cubren: la caja (aprobar, rechazar, sin contestar, sin terminal, caducada, Ctrl+C), la carpeta creada solo tras aprobar, credenciales de cada tipo de `SECRET_SAMPLES` y partidas por un invisible, los rechazos de texto, máquina, vault y argumentos, duplicado y choque de nombre (antes y durante la caja), carpeta enlazada o cambiada con la caja abierta, el escritor fuera de su lista, textos hostiles, la auditoría sin texto, la recuperación a `uncertain`, una respuesta, un plan o un fichero que dicen `/remember`, ayuda y completado, botones, y la CLI en un subproceso.
- [x] 3.2 Los comandos de memoria de lectura siguen sin cargar el escritor. Oráculo: `test_memory_commands_never_load_the_writer`.
  - Recibo: en verde dentro de 2.1; `remember_flow` se importa dentro de `_cmd_remember` y de `cli._remember`.

## 4. Auditoría

- [x] 4.1 Migración `memory_notes` (017 al principio, 019 desde 7.1), con la lista de códigos igual a `remember_flow.CODES`. Oráculo: `test_the_database_lists_exactly_the_codes_of_the_flow` y los tests de migraciones.
  - Recibo: verde; los tests de recuento de migraciones, tablas y comandos (`test_storage.py`, `test_sql_values.py`, `test_response_mode.py`, `test_shell_agent.py`, `test_workspace_audit.py`, `test_workspace_write_audit.py`, `test_shell_parser.py`, `test_shell_input.py`, `test_shell_tui_completion.py`) suman 017, `memory_notes` y `/remember` → `248 passed`.

## 5. Control negativo

- [x] 5.1 Mutaciones en una copia del árbol fuera del repositorio (un script de la sesión, no versionado), con `tests/unit/test_memory_remember*.py` y `tests/security/test_memory_no_writes.py`. Oráculo: cada mutante hace fallar al menos un test.
  - Recibo (2026-11-29, macOS; base `166 passed`):

    | Mutante | Qué cambia | Resultado | Lo mata |
    |---|---|---|---|
    | M1 caja obligatoria | `if state != "granted":` → `if False:` | muerto (11) | `test_a_box_not_granted_writes_nothing[*]`, `test_without_an_interactive_terminal_nothing_is_written`, `test_a_box_answered_after_it_expired_writes_nothing`, `test_ctrl_c_while_the_box_was_open_writes_nothing` |
    | M2 nunca sustituye | `os.link(temp, target)` → `os.replace(temp, target)` en `_publish` | muerto (8) | `test_each_write_primitive_is_where_it_belongs_and_no_more` y el resto de la lista blanca (estructural; el escritor ya rechaza el nombre ocupado antes de publicar, así que ningún test de conducta llega a `_publish` con el nombre tomado) |
    | M3 nunca sustituye | sin la comprobación del nombre antes de la caja | muerto (1) | `test_a_name_that_exists_is_never_replaced` (la caja no se abre). Sobrevivía en la primera pasada; el test ahora afirma que no se mostró nada |
    | M4 credencial rechazada | sin `secret_kinds` | muerto (14) | `test_a_note_with_a_credential_is_refused_before_any_box[*]`, `test_a_credential_is_refused_with_no_box` |
    | M5 credencial rechazada | sin la segunda pasada sin invisibles | muerto (1) | `test_a_credential_split_by_an_invisible_character_is_still_refused` |
    | M6 confinamiento | sin `_check_real_dir` en `inspect_note_dir` | muerto (1) | `test_a_linked_notes_folder_is_refused_and_nothing_is_written_through_it` |
    | M7 confinamiento | sin la lista cerrada `NOTE_FOLDERS` en `write_note` | muerto (7) | `test_the_writer_writes_only_in_its_closed_list_of_folders[*]` |
    | M8 tope del recuerdo (7.2) | sin `fits_recall` | muerto (2) | `test_a_note_that_recall_would_cut_is_refused_before_the_box`, `test_the_largest_note_allowed_is_recalled_whole` |
    | M9 etiquetas (7.4) | sin `#` → `&#35;` | muerto (10) | `test_an_inline_tag_cannot_file_the_note_elsewhere[*]`, la nota de referencia |
    | M10 enlaces (7.4) | sin los pasos de `](` y del esquema | muerto (14) | `test_a_link_with_another_scheme_or_a_vault_path_is_inert[*]` |
    | M11 `&` no va primero (7.4) | `#` antes que `&` | muerto (3) | la nota de referencia, `test_the_box_shows_the_inert_text_exactly_as_written` |
    | M12 la línea se parte en palabras (7.3) | sin `_raw_command` en el parser | muerto (12) | `test_what_the_owner_typed_is_what_the_box_shows_and_the_note_keeps` y los demás de la conversación |

    M8–M12 se añadieron en 7.6, con la base en `269 passed` (los mismos ficheros más `tests/unit/test_shell_parser.py`); M1–M7 siguen muertos en esa pasada.

## 6. Portabilidad, documentación y cierre

- [x] 6.1 Sin ramas por plataforma en el código nuevo. Oráculo: `grep -n "sys.platform\|platform\.\|os.name"` en `note_text.py`, `remember.py`, `remember_flow.py` y la demo.
  - Recibo: ninguna aparición en el código (solo la frase «Same code on every platform» del docstring de la demo). Windows: NOT RUN, no es puerta.
- [x] 6.2 README (sección «Recordar una nota» y `HARNESS_MEMORY_MACHINE`), `SECURITY.md`, runbook (`harness-funcional.md`, Nivel 2) y matriz SEC (SEC-01, 04, 07, 12 sin cambiar estados). Oráculo: `scripts/check_sec_matrix.py`, `scripts/check_public_safety.py` y `openspec validate --all --strict`.
  - Recibo: `sec-matrix: PASS (16 rows, 381 tests)`; `public-safety: PASS`; `openspec validate` en verde (con el aviso del orden de archivo de `decision-notes`, design «Migration Plan»).
- [x] 6.3 Demo `scripts/demo_memory_remember.py` con el Mock y un vault sintético en una carpeta temporal. Oráculo: la última línea.
  - Recibo: aprueba y escribe; el frontmatter tiene los campos; la pregunta siguiente del proyecto cuenta 8 notas en vez de 7; rechazar no escribe; la credencial se rechaza; `memory_notes` → `applied/ok/granted`, `not_approved/ok/rejected`, `refused/credential_in_note`, `refused/machine_not_set`, `refused/duplicate_memory`; última línea `demo: PASS`.

## 7. Revisión independiente de `fdca5f3` (2026-11-29: merge sí, con el número de migración arreglado)

- [x] 7.1 MEDIA, número de migración. El orden de merge es #62 (`017_output_style.sql`), #60, #63 (`018_workspace_runs.sql`) y #61 el último: `019_memory_notes.sql`, con su comentario corregido, y las listas de migraciones de los tests terminan en 19. `git merge origin/develop` (`6d6501e`). Oráculo: los tests de migraciones.
  - Recibo: `test_storage.py`, `test_sql_values.py`, `test_response_mode.py`, `test_shell_agent.py`, `test_workspace_audit.py`, `test_workspace_write_audit.py` y los de `/remember` → `204 passed`. Queda pendiente otro merge de `develop` cuando lleguen #62, #60 y #63.
- [x] 7.2 BAJA-1, tope en bytes. El cuerpo, tal como lo verá el recuerdo, no puede pasar de `context.NOTE_MAX_BYTES` (`too_large_for_recall`, en `CODES` y en el `CHECK` de la 019), y la caja dice `enters the context of <proyecto> (N of <tope> bytes)`. El recuerdo no cambia. Oráculo: tests que fallan primero.
  - Recibo: rojo primero (`4 failed, 60 passed`: el rechazo, la nota más grande, la línea de la caja y el tope configurado); verde después. N se compara con lo que da `context._render` sobre el fichero escrito.
- [x] 7.3 BAJA-2, texto tal cual. `/remember` es `raw_rest`: el parser le pasa el resto de la línea entero; opciones solo al principio, `--` las termina. Oráculo: tests que fallan primero.
  - Recibo: rojo primero (los 11 casos de `test_the_options_come_first_then_the_text_as_typed` y la conversación con `di "hola   mundo"  y ya`); verde después; un tabulador sigue siendo `invisible_in_note`.
- [x] 7.4 BAJA-3, etiquetas y enlaces. `note_text.make_note_inert`, solo para las notas de `/remember` (las de decisión no cambian). Oráculo: tests que fallan primero, también con textos preparados, y la caja igual al fichero línea a línea.
  - Recibo: rojo primero (`20 failed, 37 passed` en `test_memory_remember.py`); verde después; la nota de referencia cambia en una línea (`\# no es un título` → `&#35; no es un título`); los tests de notas de decisión siguen en verde (`221 passed` con los de `/remember`).
- [x] 7.5 Tests baratos que faltaban: lo que lee y contesta `/agent` con `/remember …` no escribe nada; unas líneas pegadas en el modo plano, la segunda `/remember …`, no aprueban la caja. Oráculo: los dos tests.
  - Recibo: `test_agent_reading_a_file_that_says_remember_writes_nothing` y `test_a_pasted_block_whose_second_line_is_remember_still_needs_the_code` en verde; pasaban ya con el código de antes (afirman un NO que el diseño ya daba).
- [x] 7.6 Mutaciones M8–M12 (tabla de 5.1). Oráculo: todas muertas.
  - Recibo: arriba.
- [x] 7.7 `design.md`, «Para T2 y T4»: `origin`/`source` no verificables (antes de T4, una comprobación de procedencia con HMAC), el aviso del recuerdo frente a las notas de preferencia (T2 decide cómo se presentan) y el rechazo de credenciales que solo conoce formatos conocidos.
  - Recibo: sección escrita; spec, README, `SECURITY.md`, runbook y matriz SEC (SEC-12 y SEC-15) al día; `openspec validate --strict` en verde.

## 8. Merge de `develop` con #60 (`agent-by-default`) y #62 (`loop-prompt-economy`), `33cb882`

- [x] 8.1 Conflictos y su resolución. Oráculo: los tests de migraciones, comandos y completado.
  - Recibo: `commands.py` y `completion.py` (constantes `OUTPUT`/`OUTPUT_STYLES` y `NOTE_TYPE`/`NOTE_TYPES`: las dos); listas de migraciones (`test_storage.py`, `test_response_mode.py`, `test_shell_agent.py`, `test_workspace_audit.py`, `test_workspace_write_audit.py`: `…, 16, 17, 19`, con el hueco de la 018 hasta #63); comandos (`test_shell_parser.py`, `test_shell_input.py`: `detail`, `output` y `remember`; `test_shell_tui_completion.py`: 19 entradas).
- [x] 8.2 La caja nueva (`write_flow.Notice`, D5 de #62): `remember_flow.header_lines` devuelve un `Notice` con el fichero, la nota, la línea del recuerdo y los bytes arriba, y los campos técnicos debajo con `details_lines`; `/remember` pasa `explain` según `/output`. Se llama a `write_flow.ask` sin copiarla. Oráculo: los tests de `/remember`.
  - Recibo: antes del arreglo, `AttributeError: 'list' object has no attribute 'head'` (el intento era `write_failed`, sin escribir nada); después, en verde.
- [x] 8.3 Tests de la combinación: la caja en cada estilo (`test_in_every_output_style_the_box_shows_the_whole_note_and_its_context_line`), los rechazos en cada estilo (`test_in_every_output_style_a_refusal_is_one_whole_line`), un mensaje «remember that …» va al agente y no escribe nada (`test_a_plain_message_that_says_remember_goes_to_the_agent_and_writes_nothing`, y la ayuda lo dice), y 80×24 con una nota de unos 3000 bytes (`test_at_80_by_24_a_3000_byte_note_is_approved_only_after_its_end_was_shown`).
  - Recibo: `tests/unit/test_memory_remember_shell.py` → `44 passed`.

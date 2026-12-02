# Tasks

Cada `[x]` lleva su recibo debajo, con fecha y plataforma. Los oráculos se nombran en cada tarea. Todo se ejecutó en macOS arm64 con Python 3.14.8; Windows no se ha ejecutado (ver «Supuestos de Windows» en `design.md`).

## 1. Rama, dependencia y premisas

- [x] 1.1 Rama `feature/shell-tui` desde `feature/shell-appearance` (`f8aa64a`, PR #25, que no se toca); `textual==8.2.8` fijada exacta y `prompt_toolkit` quitada. Hecho: `uv lock --check` pasa y `import textual` funciona en Python 3.14.
  - Recibo (2026-11-26, macOS arm64): `uv remove prompt_toolkit` → quita `prompt-toolkit==3.0.53` y `wcwidth==0.9.5`; `uv add "textual==8.2.8"` → instala `textual 8.2.8`, `rich 15.0.0`, `markdown-it-py 4.3.0`, `mdit-py-plugins 0.7.0`, `linkify-it-py 2.2.0`, `mdurl 0.1.2`, `platformdirs 4.14.8` (`pygments`, `typing-extensions` y `uc-micro-py` ya estaban o llegan con ellos). Versiones, licencias y fechas leídas de la API JSON de PyPI el mismo día.
- [x] 1.2 Leer en el código instalado de Textual lo que fija el diseño: atajos por defecto, modo crudo y Ctrl+C (POSIX y Windows), *markup* en `str`/`Content`/`border_title`, el widget `Markdown` y `open_url`, el pegado de `Input`, las variables de depuración, las órdenes de sistema de la paleta, `run_test`/`Pilot`. Oráculo: las citas de fichero y línea en `design.md` («Premisas leídas»).
  - Recibo (2026-11-26, macOS arm64): context7 no estaba disponible; leído en `.venv/lib/python3.14/site-packages/textual/` (`app.py`, `visual.py`, `content.py`, `widget.py`, `widgets/_markdown.py`, `widgets/_input.py`, `constants.py`, `drivers/linux_driver.py`, `drivers/win32.py`, `command.py`, `_compositor.py`).

## 2. Núcleo y corte vertical

- [x] 2.1 Costura del núcleo sin bifurcarlo (D2, D4, D6): `ShellState.panel` y `sessions`, `PanelState`, `ApprovalTerminal`, notas de la última pregunta; `converse` común a los dos modos en `app.py`. Oráculo: la batería existente de la conversación pasa sin tocar ninguna aserción.
  - Recibo (2026-11-26, macOS arm64): `uv run pytest -q tests/unit/test_shell_*.py tests/security/test_shell_output.py tests/integration/test_chat_*.py tests/unit/test_portability.py` → 316 passed tras los arreglos de 2.2 (ninguna aserción de las pruebas del núcleo cambió; las de `prompt_toolkit` se borraron con su módulo).
- [x] 2.2 Pantalla completa con el Mock: disposición, pregunta, bloque de respuesta, panel (D1-D3). Oráculo: `tests/unit/test_shell_tui.py` (pregunta → bloque «you», bloque ajeno titulado `mock`, panel con la sesión tomada; captura de texto de 100 × 24). Control negativo: el bloque ajeno con *markup* activado.
  - Recibo (2026-11-26, macOS arm64): pasa. Dos fallos reales encontrados al probar: `App._closing` es un atributo privado de Textual y el nuestro con ese nombre impedía salir (renombrado `_leaving`); y las llamadas del núcleo por `call_soon_threadsafe` se ejecutaban fuera del contexto de la aplicación (`NoActiveAppError` al abrir la caja); ahora cruzan como mensaje (`CoreCall`), que Textual admite desde cualquier hilo.

## 3. Paleta, selectores y aprobación

- [x] 3.1 Paleta con solo órdenes del harness y selectores de sesión, Skill y fichero (D5). Oráculo: `test_the_palette_runs_a_harness_command`, `test_the_palette_offers_only_the_harness_commands`, `test_the_session_picker_switches_session`, `test_the_skill_picker_fills_the_input`, `test_the_file_picker_attaches_a_file`. Control negativo: devolver las órdenes de sistema de Textual.
  - Recibo (2026-11-26, macOS arm64): pasan; control negativo → `1 failed`.
- [x] 3.2 Caja de aprobación (D6): concedida con el código, las tres variantes del rechazo, Ctrl+C, respuesta adelantada, pegado, paleta encima. Oráculo: las pruebas `test_an_approval_…`, `test_the_rejection_…`, `test_ctrl_c_in_the_approval_box_…`, `test_an_answer_typed_ahead_…`, `test_a_paste_…`, `test_the_palette_never_opens_…`. Controles negativos: sin `ARM_S`, pegado aceptado, respuesta en el historial, paleta sobre la caja.
  - Recibo (2026-11-26, macOS arm64): pasan; cada control negativo → `1 failed`. Un fallo real del aspecto encontrado al probar: el hash salía partido en dos filas `|+` dentro de la caja; ahora la caja recibe las líneas de la cabecera sin cortar.

## 4. Garantías, terminal real y pulido

- [x] 4.1 Garantías con su control negativo (D3, D7, D8): respuesta hostil (`[@click=…]`, `[link=…]`, OSC 8, ESC, caja y panel falsos, clic), 1 MiB, cambio de tamaño, Ctrl+C en pregunta / sin nada / al abrir (130), salir durante una pregunta, línea con el núcleo ocupado, historial en memoria, elección de terminal y variables de Textual. Oráculo: `tests/unit/test_shell_tui.py`. Controles negativos aplicados con un guion fuera del repositorio (mutación, prueba, restauración): *markup* activado, pegado aceptado, sin `ARM_S`, `ctrl+c` de Textual, panel sin refrescar, órdenes de sistema, líneas aceptadas con el núcleo ocupado, `TEXTUAL_LOG` ignorada en `textual_is_quiet` y en `plain_reason`, respuesta en el historial, paleta sobre la caja, Ctrl+C sin nada que sale.
  - Recibo (2026-11-26, macOS arm64): 12 de 12 controles → `1 failed` (ninguno sobrevive). El de `plain_reason` sobrevive a la prueba de pseudoterminal porque la segunda defensa (`textual_is_quiet`) también deja la conversación en texto plano; lo detecta la tabla unitaria.
- [x] 4.2 `main.py chat` real en pseudoterminal (`tests/integration/test_chat_tui_terminal.py`, omitido con motivo donde no hay `pty`): pregunta y `ctrl+q`, Ctrl+C sin nada y durante la pregunta (`uncertain`, una sola petición), SIGTERM, texto plano con `--plain`, `NO_COLOR`, `TERM=dumb`, `HARNESS_PLAIN` y `TEXTUAL_LOG` (sin crear el fichero). En todas las salidas: se deja la pantalla alternativa y se muestra el cursor.
  - Recibo (2026-11-26, macOS arm64): 8 passed.
- [x] 4.3 El núcleo no corta filas en la pantalla completa; el panel pone envíos y estado antes de la lista de notas. Oráculo: la prueba del cambio de tamaño (el bloque se estrecha y crece en alto, sin filas `|+`) y la captura del README.
  - Recibo (2026-11-26, macOS arm64): pasa.
- [x] 4.4 README, «Conversación › Aspecto»: captura de texto (Pilot, contenido sintético), bloques, panel, teclas, aprobación y cómo quitarlo.
  - Recibo (2026-11-26, macOS arm64): hecho con `capture_tui.py` (fuera del repositorio) sobre una copia de `tests/fixtures/vault-synthetic`.
- [x] 4.5 `scripts/verify.sh` sobre el árbol limpio. Oráculo: código 0 y la línea `verify: PASS on <sha>`.
  - Recibo (2026-11-26, macOS arm64): `bash scripts/verify.sh` → código 0, `verify: PASS on 656a51cdb98e95a93ce1072a85a108bdf2d06384` (1478 passed en 244,95 s; public-safety PASS; OpenSpec 18 passed). El SHA es el del commit anterior al que añade este recibo (solo cambia `tasks.md`).
- [x] 4.7 Revisión independiente (2026-11-26), hallazgos 1 a 9 y mutantes M6 y M9 (`design.md` D6, D7, D8, riesgos). Oráculo: `tests/unit/test_shell_tui_review.py`, más dos pruebas nuevas en `tests/integration/test_chat_tui_terminal.py`: una sola escritura con dos líneas da una sola petición, y SIGHUP durante una pregunta sale con 0. Controles negativos aplicados con un guion fuera del repositorio (mutación, prueba, restauración, con caché de *bytecode* propia por mutante):
  - (1) tomar la línea sin cerrar la espera;
  - (5) conservar respuestas viejas;
  - (2) tomar el código sin haber visto el final, quitar `pagedown` de la caja, quitar el «N more line(s) below»;
  - (3) `ctrl+v` y `ctrl+x` sin anular;
  - (4) `action_screenshot`, `deliver_text`, `deliver_binary`, `open_url` y `copy_to_clipboard` sin anular;
  - (6) la traza de Textual;
  - (7) los descriptores sin redirigir tras SIGHUP;
  - (9) el fallo del *driver* sin capturar;
  - M6: sin `self._notes = ()` al cambiar de sesión;
  - M9: `ctrl+q` sin interrumpir la pregunta en curso, con un tiempo límite de 120 s para que no lo tape.
  - Recibo (2026-11-26, macOS arm64): 17 de 17 controles → `failed` (ninguno sobrevive). Los 12 controles de 4.1 se repitieron sobre el código nuevo: 12 de 12. En la primera pasada sobrevivieron dos mutantes, `action_screenshot` y la traza. La traza era un artefacto del guion: dos mutantes del mismo tamaño escritos en el mismo segundo reutilizaban el `.pyc`; ahora cada mutante usa una caché propia. `action_screenshot` sobrevivía porque la segunda defensa, `deliver_screenshot`, también lo paraba; la prueba ahora comprueba que la acción no llega a entregar nada.
- [x] 4.8 Receta de PowerShell del README («Paso a paso con el Mock») válida en Windows PowerShell 5.1 y en 7. En 5.1, `ConvertTo-Json` hace un objeto del texto de `Get-Content -Raw`; ahora se lee con `[IO.File]::ReadAllText` y se escribe UTF-8 sin BOM con `[IO.File]::WriteAllText`. Es la única receta de PowerShell que escribe un fichero, en el README y en `docs/runbook/`. El cargador del Mock ya acepta un BOM, como todo fichero UTF-8 que lee el harness (`strict_json.read_text_limited`), y no se cambia. Oráculo: `tests/unit/test_mock_script.py::test_a_responses_file_written_by_windows_powershell_loads`. Control negativo: quitar el `removeprefix("\ufeff")` de `decode_text_limited`.
  - Recibo (2026-11-26, macOS arm64): pasa; control negativo → `1 failed`. La receta en sí no se ha ejecutado: no hay PowerShell en esta máquina (va en 4.6).
- [x] 4.9 `scripts/verify.sh` tras la ronda de revisión, sobre el árbol limpio y con `origin/develop` (`7188870`) ya unido. Oráculo: código 0 y la línea `verify: PASS on <sha>`.
  - Recibo (2026-11-26, macOS arm64): `caffeinate -i bash scripts/verify.sh` → código 0, `verify: PASS on c2a66a28b725e7c627729b90e3bd48100455c5c3` (1502 passed en 261,15 s; public-safety PASS en 330 ficheros; OpenSpec 18 passed). El SHA es el del commit anterior al que añade este recibo (solo cambia `tasks.md`).
- [x] 4.10 Ejecución en Windows 11 de `de089d1`: la prueba `test_no_app_action_writes_opens_or_copies_out` fallaba. La ruta de `tmp_path` iba entre comillas simples dentro de la acción `screenshot(...)`, y Textual lee los argumentos con `ast.literal_eval`: una ruta de perfil de Windows (la unidad y luego la carpeta Users) es un escape `\U` truncado (`ActionError`), así que la prueba no llegaba a su comprobación. Ahora la ruta entra con `repr`. La prueba se repite con una carpeta `sub\Users\probe` (en POSIX, un solo nombre con barras invertidas; en Windows, carpetas). Además comprueba que la acción llega a ejecutarse y se rechaza (`_refused("screenshots")`) sin entregar nada. Revisadas las demás pruebas de la rama (`test_shell_tui*.py`, `test_chat_tui_terminal.py`, `tui_support.py`, `test_shell_completion.py`, `test_mock_script.py`): ninguna otra mete una ruta en una acción, expresión regular, JSON o cadena de shell.
  - Recibo (2026-11-26, macOS arm64): con la cita antigua y la carpeta `sub\Users\probe`, el mismo error que en Windows (`unicodeescape … truncated \UXXXXXXXX escape`, `ActionError`); con `repr`, 2 passed. Los cinco controles negativos del grupo 4 siguen fallando como deben (`2 failed` cada uno).
- [x] 4.11 Las dos pruebas `test_ctrl_c_interrupts_the_question_not_the_screen` (la unitaria y la de pseudoterminal) fallaban con la máquina cargada (una vez en una verificación completa, 2026-11-28). Rama `bugfix/tui-tests-under-load`.
  - Causa en la unitaria (en el test): esperaba a «thinking». La pantalla lo muestra antes de que la petición se registre y se envíe, y un Ctrl+C en ese momento se cuenta, con razón, como «failed before the prompt was sent» (reproducido retrasando 1 s el envío). Ahora espera a la petición en `running` (`on_sent`), que es el estado tras el cual queda `uncertain`.
  - Causa en la de pseudoterminal (en el test): escribía `/exit` en cuanto salía «uncertain:». El aviso llega antes de que el núcleo vuelva a esperar una línea, y un Enter anterior se rechaza: no se escribe por adelantado (D6, `test_a_line_typed_while_busy_is_kept_not_sent`). En la salida capturada, `/exit` se quedaba en la entrada. Ahora espera la pista de listo (`READY`), que solo se dibuja cuando el núcleo espera.
  - Mismo patrón en el ayudante (`tests/tui_support.py::Tui.ready`): miraba solo la marca del núcleo. El núcleo publica el panel lateral, se pone a esperar y luego publica `set_ready`, así que la marca puede estar arriba con el panel aún en cola. Ahora espera también el `ready` de la pantalla. No se ha reproducido: `pilot.pause` vacía las colas de la pantalla y la ventana es solo la última vuelta de una pausa. Afecta a las lecturas de `side()` justo después de `ready()` (esta prueba y `test_a_hostile_reply_is_characters_inside_its_block`).
  - Revisadas las pruebas hermanas de `test_chat_tui_terminal.py`. `test_the_approval_buttons_at_a_real_terminal` sigue suponiendo «armed by now» tras `time.sleep(1.0)`, porque en el pseudoterminal ningún texto dice que la caja está armada: 0 de 20 fallos con la carga de CPU, y se deja anotado. Las demás escriben después de `READY` o de un texto que el núcleo dibuja ya esperando.
  - Recibo (2026-11-28, macOS arm64, Python 3.14.8):
    - antes, con carga de CPU real (8 procesos ocupados en 10 núcleos): la de pseudoterminal, 4 fallos de 57, todos «the conversation did not end» con `/exit` en la entrada. La unitaria, 0 de 10 con el bucle ralentizado y determinista con el envío retrasado;
    - después: 0 de 45 con la carga de CPU (las dos, junto con la del doble clic), 0 de 30 con el bucle ralentizado, y la unitaria pasa con el envío retrasado 1 s;
    - controles negativos (mutantes del producto): Ctrl+C cierra la pantalla → `1 failed` (en las dos); una petición enviada e interrumpida queda `failed`, no `uncertain` → `1 failed`;
    - sin carga: los 16 ficheros que usan `tui_support.py` y `test_chat_tui_terminal.py`, 410 passed; tanda `-m "not edge and not copilot"` con `caffeinate -i`: `3002 passed, 247 deselected in 455.36s`, código 0; `openspec validate --all --strict` → 31 passed; `public-safety: PASS`. Edge no se ejecutó: no toca el proveedor ni el navegador.
- [x] 4.12 Copiar texto de la conversación (fallo de uso, rama `bugfix/chat-copy-text`; `design.md` D7, «Revertido en parte el 2026-11-30»; spec «Copiar lo que se muestra»). Hecho cuando `/copy`, `/copy all`, `/copy file` y una selección con el ratón dejan el texto mostrado en el portapapeles, o en un fichero de `HARNESS_DATA_DIR/copies/<sesión>/` si no hay herramienta, y Ctrl+C sigue interrumpiendo. Oráculo: `tests/unit/test_shell_clipboard.py` y `tests/unit/test_shell_tui_copy.py` (herramientas falsas: ninguna prueba ejecuta `pbcopy`, `clip` ni `xclip`, y las de `clipboard.py` fallan si se llega a `subprocess.run`); `test_every_command_of_d10_and_nothing_else` cuenta `/copy`; `tests/unit/test_portability.py` (sin ramas por plataforma). Doc: README (tabla de comandos y formas cortas) y runbook («Copiar texto de la conversación»).
  - Recibo (2026-11-30, macOS arm64, Python 3.14.8): las pruebas nuevas fallaron antes del código (colección sin `harness.shell.clipboard`; `unknown command /copy`; `HarnessApp` sin `clipboard=`) y pasan después. Controles negativos, aplicados con un guion fuera del repositorio (mutación, prueba, restauración), 10 de 10 → `failed`:
    - el `| ` sin quitar y sin OSC 52 → `test_copy_takes_the_newest_block_as_shown_redacted`;
    - la línea `/copy` dentro de lo copiado → `test_copy_all_takes_the_session_before_the_line`;
    - el código de salida ignorado → `test_a_tool_that_fails_or_hangs_gives_way_to_the_next`;
    - sin `on_text_selected` → `test_a_mouse_selection_released_is_copied`;
    - fichero escrito aunque el portapapeles lo tomara, y sin fichero de respaldo → `test_deliver_says_in_one_line_what_happened`;
    - `clip` en UTF-8 → `test_clip_takes_utf16_with_its_mark`;
    - fichero 0644 → `test_the_copy_file_is_owner_only_under_the_given_folder`;
    - `/copy` en texto plano por la vía de la pantalla → `test_copy_in_plain_text_points_to_the_terminal`.
  - El control estructural `tests/security/test_workspace_run_structure.py` dijo NO en la primera pasada de la puerta: la conversación no tenía ningún proceso fuera de `/run`, y `clipboard.py` añade uno. No se esquiva moviendo el módulo. La excepción tiene nombre (`SHELL_ALLOWED`: solo `clipboard.py`, `import subprocess` y una `run`) y la fija `test_the_clipboard_runs_only_its_fixed_tools`: una sola `subprocess.run`, sin `shell`, el texto por `input` y como programas solo los de `TOOLS` con sus argumentos fijos. Controles negativos: `shell=True` en `run_tool` → `2 failed`; `import subprocess` en `tui.py` → `1 failed`.
  - Revisión independiente de #71 (`07b19b2`), corregida en la misma rama y con las pruebas primero (`design.md` D7, «Endurecida tras la revisión independiente de #71»; `SECURITY.md`, «Copiar lo que se muestra»). Oráculos:
    - **ALTA 1, programa de la carpeta:** `test_a_tool_in_the_current_folder_is_never_found`, `test_a_tool_inside_the_launch_or_work_folder_is_refused`, `test_a_batch_file_is_never_a_tool`, `test_pbcopy_and_clip_come_only_from_their_system_folder`, `test_the_search_is_frozen_at_start`.
    - **MEDIA 2, entorno:** `test_the_environment_passed_is_the_whitelist_frozen_at_start` y la ejecución real de `_run` (una variable de token sintética no llega).
    - **MEDIA 3, estructura:** `test_the_clipboard_names_subprocess_only_plainly`, `test_the_clipboard_runner_is_one_call_with_a_timeout_stdin_and_no_shell`, `test_only_the_clipboard_reaches_its_runner`, `test_the_clipboard_tools_are_the_table_with_its_fixed_words`, y `test_the_runner_starts_the_program_alone_with_the_text_on_stdin` / `test_the_runner_keeps_its_timeout` / `test_the_runner_takes_only_a_tool_of_the_table`, que ejecutan `_run` con el Python de la prueba leyendo un guion por la entrada estándar.
    - **BAJAS:** `test_copy_twice_copies_the_reply_both_times`, `test_an_unexpected_failure_still_ends_with_one_line`, `test_a_long_text_skips_osc52_and_says_so`, `test_the_copy_file_is_capped_and_says_so`, `test_copy_file_sends_nothing_to_the_terminal`, `test_a_linked_copies_folder_is_refused`, `test_the_tool_runs_off_the_screen_thread_in_a_worker_that_cannot_end_the_app`, `test_a_click_copies_nothing_and_says_nothing`.
    - **Ctrl+C durante una copia:** `test_ctrl_c_still_interrupts_while_a_copy_runs`.
  - Recibo (2026-11-30, macOS arm64): las pruebas nuevas fallaron antes del código, por la colección sin `search_at_start` y `locate`, y por 3 fallos de la pantalla (el segundo `/copy`, el fallo inesperado y OSC 52 sin tope); las de pantalla que ya pasaban quedan como fijación. Mutantes, 25 de 25 → `failed` (guion fuera del repositorio):
    - (R1) `conversation.py` importa `_run`;
    - (R2) argv tomado de una variable;
    - (R3) el texto en argv;
    - (R4) `import subprocess as sp`;
    - (R5) `getattr(subprocess, 'run')`;
    - (R6) `r = subprocess.run`;
    - (R7) entradas relativas del PATH;
    - (R8) sin `timeout`;
    - (R9) `shutil.which`;
    - (R10) todo el entorno;
    - (R11) entorno vacío;
    - (R12) sin DEVNULL;
    - (R13) sin rechazar la carpeta de trabajo;
    - (R15) `pbcopy` desde el PATH;
    - (R16) enlaces seguidos;
    - (R17) sin tope del fichero;
    - (R18) las vueltas de `/copy` cuentan;
    - (R19) sin captura general;
    - (R20) OSC 52 sin tope;
    - (R21) copia en el hilo de la pantalla;
    - (R22) `exit_on_error` por defecto;
    - (R23) un clic copia texto vacío;
    - (R24) sin `LC_CTYPE`;
    - (R25) OSC 52 con `/copy file`;
    - (R26) `_run` acepta cualquier herramienta.

    La puerta rápida sobre `5bdaa3c` dijo NO una vez: `test_the_cli_does_not_import_the_sdk_for_other_commands` vio que importar `find_on_path` de `workspace/run.py` cargaba el SDK de MCP en toda orden de la CLI. `find_on_path` pasa, sin cambios, a `harness/workspace/lookup.py`, y `run.py` lo importa de ahí (sigue siendo `run.find_on_path`).
    El rechazo de `.bat`/`.cmd` por sufijo es una segunda defensa equivalente: `find_on_path` con `PATHEXT` vacío nunca añade extensión, y `clip` es siempre `.exe`.
  - Re-revisión independiente de #71 (`768af4e`, «merge sí» con restos), tras fusionar `origin/develop` (`f8120df`, sin conflictos). Pruebas primero:
    - **MEDIA, `_run` comprueba la herramienta y no el programa:** ahora `_run(tool, data, search, refused)` busca el programa él mismo y `Clipboard` no tiene `find`. Oráculos: `test_the_runner_takes_no_program_and_only_a_tool_of_the_table` (la llamada del revisor da `TypeError`; un `sh` plantado en el PATH no corre con ningún nombre), `test_the_board_has_no_way_to_name_a_program`, `test_the_runner_never_starts_a_planted_tool_in_a_refused_folder`, la prueba de estructura del ejecutor (argumentos `tool, data, search, refused`; `program = locate(...)` como única ligadura) y `test_no_test_reaches_the_system_pbcopy` (guarda de la suite). Las ejecuciones reales usan un `xclip` de la prueba en un PATH congelado (solo POSIX: lo arranca su línea `#!`).
    - **BAJA, fijar la ruta real y la carpeta de trabajo:** `test_a_link_on_the_path_into_the_work_folder_is_refused` (también con la carpeta de trabajo nombrada por un enlace), `test_the_screen_tells_the_runner_to_refuse_the_work_folder` y `test_a_tool_planted_in_the_work_folder_on_the_path_is_never_started` (arrancado en otro sitio, `/workspace` a una carpeta con un `xclip` plantado que está en el PATH: no corre, la copia va al fichero; control: sin esa carpeta de trabajo, corre).
    - **BAJA, huecos del escáner:** 15 muestras nuevas en `test_the_oracle_flags_every_form`. Ningún código existente del harness las dispara.
    - Recibo (2026-11-30, macOS arm64): 17 pruebas en rojo antes del código. Mutantes, 13 de 13 → `failed` (guion fuera del repositorio): sin `refused` en `_run`; sin la ruta real; la carpeta de trabajo sin resolver; sin rechazar herramientas ajenas a la tabla; sin el `TypeError`; `usr_bin` fijo en `/usr/bin`; todo el entorno; `_copy_out` sin la carpeta de trabajo; y el escáner sin `fork`, sin `__import__`/`import_module`, sin `webbrowser`/`importlib`, sin `webbrowser.open*` y sin `spawn*e`. Dos sobrevivieron a la primera pasada (la carpeta de trabajo por enlace y `usr_bin` fijo) y las mataron dos aserciones nuevas.
    - Aviso: antes de la guarda de la suite, una pasada en rojo de la prueba del `xclip` plantado llegó al `/usr/bin/pbcopy` real de la máquina de desarrollo con el texto sintético del Mock. La guarda lo impide desde entonces.
  - Tres pruebas existentes cambian por el comando nuevo: la cuenta de comandos (`test_shell_parser.py`, `test_shell_input.py`, la lista de `/` en `test_shell_tui_completion.py`, de 21 a 22) y `/c`, que ya no es solo `/context`.
- [x] 4.13 `/copy` copia la última respuesta del modelo, no las líneas del harness (fallo de uso, rama `bugfix/copy-last-answer`; `design.md` D7, «Precisado el 2026-12-01»; spec «Qué copia `/copy`»). Hecho cuando, tras una respuesta que llegó por el bucle del agente (sin plan, con y sin vault; tras pasos de herramientas; con `/plan`), por chat puro, o seguida de `/status` o `/context`, `/copy` deja en el portapapeles exactamente el texto de la respuesta. Oráculo: `tests/unit/test_shell_tui_copy_answer.py` (Mock y portapapeles falso). Doc: README (tabla de comandos), runbook («Copiar texto de la conversación») y la ayuda de `/copy`.
  - Recibo (2026-12-01, macOS arm64): 7 de las 9 pruebas nuevas en rojo con el código de antes, con la causa a la vista (lo copiado eran las líneas `loop …: the reply holds no plan; it is the answer` y `loop …: completed (answer) …`, la nota de los resultados, o lo que imprimió `/status` o `/context`); las otras dos (chat puro, antes de cualquier respuesta) pasaban ya y quedan como fijación. `/history` se descartó como caso: imprime la propia respuesta, así que pasaba también con el fallo. Mutantes, 4 de 4 → `failed` (guion fuera del repositorio): sin elegir `REPLY`, que es el código de antes (7 en rojo); cualquier bloque ajeno en vez de `REPLY` (`/context`); sin volver al bloque más nuevo cuando no hay respuesta; buscar la respuesta solo en el turno más nuevo (`/status`, `/context`).
- [ ] 4.6 Windows (Wilson): lo que dice «Supuestos de Windows» en `design.md`. Además, en Windows PowerShell 5.1 (`powershell.exe`) y en 7 (`pwsh`), las líneas de `respuestas.json` del README: `Get-Content -Raw $w\respuestas.json` debe empezar por `{` y `(Get-Content -Raw $w\respuestas.json | ConvertFrom-Json).'tarea: architecture-memory/extract'.GetType().Name` debe dar `String`; y `/skill architecture-memory` debe llegar a la caja de aprobación. En Windows Terminal (4.12): una pregunta con el Mock cuya respuesta lleve acentos, `/copy` y pegar en el Bloc de notas debe dar el mismo texto (`clip` recibe UTF-16), y seleccionar con el ratón y soltar debe copiar igual. Resultado: PASS, FAIL o NOT RUN con lo que se vio.

## 5. Archivo

- [ ] 5.1 Antes de archivar: archivar `shell-appearance` y convertir en este delta sus cuatro requisitos de la terminal con estilo en MODIFIED/REMOVED (proposal, «Modified Capabilities»).

## 6. Demo

- [ ] 6.1 Demo (Wilson, macOS): `HARNESS_PROVIDER=mock HARNESS_MOCK_DELAY_MS=4000 uv run python main.py chat`; una pregunta (se ve `mock: thinking (N s)` y el bloque `mock`), `ctrl+c` durante otra, `ctrl+p` → «Switch session...», `ctrl+n`, `/skill` con aprobación en su caja, `ctrl+q`; después `--plain`. Evidencia: SHA de la rama y una captura. Estado: **NOT RUN** (pendiente de Wilson).

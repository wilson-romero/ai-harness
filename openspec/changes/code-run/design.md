# Design

## Context

`develop` ya tiene la carpeta de trabajo (`/workspace`, `workspace-tools`), las escrituras con caja (`workspace-write`), `/undo` (`workspace-undo`) y el bucle de lectura `/agent`. Falta correr una orden en esa carpeta. Este design **reemplaza** el de 2026-11-27 (bloques de código de la respuesta guardados en otra carpeta); las decisiones de entonces que siguen valiendo (sin shell, aprobación por ejecución, árbol terminado, salida no guardada, `uncertain` sin repetir) se conservan abajo.

Lo que se reutiliza sin cambiarlo:

- **Arranque y fin del árbol:** `mcp.client.stdio._create_platform_compatible_process` (POSIX: `start_new_session=True`; Windows: Job Object con `KILL_ON_JOB_CLOSE`) y `harness.mcp.client._end_tree` (SIGTERM al grupo, 2 s, SIGKILL, comprobación de grupo vivo; cierra el job en Windows).
- **Caja:** `write_flow.ask` y `Asker` (concedida solo en terminal interactivo, antes de caducar y sin Ctrl+C; código de 8 caracteres del hash en modo plano; botones en pantalla completa, que exigen el hash completo y el final del contenido en pantalla).
- **Ctrl+C:** `plan_flow.run_in_thread` (`StopSignal`; la cancelación se convierte en `stop.set`).
- **Confinamiento:** `workspace.paths` (`check_relative`, `locate`, identidad de la raíz) y `workspace.rules.name_refusal`.
- **Redacción y visibilidad:** `text.redaction.redact` y `workspace.render.shown_line`.
- **Auditoría:** `tool_calls` + una tabla propia, `call_lock` y la recuperación a `uncertain`.

Premisas medidas aquí (macOS arm64, 2026-11-29, `scratchpad/measure/m.py` fuera del repo, y los tests citados):

| Medida | Resultado | Test que lo fija |
|---|---|---|
| fin de un árbol que obedece SIGTERM tras el plazo | 0,03–0,05 s | `tests/unit/test_workspace_run.py::test_the_timeout_ends_the_command_and_its_children` |
| fin de un árbol que ignora SIGTERM | 2,03 s | (medida; la cota `TREE_END_BOUND_S` = 6 s la cubre) |
| `python -c pass` de la aprobación al código de salida | 0,02 s | — |
| demo, plazo de 2 s con un hijo que escribe cada 50 ms | la línea llega a los 2,0 s y el hijo para | `scripts/demo_code_run.py` paso 5 |

## Goals / Non-Goals

**Goals:** correr las pruebas tras una edición sin salir del harness; que nada corra sin que la persona apruebe las palabras exactas; decir sin rodeos que no hay sandbox; acotar tiempo, salida y número; no dejar procesos vivos del árbol; no guardar contenido; mismo código en macOS y Windows.

**Non-Goals:** encerrar el proceso; bloquear la red; limitar memoria o CPU; órdenes interactivas; «permitir siempre»; conectar el bucle en este corte.

## Modelo de amenazas

- **Atacante:** el texto del modelo (dirigible por inyección desde un fichero, una nota o una salida anterior) y el contenido de la carpeta de trabajo (un `conftest.py`, un `Makefile`, un `package.json` con scripts).
- **Lo que puede intentar:** que algo corra sin caja; que la caja muestre una cosa y corra otra (invisibles, bidi, un PATH relativo, un programa cambiado tras la caja); colar un shell; filtrar secretos por el entorno o la salida; que el texto de la salida se tome como orden o aprobación; dejar un proceso vivo; agotar el terminal con salida.
- **Lo que no se defiende:** el código que la persona aprueba. Aprobar `python -m pytest` aprueba ejecutar los `conftest.py` y los tests de la carpeta, que el modelo puede haber escrito en esta sesión. La caja lo dice; el harness no lo impide.

## Decisions

### D1 · Una lista de palabras, sin shell

- **Qué:** la orden es `argv`: la primera palabra es el programa, las demás llegan tal cual. Un `argv` vacío, de más de 64 palabras, con una palabra de más de 1024 caracteres o de más de 8 KiB en total, o con un carácter de control o NUL, se rechaza. Una palabra que es **entera** un operador de shell (`|`, `||`, `&`, `&&`, `;`, `>`, `>>`, `<`, `2>&1`, `` ` ``…) se rechaza con `shell_syntax`, salvo el `;` que cierra una acción `-exec`/`-execdir`/`-ok`/`-okdir` de `find` (un `;` por acción: es una palabra que lee `find`, no hay shell que la lea; revisión de #63, hallazgo 9). Dentro de una palabra (`a;b`, `$HOME`, `*.py`) es texto literal. Un espacio que no es U+0020 (categoría Zs, y el blanco braille U+2800) se rechaza: parecería separar dos palabras (hallazgo 7). El proceso se arranca en un único sitio, `run._execute`, con `command=<ruta absoluta>` y `args=list(argv[1:])`.
- **Por qué:** sin shell no hay expansión, tuberías ni encadenado: lo que la caja muestra es exactamente lo que recibe `execve`/`CreateProcess`. Rechazar el operador suelto evita que la persona crea que `| tee` hace algo.
- **Alternativas rechazadas:** `shell=True` o `sh -c "<texto>"` (la caja no puede mostrar lo que el shell hará: variables, globbing, alias); un parser de shell propio (otra superficie que auditar); aceptar el operador como palabra literal sin avisar (la persona cree que encadena).
- **Impacto:** spec «Una lista de palabras sin shell»; `tests/security/test_workspace_run_structure.py` fija el único sitio y la lista; mutante M2 y M3.

### D2 · El programa se busca en el PATH del arranque, solo en entradas absolutas

- **Qué (revisada tras la revisión de #63, hallazgos 2 y 5):** la conversación guarda su entorno al empezar. Un nombre sin separador se busca **a mano** (`run.find_on_path`) en las entradas absolutas de ese PATH, en orden, con las extensiones del `PATHEXT` de ese mismo entorno (separadas por `;`; sin `PATHEXT`, solo el nombre; un nombre que ya lleva una de ellas se busca tal cual). Un acierto es un fichero regular con permiso de ejecución cuya carpeta es una de esas entradas. Nunca la carpeta actual ni el entorno vivo. Antes se usaba `shutil.which`, que en Windows prueba primero la carpeta actual aunque se le pase `path=` (salvo `NoDefaultCurrentDirectoryInExePath`) y lee el `PATHEXT` vivo: un `python.exe` de un repo clonado habría ganado y la caja habría dicho «found on the PATH of the start». Una ruta (`./tool`, `bin/x`) se resuelve contra la carpeta de la orden. Las filas de la caja muestran la ruta absoluta encontrada (`found`) y el fichero real. La identidad del fichero (`dev`, `ino`, tamaño, `mtime_ns`, `ctime_ns`) entra en el hash y se comprueba otra vez justo antes de arrancar (`executable_changed`); en POSIX el `ctime` cambia con cualquier escritura o `utime`, así que reescribir el programa en el sitio con su tamaño y su `mtime` se ve. **En Windows** `st_ctime` es la hora de creación: esa reescritura solo se ve si cambia el tamaño (deuda 20). Se arranca la ruta `found`, no el nombre.
- **Por qué:** una entrada relativa o vacía del PATH (`.`) haría que un `python` de la carpeta, escrito por el modelo, ganase al del sistema. Fijar el PATH al arranque impide que algo cambie la búsqueda durante la sesión.
- **Alternativas rechazadas:** buscar en el PATH vivo (cambia entre la caja y el arranque); exigir siempre ruta absoluta (incómodo y no más seguro: la persona copiaría lo que viera); arrancar por nombre (el sistema volvería a buscar).
- **Impacto:** spec «El programa se resuelve en el PATH del arranque»; mutantes M8, M13, M17, M18 y M20. **Windows:** la búsqueda con `PATHEXT` está simulada en macOS (`tests/unit/test_workspace_run_review.py`), no ejecutada allí.

### D3 · Shells y elevación rechazados por nombre, como comodidad

- **Qué (revisada tras la revisión de #63, hallazgo 9):** se rechazan con `program_refused`, por el nombre encontrado y por el del fichero real, sin mayúsculas y sin `.exe`, solo los nombres con un motivo claro: los shells `sh bash zsh dash ksh fish csh tcsh cmd powershell pwsh` (su argumento vuelve a ser una cadena de shell, lo que D1 descarta), las elevaciones `sudo doas su runas` (piden contraseña con stdin cerrado o corren con otra cuenta), y cualquier `.bat`/`.cmd` (Windows los ejecuta con `cmd.exe`). La lista anterior (`env`, `setsid`, `nohup`, `busybox`, `wsl`, `osascript`…) se quitó: era incoherente (`nice`, `xargs`, `script`, `perl -e`, `cscript`, `mshta`, `forfiles` pasaban) y aparentaba un control. La caja dice «the refused names (shells, sudo) are a convenience, not a control».
- **Por qué:** un shell como programa reabre todo lo que D1 cierra (`bash -c "..."`); la elevación pediría contraseña con stdin cerrado o correría con otra cuenta. `env`, `setsid` o `nohup` no se rechazan: un programa cualquiera sale del grupo igual, y rechazarlos aparentaba un control.
- **Alternativas rechazadas:** lista de programas permitidos (no hay una que sirva a pytest, npm, make, cargo, go…); no rechazar nada (la caja sería la única barrera contra `bash -c`).
- **Impacto:** spec «Shells y elevación rechazados por nombre». Es una **comodidad**, no un control: `python -c "import os; os.system(...)"` o un script de la carpeta pueden lanzar un shell igualmente. La deuda 20 lo dice. Mutante M4.

### D4 · Un programa de la carpeta se permite, con una línea de aviso

- **Qué:** si el programa es un fichero dentro de la carpeta de trabajo, la caja añade `inside: the program is a file of this work folder (<ruta>)`; si además el harness lo escribió en esta sesión (fila aplicada de `workspace_writes` de un plan de la sesión), añade `the harness wrote it in this session (its own box showed it)`. Si una palabra nombra una ruta fuera de la carpeta (absoluta, de la carpeta personal o con `..`, también tras un `=` o un `@` inicial: `x=/etc`, `@/etc/passwd`), la caja añade `paths: words N, M name paths outside the work folder (best-effort)`: es un aviso aproximado (hallazgo 10). Si una palabra nombra un fichero existente de la carpeta (`t.py`), la caja añade `files: word N names a file of the folder, read when the command runs: its content is not part of this approval` (hallazgo 6): la aprobación liga el programa, no lo que lee.
- **Por qué:** rechazar `./run_tests.sh` no protege nada: `python run_tests.py` hace lo mismo con un programa del sistema. Lo honesto es decirlo en la caja.
- **Alternativas rechazadas:** rechazar los programas de la carpeta (falsa seguridad; rompe `./gradlew`, `node_modules/.bin/...`); no decir nada.
- **Impacto:** spec «Una caja por ejecución ligada a lo mostrado»; `written_here` en `workspace_runs`.

### D5 · Carpeta de la orden confinada

- **Qué:** `--cwd` es relativa a la raíz de `/workspace`, pasa por `check_relative` y `name_refusal` y se recorre componente a componente sin seguir enlaces (`locate_cwd`); se rechaza con `cwd_outside`, `cwd_invalid` o `cwd_not_found`. La identidad de la carpeta y de la raíz se comprueban otra vez antes de arrancar (`workspace_changed`).
- **Por qué:** mismas reglas que las lecturas y escrituras: un enlace dentro de la carpeta no puede llevar la orden a otro sitio.
- **Alternativas rechazadas:** cualquier carpeta (la caja mostraría una ruta y la persona no la miraría); solo la raíz (rompe monorepos con `--cwd packages/x`).
- **Impacto:** spec «Carpeta de la orden confinada»; mutante M10.

### D6 · Entorno por lista blanca

- **Qué:** se copian del entorno de arranque solo `BASE_ENV_NAMES` de la lista MCP (en macOS `HOME LOGNAME PATH SHELL USER TMPDIR`, en Windows sus equivalentes: `APPDATA`, `SYSTEMROOT`, `PATHEXT`…) más `LANG LC_ALL LC_CTYPE`. El harness fija `TERM=dumb`, `NO_COLOR=1`, `GIT_TERMINAL_PROMPT=0`, `PYTHONDONTWRITEBYTECODE=1` y `PYTHONIOENCODING=utf-8:backslashreplace`. La caja muestra los nombres, nunca los valores.
- **Por qué:** tokens (`GITHUB_TOKEN`, `AWS_*`), proxies con credenciales y `HARNESS_*` no deben llegar a código que el modelo pudo escribir. `PYTHONDONTWRITEBYTECODE=1` se añadió por la demo: la caché de bytecode de Python se indexa por el `mtime` en segundos y el tamaño del fuente, así que una edición del mismo tamaño en el mismo segundo que una ejecución (`a - b` → `a + b`) quedaba oculta por un `.pyc` viejo (`tests/unit/test_workspace_run.py::test_an_edit_of_the_same_size_in_the_same_second_is_seen_by_the_next_run`, visto fallar primero). `PYTHONIOENCODING=utf-8:backslashreplace` se añadió por Windows run 14: allí las tuberías de un hijo Python toman la página de códigos ANSI (cp1252) y un programa que imprime un carácter fuera de ella moría con `UnicodeEncodeError` bajo `/run` aunque en una consola funcionaba; el harness ya lee la salida como UTF-8. La variable fija en UTF-8 la codificación de `sys.stdin`, `sys.stdout` y `sys.stderr` de un programa Python, con el manejador de errores `backslashreplace`, y nada más: la codificación por defecto de sus ficheros (`open()` sin `encoding`) sigue siendo la del sistema. La heredan todos los Python que la orden arranque. A un programa que no es Python no le afecta. Se descartó `PYTHONUTF8=1` (decisión del dueño tras la revisión de #80): también cambia la codificación de los ficheros, y la revisión midió que un hijo que lee `caf\xe9` con `open().read()` pasaba de salir con 0 a `UnicodeDecodeError`. El manejador `backslashreplace` es otra decisión del dueño (segunda revisión de #80): con `utf-8` a secas el manejador pasa a `strict`, y en un locale C/POSIX (un arranque desde un IDE, cron o Docker), donde Python usa `surrogateescape` por su cuenta, un programa que imprime un nombre de fichero que no es UTF-8 pasaba de salir con 0 a `UnicodeEncodeError`; con él sale con 0 y el byte se ve como un escape `\udcff`, que la salida muestra y que pasa por la redacción de credenciales como cualquier otro texto. Tests: `tests/unit/test_workspace_run.py::test_a_python_child_writes_its_pipes_in_utf8_whatever_the_code_page` (locale ISO-8859-1 en macOS), `::test_the_harness_leaves_a_python_child_s_file_encoding_alone` y `::test_a_name_that_is_not_utf8_never_breaks_a_python_child_and_stays_visible` (locale C).
- **Lo que necesitan las herramientas habituales:** `uv` necesita `HOME` (caché en `~/.cache/uv`) y `PATH`; `pytest`, solo `PATH` y un `HOME` para su caché (`.pytest_cache` va en la carpeta); `npm` necesita `HOME` (`~/.npmrc`, caché) y `PATH`. Las tres corren sin red si las dependencias ya están instaladas. **Se rompe:** `uv sync`/`npm install` detrás de un proxy (se descartan `HTTP(S)_PROXY`), un registro privado con token en el entorno, y un `.venv` activado por `VIRTUAL_ENV` (usar `uv run pytest` o `.venv/bin/python -m pytest`).
- **Alternativas rechazadas:** copiar todo menos una lista negra (siempre falta un nombre); configurar la lista por la persona en este corte (otra superficie; queda para el siguiente).
- **Impacto:** spec «Entorno por lista blanca»; mutante M7.

### D7 · Plazo, fin del grupo de procesos, stdin cerrado, una a la vez

- **Qué:** plazo por defecto 120 s, máximo 600 s (`--timeout`), comprobado cada 20 ms junto con el código de salida y la señal de parada. Al vencer, con Ctrl+C y **también tras una salida limpia** se llama a `_end_tree` (en un `finally` protegido): lo que el programa dejó en su grupo se termina. Un programa que salió del grupo (`setsid`, una doble bifurcación, un demonio) no se sigue: la línea del resultado dice «its process group was ended; a program that left the group is not tracked» y la de límites de la caja lo mismo, en lugar de «its process tree was ended» (revisión de #63, hallazgo 4). stdin se cierra al arrancar. Tras la salida se espera como mucho 1 s a que se vacíen los flujos. Un cerrojo del módulo (`one_at_a_time`) deja una sola orden a la vez en el proceso: otra se rechaza con `workspace_busy`, igual que `/run` durante un plan.
- **Por qué:** un `pytest -n` o un servidor de prueba dejan hijos; sin terminar el grupo seguirían vivos. Una orden que lee stdin esperaría para siempre. Dos órdenes a la vez mezclarían la salida y las cajas.
- **Medido:** ver la tabla de Context. La cota de fin del árbol es `TREE_END_BOUND_S` = 6 s (los 4 s de `_end_tree` más el vaciado y holgura).
- **Alternativas rechazadas:** `process.kill()` solo del líder (deja los hijos: mutante M5 lo demuestra); un pty (complica Windows y abre la puerta a programas interactivos); varias a la vez (sin caso de uso en este corte).
- **Impacto:** spec «Plazo que termina el grupo de procesos»; mutantes M5, M6 y M12. **POSIX:** si el propio harness muere, nadie termina el grupo (deuda 20).

### D8 · Salida acotada como texto ajeno

- **Qué:** por flujo se guardan en memoria 2 KiB de cabeza y 6 KiB de cola, y se cuentan bytes y líneas. Al mostrar: se redactan la cabeza y la cola guardadas (una clave privada partida en líneas). La clave PEM es el único patrón de `redact` que cruza líneas, así que una clave cortada por el límite entre cabeza y cola se trata aparte (revisión de #63, hallazgo 3): una cola que tiene una línea END antes que ningún BEGIN se enmascara desde su principio hasta esa END, y si la cabeza deja una clave abierta, se enmascaran las líneas base64 con que empieza la cola. Antes, la cola mostraba en claro el cuerpo base64 y la línea END. Después se cortan las líneas parciales del borde, se muestran como mucho 120 líneas (30 de cabeza) de 400 caracteres con los invisibles como `<U+XXXX>`, y una marca `[... N bytes and M lines not shown; the first and the last lines are kept ...]`. Cabecera por flujo `stdout: N bytes, L lines` o `stdout: empty`; prefijo `| `. Con `/run` la salida se muestra en un bloque ajeno y **no se envía**; nunca se interpreta ni se guarda.
- **Por qué:** el fallo de pytest suele estar al final y el comando al principio; un terminal o un proveedor con 50 MB de salida no sirven. Redactar antes de cortar evita que una clave partida pase entera.
- **Alternativas rechazadas:** fichero temporal para stderr (otra cosa que borrar y que puede quedar con secretos); guardar la salida en SQLite (la base crecería con contenido ajeno).
- **Impacto:** spec «Salida acotada como texto ajeno»; mutantes M14 y M19.

### D9 · La caja de una ejecución

- **Qué (revisada tras la revisión de #63, hallazgos 8, 11 y 12):** una cabecera **sin rutas ni palabras de la orden**, para que su altura no crezca con ellas, y filas de contenido, que se desplazan: la orden, el programa y la carpeta enteros, y una fila por palabra. Con una ruta larga (un `.venv` en un worktree) la cabecera de antes se partía en tantas filas que la orden se quedaba sin sitio y «Approve» no se armaba nunca. Además, en la pantalla completa la cabecera de **cualquier** caja ocupa como mucho media caja y se desplaza (`#approval-header`, `max-height: 50%`), así que una ventana estrecha tampoco deja la propuesta sin filas. Tal como se ve en la demo:

  ```
  Run approval requested
    program:  python3.14, found on the PATH of the start; its full path and the folder's are the first rows below (work folder keyed hash 662e0fb811a10ded)
    env:      HOME LOGNAME PATH SHELL USER TMPDIR LANG LC_CTYPE, and TERM=dumb NO_COLOR=1 GIT_TERMINAL_PROMPT=0 PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8:backslashreplace; nothing else
    limits:   timeout 120 s, then its process group is ended (a program that leaves the group is not tracked); stdin closed; output kept to 120 lines a stream
    source:   /run, typed by you; output shown here only, sent nowhere
    warning:  your account, NO sandbox: it can read, change and delete your files, read your credential files under HOME (~/.ssh, ~/.aws, ~/.npmrc, ~/.netrc) and use the network; pytest, npm test or make run this folder's code, which the model may have written: approving the command approves that code too; the refused names (shells, sudo) are a convenience, not a control
    files:    word 1 names a file of the folder, read when the command runs: its content is not part of this approval
    hash:     <64 hex>
    expires:  <ISO> (UTC)
  ------------------------------------------------------------------------
  | command: python check.py
  | program: <ruta absoluta> -> <fichero real> (found on the PATH of the start)
  | cwd:     . in <carpeta>
  | argv[0]  python
  | argv[1]  check.py
  ------------------------------------------------------------------------
  ```

  El hash (`ai-harness/workspace-run/v1`) cubre argv, programa encontrado y real, su identidad, la carpeta relativa, el entorno exacto (nombres y SHA-256 de cada valor), el plazo, los topes de salida, la sesión, el origen, el HMAC de la carpeta de trabajo y **un valor aleatorio de esa caja** (`run.box_nonce`, 128 bits): antes el hash era el mismo para la misma orden en la misma sesión, y un código tecleado para una caja valía para otra igual posterior (hallazgo 8). La identidad de la carpeta se comprueba otra vez antes de arrancar (D5). Pregunta de los botones: «Approve runs this one command now, exactly as shown; Reject runs nothing.» Un rechazo pide confirmación (`confirm_rejection`).
- **Por qué:** la persona aprueba lo que va a pasar, no una descripción. Una fila por palabra hace visible un espacio o un invisible dentro de una palabra.
- **Alternativas rechazadas:** mostrar solo la línea (`a b` y `"a b"` se verían igual); los valores del entorno (filtraría secretos en pantalla).
- **Impacto:** spec «Una caja por ejecución ligada a lo mostrado» y «La caja dice lo que la orden puede hacer»; mutantes M1 y M21; el cambio de `#approval-header` afecta a todas las cajas (`tests/unit/test_shell_tui_buttons.py::test_a_window_too_small_for_the_proposal_says_so` pasa de 80x24 a 80x14). **Pendiente:** PR #62 reordena la caja (fichero y qué primero, contenido exacto, luego detalles); al mergear `develop` tras #62 la caja de ejecución se alinea con ese orden y con los estilos de `/output`.

### D10 · Sin «permitir siempre» en este corte

- **Qué:** cada ejecución pide su caja. El diseño seguro para el corte siguiente: una regla es el argv **exacto** + la carpeta relativa + la identidad del programa (ruta real y SHA-256 del fichero), por carpeta de trabajo (HMAC), guardada en la base con su caja propia, listable (`/run rules`) y revocable, que nunca vale si una palabra nombra una ruta fuera de la carpeta ni si el programa es de la carpeta o lo escribió el harness, y que **no** cubre el código que la orden ejecuta (un `conftest.py` nuevo). Las ejecuciones por regla quedan auditadas igual.
- **Por qué:** «permitir `pytest`» es permitir lo que el modelo escriba en los tests. Sin medir cuántas cajas molesta pedir, no se abre esa puerta.
- **Alternativas rechazadas:** reglas por prefijo o por programa (`pytest *`: cualquier argumento, `--rootdir=/`); reglas en un fichero de la carpeta (el modelo las escribiría).
- **Impacto:** ninguno en las specs de este corte; deuda 20.

### D11 · La ejecución como tercer tipo de paso del agente (tarea 6.2)

- **Qué (conectada tras mergear `agent-by-default`, `ad49434`):** el agente (un mensaje normal o `/agent`) conoce tres tipos de paso: lectura (por regla, sin caja), cambio de fichero (su diff en una caja) y **orden** (sus palabras en la caja de `/run`).
  - **Catálogo.** `workspace.run` (`server.RUN_ENTRY`, `operation: write`, nunca `auto_read`: `argv` como `lines` de 1–32 palabras de hasta 256 caracteres, `cwd` con el patrón de ruta, `timeout` 1–600) está **solo** en la vista del agente (`WorkspaceServer(runs=True)`, `with_workspace(runs=...)`), con una línea corta y una regla corta (`plan_prompt.RUN_RULE`) por economía de prompt. `TOOLS` no lo tiene; plan mode (`/plan`) tampoco: su plan da `tool_not_allowed`.
  - **Despacho.** La política lo deniega como cualquier escritura (`write_requires_approval`), así que ni la pasarela ni `execute_plan` pueden ejecutarlo. `approve_and_run` lo entrega al escritor del agente (`PlanSetting.run_writes`), que manda un plan de orden a `run_step.run_plan`: su fila de `plan_runs`, la misma `run_flow.run_command` que `/run` (misma caja, mismas filas, `source = model`), y un `PlanReport` con la forma del de las escrituras.
  - **Tres capas para plan mode**, como el escritor: la vista sin `run` (en la conversación, la sesión y el servidor: `WorkspaceServer(writes=False)` nunca lo tiene), sin escritor (`writes_not_offered`) y `run_command` con `plan_mode` (`plan_mode`, su fila, sin caja).
  - **Límites del bucle.** `write_flow.RunGuard`, uno por bucle: como mucho `MAX_RUNS_PER_LOOP = 5` órdenes (`run_limit`, con su fila, sin caja: vuelve al modelo como dato), y las órdenes que la persona rechazó, conocidas por lo que ejecutarían (programa real, palabras, carpeta). Repetir el mismo paso para el bucle antes de la caja; otra forma de la misma orden se para tras resolverla (`already_rejected`, fila `not_asked`). Los rechazos cuentan con los de los cambios para `MAX_LOOP_REJECTIONS`. Una caja sin respuesta (caducada, sin decidir, Ctrl+C, terminal no interactivo) para el bucle. Las órdenes no cuentan para `MAX_LOOP_WRITES`.
  - **El resultado.** Vuelve en el turno siguiente (`loop.results_block`): la línea del harness (código de salida, duración, motivo de parada, el grupo terminado) y la salida acotada, redactada y con los invisibles visibles, como líneas de resultado `| ` del bloque de datos, con 4 KiB como cualquier paso. Las rutas absolutas se cambian por `<path>` en las dos (`no_absolute_paths`, como `write_state`); eso también borra una palabra como `/run`.
  - **La caja** dice «the model's plan X, step 1 (a proposal: you decide); output is sent to <proveedor> as data in the next turn of this loop», o «is shown here only: /workspace send off holds it back from <proveedor>». Con `send off` y un proveedor de fuera, el bucle para antes de componer el turno (B2-12, igual que ante una lectura de la carpeta): no sale nada. `run_step` da además `session.SEND_OFF` como resultado, por si el turno se compusiera.
  - **Auditoría.** `tool_calls.plan_id` y `plan_step` enlazan la orden con el plan y el paso del bucle.
- **Mezcla de tipos (decisión por defecto):** un plan tiene pasos de **una sola clase** (`mixed_plan`), y un plan con una orden tiene **solo esa orden**. Por qué:
  - el modelo debe ver la salida de una orden antes de proponer la siguiente: una prueba que falla hace inútil la siguiente;
  - una caja por turno mantiene el tope de 5 con sentido;
  - un cambio y una orden en el mismo turno harían que la persona aprobara la orden sin ver si el cambio se escribió.
  Se lee primero, se cambia en un turno y se ejecuta en otro.
- **Alternativas rechazadas:**
  - varias órdenes por plan (la segunda se aprobaría sin ver la primera);
  - cambios y órdenes en un plan;
  - contar las órdenes en `MAX_LOOP_WRITES` (son de otra clase, con su propio tope);
  - mandar la marca de retenido con `send off` a un proveedor de fuera en vez de parar (la regla B2-12 de la carpeta para el bucle).
- **Impacto:** spec «La ejecución como paso del bucle», «Un paso de ejecución por plan», «Una orden rechazada no se vuelve a pedir», «El resultado de una orden vuelve como datos» y «Modo plan y límite por bucle»; mutantes M9, M11, M15 y M22–M29. **Pendiente:** PR #62 cambia la caja y los estilos; al mergearla, la caja de la orden sigue su disposición (`run_flow.header_lines` y `content_rows` son las únicas piezas).

### D12 · Auditoría: qué en claro y qué con HMAC

- **Qué:** migración `018_workspace_runs.sql` (`develop` llega a 016 y PR #62 toma 017, que se mergea antes: orden #62, #60, #63, #61). `tool_calls` lleva `tool='run'`, `operation='write'`, y los códigos cerrados de `tool_calls`. `workspace_runs` lleva en claro: origen (`person`/`model`), código (CHECK con la lista exacta `RUN_RESULT_CODES`), aprobación, medio, estado (`refused`, `not_approved`, `running`, `completed`, `uncertain`), el programa **solo** si es un nombre simple (`[A-Za-z0-9._+-]{1,64}`, GLOB en la base), número de palabras y bytes del argv, si está dentro y si lo escribió el harness, plazo, código de salida, motivo de parada, si el árbol terminó, bytes de cada flujo, redacciones, duración y horas. Con HMAC (clave local): argv y carpeta. Nunca: una palabra, una ruta, la salida, el entorno. Una fila `completed` sin aprobación concedida la rechaza la base.
- **Por qué:** el nombre del programa sirve para auditar («¿qué corrió?») sin exponer argumentos (`--token=…`, rutas personales). El HMAC permite reconocer la misma orden sin guardarla.
- **Alternativas rechazadas:** guardar argv en claro (credenciales en argumentos); no guardar el programa (la auditoría no diría nada útil).
- **Impacto:** spec «Auditoría de una ejecución sin contenido»; `tests/unit/test_storage.py`, `tests/security/test_sql_values.py`.

### D13 · Arranque con las utilidades del SDK, stderr por tubería

- **Qué:** el proceso se crea con `_create_platform_compatible_process(command, args, env, errlog=PIPE, cwd)`; los dos flujos se leen en paralelo con anyio.
- **Por qué:** es el único camino que ya da grupo de procesos en POSIX y Job Object en Windows sin código por plataforma, y el que el supervisor MCP ya ejercita en las dos.
- **Alternativas rechazadas:** `subprocess`/`asyncio.create_subprocess_exec` propios (habría que escribir el Job Object con `ctypes`: rama por plataforma); stderr a un fichero temporal (más limpieza y secretos en disco).
- **Impacto:** amplía la deuda 5 (funciones privadas del SDK). El test estructural fija que en `harness/workspace` y `harness/shell` no hay otro sitio que arranque un proceso. Para no cargar el SDK en las órdenes que no lo usan, `conversation.py` importa `run_flow` solo dentro de `/run` (`tests/security/test_mcp_structure.py::test_the_cli_does_not_import_the_sdk_for_other_commands`).

### D14 · Códigos de rechazo cerrados

- **Qué:** `no_workspace`, `workspace_changed`, `workspace_busy`, `argv_empty`, `argv_too_long`, `argv_invalid_character`, `shell_syntax`, `timeout_invalid`, `cwd_invalid`, `cwd_outside`, `cwd_not_found`, `command_not_found`, `not_executable`, `program_refused`, `executable_changed`, `plan_mode`, `run_limit`, `start_failed`, `run_failed`; paradas `timeout`, `interrupted`; y `uncertain`. «Escrito por el harness» no es un rechazo sino una línea de aviso (D4). «No interactivo» no es un rechazo: la caja se muestra y el resultado es `undecided` (no ejecutado).
- **Por qué:** la persona y la auditoría ven el mismo código; el CHECK de la base impide uno inventado.
- **Impacto:** `tests/unit/test_workspace_run_flow.py::test_the_code_check_lists_exactly_the_run_result_codes`.

## Decisiones del dueño tomadas por defecto (revisables)

1. Solo argv; operadores de shell sueltos rechazados; palabras literales.
2. PATH y `PATHEXT` del arranque, búsqueda a mano solo en entradas absolutas; se muestra y arranca la ruta absoluta; identidad (con `ctime`) comprobada antes de arrancar.
3. Shells, elevaciones y `.bat`/`.cmd` rechazados por nombre, como comodidad declarada, no como control; el `;` de `find -exec` se acepta.
4. Un programa de la carpeta, o escrito por el harness en la sesión, se permite con una línea de aviso, no se rechaza.
5. Carpeta de la orden: raíz o subcarpeta confinada, nunca un enlace.
6. Entorno: `BASE_ENV_NAMES` + locale y `TERM=dumb NO_COLOR=1 GIT_TERMINAL_PROMPT=0 PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8:backslashreplace`; sin proxies ni tokens (un `uv`/`npm install` detrás de proxy falla).
7. Plazo 120 s por defecto, 600 s máximo; grupo de procesos terminado al vencer, con Ctrl+C y tras salir; lo que sale del grupo no se sigue y se dice.
8. Salida: 2 KiB + 6 KiB y 120 líneas (30 de cabeza) por flujo, 400 caracteres por línea, con marca.
9. Aprobación por ejecución, con un valor aleatorio por caja; sin «permitir siempre» (diseño en D10).
10. `/run` muestra la salida y no la envía; el agente la envía según `/workspace send` (con `send off` y un proveedor de fuera, el bucle para).
11. Auditoría: programa en claro si es un nombre simple; argv y carpeta con HMAC; la salida nunca.
12. Migración 018; fila SEC-17.
13. Una ejecución a la vez por proceso; otra se rechaza con `workspace_busy`.
14. Arranque con la utilidad del SDK y stderr por tubería.
15. Máximo 5 ejecuciones por bucle.
16. La cabecera de la caja sin rutas; las rutas enteras en las filas; la cabecera de toda caja de la pantalla completa, como mucho media caja y desplazable.
17. Avisos `files:` (palabras que nombran ficheros de la carpeta) y `paths:` (aproximado), sin rechazar nada.
18. `workspace.run` solo en la vista del agente (mensaje normal y `/agent`), nunca en plan mode; argumentos `argv`, `cwd` y `timeout`.
19. Un plan con una orden tiene solo esa orden; nunca cambios y órdenes en el mismo turno.
20. Una orden rechazada se conoce por su programa real, sus palabras y su carpeta; repetirla para el bucle sin caja; sus rechazos cuentan con los de los cambios.
21. `run_limit` vuelve al modelo como dato (no para el bucle); una caja sin respuesta sí lo para.
22. La salida que vuelve al modelo lleva las rutas absolutas como `<path>`.
23. Las órdenes no cuentan para el tope de 10 cambios por mensaje.

## Risks / Trade-offs

- [Sin sandbox: la orden aprobada hace lo que la cuenta puede] -> la caja lo dice en cada ejecución; aprobación por ejecución; sin «permitir siempre»; deuda 20.
- [Aprobar `pytest` aprueba el código de la carpeta, que el modelo pudo escribir] -> la caja lo dice; las escrituras del modelo pasaron por su propia caja con el diff; línea `inside` si el programa es de la carpeta.
- [Un proceso que llama a `setsid` o se demoniza sobrevive al fin del grupo] -> la línea del resultado y la caja lo dicen; deuda 20 (igual que la deuda 9 de MCP).
- [Con `HOME`, la orden lee `~/.ssh`, `~/.aws`, `~/.npmrc`, `~/.netrc`, `~/.gitconfig` y el llavero] -> la caja y `SECURITY.md` lo dicen; deuda 20.
- [Lo que el programa lee (`t.py`) no está ligado a la aprobación] -> línea `files:` en la caja; deuda 20.
- [Si el harness muere, el grupo POSIX queda huérfano] -> la fila queda `running` y pasa a `uncertain` al recuperar; no se repite; deuda 20. En Windows el Job Object lo termina al cerrarse el handle.
- [Ventana entre la comprobación de identidad y el arranque (milisegundos)] -> igual que la deuda 16/18: el atacante del diseño no es un proceso concurrente con la cuenta de la persona.
- [La red no se bloquea] -> no hay forma portable desde la biblioteca estándar; deuda 20.
- [Funciones privadas del SDK] -> deuda 5; el test estructural y los tests de árbol fallan si cambian.
- [Búsqueda del programa en Windows] -> a mano, sin carpeta actual y con el `PATHEXT` fijado; simulada en macOS, NOT RUN allí.

## Windows (NOT RUN)

Mismo código, sin ramas por plataforma (`tests/unit/test_portability.py`). Sin ejecutar en Windows:

- fin del grupo por Job Object al vencer el plazo, con Ctrl+C y tras una salida limpia;
- stderr por `PIPE` con `create_windows_process` y el camino `FallbackProcess` del SDK;
- la búsqueda a mano con el `PATHEXT` fijado (simulada en macOS);
- la identidad del programa (`st_ctime` es la creación: una reescritura en el sitio con su tamaño y su `mtime` no se ve);
- el rechazo de `.bat`/`.cmd` y de `cmd`/`powershell` en la práctica;
- la semántica de `os.access(X_OK)` (`not_executable`);
- la decodificación de salida con CRLF;
- el test de pantalla completa de `/run`;
- los tests con enlaces simbólicos, que se omiten donde la cuenta no puede crearlos.

## Revisión independiente de #63 (`496db91`)

Sin camino para ejecutar sin caja ni para ejecutar otro binario que el aprobado. Lo que salió de cada hallazgo (cada test se vio fallar primero; mutantes M17–M21 de `tasks.md` 9.2):

| # | Hallazgo | Quedó |
|---|---|---|
| 1 | migración 017 repetida con #62 y #61 | `018_workspace_runs.sql`; deuda 19 → 20 (la 19 es de `workspace-search`) |
| 2 | `shutil.which` en Windows: carpeta actual y `PATHEXT` vivo | búsqueda a mano (D2); mutantes M17, M18 |
| 3 | clave privada cortada entre cabeza y cola | se enmascara hasta su END o el cuerpo base64 de la cola (D8); M19 |
| 4 | «its process tree was ended» con un demonio vivo | «its process group was ended; a program that left the group is not tracked» (D7) |
| 5 | identidad sin `ctime` | `ctime_ns` en la identidad (D2); M20; Windows documentado |
| 6 | los ficheros que lee el programa no se ligan | frase de `SECURITY.md` corregida y línea `files:` (D4) |
| 7 | espacios Zs y U+2800 aceptados | rechazados (`argv_invalid_character`) y mostrados como `<U+XXXX>` (D1) |
| 8 | hash determinista por orden y sesión | valor aleatorio por caja (D9); M21 |
| 9 | lista de nombres incoherente | reducida a shells y elevaciones, declarada comodidad (D3); `;` de `find -exec` aceptado |
| 10 | `x=/etc`, `@/etc/passwd` sin aviso | detectados; el aviso se declara aproximado (D4) |
| 11 | Approve no se arma con una ruta larga | cabecera sin rutas y cabecera desplazable de media caja (D9) |
| 12 | «sin tokens» no protege las credenciales en disco | dicho en la caja, `SECURITY.md`, el runbook y la deuda 20 |

## Segunda revisión independiente de #63 (`157ae4c`)

Merge NO hasta corregir. Antes, `git merge origin/develop` dos veces: `33cb882` (#62: la caja con el contenido primero y su `Notice`; la caja de la orden la toma) y `c3e288b` (#61: `/remember` con su caja y la migración 019; la 018 rellena el hueco y se aplica en una base que ya tiene la 019). Lo que salió de cada hallazgo (cada test se vio fallar primero; mutantes M30–M37 de `tasks.md` 11.3):

| # | Hallazgo | Quedó |
|---|---|---|
| BLOQUEA-1 | la cabecera cortada y sin desplazar, y Approve habilitado | una sola región desplazable (cabecera, contenido, detalles) entre el título y los botones, en la caja compartida de todas las aprobaciones; `SeenRows` anota cada fila que el compositor dibuja y Approve espera a todas (End solo no basta); con menos de 3 filas, `NO_ROOM` y Approve deshabilitado; matriz por tipo de caja y tamaño (`test_approval_box_seen.py`) |
| ALTA-1 a | una orden del modelo puede leer `.env` | `denied_name_in_argv` antes de la caja, devuelto como dato; `/run` de la persona corre con su línea `names:` |
| ALTA-1 b | la salida con un secreto vuelve redactada | se retiene entera si algo parece una credencial (`credential_lines`: formas conocidas, asignaciones, `Authorization`, `Bearer`, base64 largo); el modelo recibe código, duración y la marca |
| ALTA-1 c | la caja no dice lo que una orden puede leer | línea `output:` con el proveedor y «a command can read any file your account can, including ones the harness itself never reads» |
| ALTA-1 d | documentación que prometía de más | runbook (dos sitios), `agent-by-default/design.md` (dos), `SECURITY.md`, deuda 20 |
| BAJA-1 | con send off, «how it ended goes back» | «nothing of it is sent: /workspace send off holds it back…» |
| BAJA-2 | una línea BEGIN cortada por el tope de 2 KiB | una BEGIN parcial al final de la cabeza abre la clave; lo que no se ve, documentado |
| BAJA-3 | `/run` y las URL se cambiaban por `<path>` | solo rutas reales: unidad, UNC, dos o más componentes o una raíz conocida |
| BAJA-4 | el rechazo recordado por el nombre escrito | por programa real, palabras y carpeta resuelta |
| BAJA-5 | sin aviso de un fichero escrito por el agente | línea `written:` |
| BAJA-6 | un fallo de la base al cerrar el plan acababa la conversación | `finish_plan` dice `uncertain: the plan's own row could not be closed` y sigue (órdenes y cambios) |
| BAJA-7 | gramática y filas ambiguas | «word N names…/words N and M name…»; filas `argv[n]` como cadena JSON; los homoglifos, límite inherente documentado |

Los rechazos a y la retención b son de mejor esfuerzo: la barrera sigue siendo la caja.

## Tercera revisión independiente de #63 (merge sí)

Seguimiento en `bugfix/code-run-followup` (tareas 12; mutantes M38–M53):

| # | Hallazgo | Quedó |
|---|---|---|
| MEDIA-1 | formas habituales de `.env` y patrones pasaban | nombres por subcadena y por palabra, `KEY`, URL con usuario, `.netrc`, JSON/YAML, `Authorization`, tokens largos; patrones con `fnmatch` en (a) |
| MEDIA-2 | falsos positivos cegaban el bucle de pruebas | nombre **y** valor; `fichero.py:`, `::` y `==` no son asignaciones; solo las líneas que casan se retienen; toda la salida con una clave privada o más de 5 |
| BAJA-1 | una o dos filas contaban tras un destello | la línea bajo la región empieza con su texto; solo cuentan filas sobre una disposición asentada |
| BAJA-2 | la persona no sabía qué se retuvo | línea `withheld from …` y la del plan lo dice |
| BAJA-3 | `file:///…` y `-/…` sin ocultar | ocultados |
| BAJA-4 | comillas parecidas en `argv[n]` | filas en ASCII |
| BAJA-5 | vías no vistas sin listar | globs y lecturas recursivas, nombres armados, retención de más |
| BAJA-6 | 018 editada en el sitio | migración 020 que reconstruye la tabla |

La retención sigue siendo de mejor esfuerzo; lo que cambia es que se equivoca menos hacia los dos lados y de forma visible.

## Migration Plan

Migración aditiva `018`; las bases anteriores la toman al abrir. Revertir: no usar `/run`; la tabla queda sin filas nuevas.

## Open Questions

- ¿Qué lista de variables añade la persona (proxy, registro privado)? Corte siguiente, con caja.
- ¿«Permitir siempre» según D10? Tras medir cuántas cajas pide una sesión real.

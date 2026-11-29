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

- **Qué:** la orden es `argv`: la primera palabra es el programa, las demás llegan tal cual. Un `argv` vacío, de más de 64 palabras, con una palabra de más de 1024 caracteres o de más de 8 KiB en total, o con un carácter de control o NUL, se rechaza. Una palabra que es **entera** un operador de shell (`|`, `||`, `&`, `&&`, `;`, `>`, `>>`, `<`, `2>&1`, `` ` ``…) se rechaza con `shell_syntax`; dentro de una palabra (`a;b`, `$HOME`, `*.py`) es texto literal. El proceso se arranca en un único sitio, `run._execute`, con `command=<ruta absoluta>` y `args=list(argv[1:])`.
- **Por qué:** sin shell no hay expansión, tuberías ni encadenado: lo que la caja muestra es exactamente lo que recibe `execve`/`CreateProcess`. Rechazar el operador suelto evita que la persona crea que `| tee` hace algo.
- **Alternativas rechazadas:** `shell=True` o `sh -c "<texto>"` (la caja no puede mostrar lo que el shell hará: variables, globbing, alias); un parser de shell propio (otra superficie que auditar); aceptar el operador como palabra literal sin avisar (la persona cree que encadena).
- **Impacto:** spec «Una lista de palabras sin shell»; `tests/security/test_workspace_run_structure.py` fija el único sitio y la lista; mutante M2 y M3.

### D2 · El programa se busca en el PATH del arranque, solo en entradas absolutas

- **Qué:** la conversación guarda su entorno al empezar. Un nombre sin separador se busca con `shutil.which` sobre ese PATH reducido a entradas absolutas (`pinned_path`); una ruta (`./tool`, `bin/x`) se resuelve contra la carpeta de la orden. La caja muestra la ruta absoluta encontrada (`found`) y, si es un enlace, el nombre del fichero real. La identidad del fichero (`dev`, `ino`, tamaño, `mtime_ns`) entra en el hash y se comprueba otra vez justo antes de arrancar (`executable_changed`). Se arranca la ruta `found`, no el nombre.
- **Por qué:** una entrada relativa o vacía del PATH (`.`) haría que un `python` de la carpeta, escrito por el modelo, ganase al del sistema. Fijar el PATH al arranque impide que algo cambie la búsqueda durante la sesión.
- **Alternativas rechazadas:** buscar en el PATH vivo (cambia entre la caja y el arranque); exigir siempre ruta absoluta (incómodo y no más seguro: la persona copiaría lo que viera); arrancar por nombre (el sistema volvería a buscar).
- **Impacto:** spec «El programa se resuelve en el PATH del arranque»; mutantes M8 y M13. **Windows:** `shutil.which` busca también en la carpeta actual y usa `PATHEXT` (deuda 20).

### D3 · Shells, elevación y escapes rechazados por nombre

- **Qué:** se rechazan con `program_refused`, por el nombre encontrado y por el del fichero real, sin mayúsculas y sin `.exe`: `sh bash zsh dash ksh mksh fish csh tcsh ash busybox cmd powershell pwsh wsl osascript`, `sudo doas su pkexec runas`, `env setsid nohup disown daemonize start-stop-daemon`, y cualquier `.bat`/`.cmd`.
- **Por qué:** un shell como programa reabre todo lo que D1 cierra (`bash -c "..."`); la elevación pediría contraseña con stdin cerrado o correría como root; `setsid`/`nohup` sacan el proceso del grupo y burlan D7. Windows ejecuta los `.bat`/`.cmd` a través de `cmd.exe` aunque no haya shell.
- **Alternativas rechazadas:** lista de programas permitidos (no hay una que sirva a pytest, npm, make, cargo, go…); no rechazar nada (la caja sería la única barrera contra `bash -c`).
- **Impacto:** es un **badén**, no una frontera: `python -c "import os; os.system(...)"` o un script de la carpeta pueden lanzar un shell igualmente. La deuda 20 lo dice. Mutante M4.

### D4 · Un programa de la carpeta se permite, con una línea de aviso

- **Qué:** si el programa es un fichero dentro de la carpeta de trabajo, la caja añade `inside: the program is a file of this work folder (<ruta>)`; si además el harness lo escribió en esta sesión (fila aplicada de `workspace_writes` de un plan de la sesión), añade `the harness wrote it in this session (its own box showed it)`. Si una palabra nombra una ruta fuera de la carpeta (absoluta o con `..`), la caja añade `paths: words N, M name paths outside the work folder`.
- **Por qué:** rechazar `./run_tests.sh` no protege nada: `python run_tests.py` hace lo mismo con un programa del sistema. Lo honesto es decirlo en la caja.
- **Alternativas rechazadas:** rechazar los programas de la carpeta (falsa seguridad; rompe `./gradlew`, `node_modules/.bin/...`); no decir nada.
- **Impacto:** spec «Una caja por ejecución ligada a lo mostrado»; `written_here` en `workspace_runs`.

### D5 · Carpeta de la orden confinada

- **Qué:** `--cwd` es relativa a la raíz de `/workspace`, pasa por `check_relative` y `name_refusal` y se recorre componente a componente sin seguir enlaces (`locate_cwd`); se rechaza con `cwd_outside`, `cwd_invalid` o `cwd_not_found`. La identidad de la carpeta y de la raíz se comprueban otra vez antes de arrancar (`workspace_changed`).
- **Por qué:** mismas reglas que las lecturas y escrituras: un enlace dentro de la carpeta no puede llevar la orden a otro sitio.
- **Alternativas rechazadas:** cualquier carpeta (la caja mostraría una ruta y la persona no la miraría); solo la raíz (rompe monorepos con `--cwd packages/x`).
- **Impacto:** spec «Carpeta de la orden confinada»; mutante M10.

### D6 · Entorno por lista blanca

- **Qué:** se copian del entorno de arranque solo `BASE_ENV_NAMES` de la lista MCP (en macOS `HOME LOGNAME PATH SHELL USER TMPDIR`, en Windows sus equivalentes: `APPDATA`, `SYSTEMROOT`, `PATHEXT`…) más `LANG LC_ALL LC_CTYPE`. El harness fija `TERM=dumb`, `NO_COLOR=1`, `GIT_TERMINAL_PROMPT=0` y `PYTHONDONTWRITEBYTECODE=1`. La caja muestra los nombres, nunca los valores.
- **Por qué:** tokens (`GITHUB_TOKEN`, `AWS_*`), proxies con credenciales y `HARNESS_*` no deben llegar a código que el modelo pudo escribir. `PYTHONDONTWRITEBYTECODE=1` se añadió por la demo: la caché de bytecode de Python se indexa por el `mtime` en segundos y el tamaño del fuente, así que una edición del mismo tamaño en el mismo segundo que una ejecución (`a - b` → `a + b`) quedaba oculta por un `.pyc` viejo (`tests/unit/test_workspace_run.py::test_an_edit_of_the_same_size_in_the_same_second_is_seen_by_the_next_run`, visto fallar primero).
- **Lo que necesitan las herramientas habituales:** `uv` necesita `HOME` (caché en `~/.cache/uv`) y `PATH`; `pytest`, solo `PATH` y un `HOME` para su caché (`.pytest_cache` va en la carpeta); `npm` necesita `HOME` (`~/.npmrc`, caché) y `PATH`. Las tres corren sin red si las dependencias ya están instaladas. **Se rompe:** `uv sync`/`npm install` detrás de un proxy (se descartan `HTTP(S)_PROXY`), un registro privado con token en el entorno, y un `.venv` activado por `VIRTUAL_ENV` (usar `uv run pytest` o `.venv/bin/python -m pytest`).
- **Alternativas rechazadas:** copiar todo menos una lista negra (siempre falta un nombre); configurar la lista por la persona en este corte (otra superficie; queda para el siguiente).
- **Impacto:** spec «Entorno por lista blanca»; mutante M7.

### D7 · Plazo, fin del árbol, stdin cerrado, una a la vez

- **Qué:** plazo por defecto 120 s, máximo 600 s (`--timeout`), comprobado cada 20 ms junto con el código de salida y la señal de parada. Al vencer, con Ctrl+C y **también tras una salida limpia** se llama a `_end_tree` (en un `finally` protegido): lo que el programa dejó en su grupo se termina. stdin se cierra al arrancar. Tras la salida se espera como mucho 1 s a que se vacíen los flujos. Un cerrojo del módulo (`one_at_a_time`) deja una sola orden a la vez en el proceso: otra se rechaza con `workspace_busy`, igual que `/run` durante un plan.
- **Por qué:** un `pytest -n` o un servidor de prueba dejan hijos; sin terminar el grupo seguirían vivos. Una orden que lee stdin esperaría para siempre. Dos órdenes a la vez mezclarían la salida y las cajas.
- **Medido:** ver la tabla de Context. La cota de fin del árbol es `TREE_END_BOUND_S` = 6 s (los 4 s de `_end_tree` más el vaciado y holgura).
- **Alternativas rechazadas:** `process.kill()` solo del líder (deja los hijos: mutante M5 lo demuestra); un pty (complica Windows y abre la puerta a programas interactivos); varias a la vez (sin caso de uso en este corte).
- **Impacto:** spec «Plazo que termina todo el árbol»; mutantes M5, M6 y M12. **POSIX:** si el propio harness muere, nadie termina el grupo (deuda 20).

### D8 · Salida acotada como texto ajeno

- **Qué:** por flujo se guardan en memoria 2 KiB de cabeza y 6 KiB de cola, y se cuentan bytes y líneas. Al mostrar: se redacta el texto entero primero (una clave privada partida en líneas), se cortan las líneas parciales del borde, se muestran como mucho 120 líneas (30 de cabeza) de 400 caracteres con los invisibles como `<U+XXXX>`, y una marca `[... N bytes and M lines not shown; the first and the last lines are kept ...]`. Cabecera por flujo `stdout: N bytes, L lines` o `stdout: empty`; prefijo `| `. Con `/run` la salida se muestra en un bloque ajeno y **no se envía**; nunca se interpreta ni se guarda.
- **Por qué:** el fallo de pytest suele estar al final y el comando al principio; un terminal o un proveedor con 50 MB de salida no sirven. Redactar antes de cortar evita que una clave partida pase entera.
- **Alternativas rechazadas:** fichero temporal para stderr (otra cosa que borrar y que puede quedar con secretos); guardar la salida en SQLite (la base crecería con contenido ajeno).
- **Impacto:** spec «Salida acotada como texto ajeno»; mutante M14.

### D9 · La caja de una ejecución

- **Qué:** cabecera compacta (para que el contenido quepa y «Approve» se arme en pantalla completa) y filas de contenido. Tal como se ve en la demo:

  ```
  Run approval requested
    program:  <ruta absoluta> -> python3.14 (found on the PATH of the start)
    cwd:      . in <carpeta> (keyed hash d1d1bdb68ef87807)
    env:      HOME LOGNAME PATH SHELL USER TMPDIR LANG LC_CTYPE, and TERM=dumb NO_COLOR=1 GIT_TERMINAL_PROMPT=0 PYTHONDONTWRITEBYTECODE=1; nothing else
    limits:   timeout 120 s, then its whole process tree is ended; stdin closed; output kept to 120 lines a stream
    source:   /run, typed by you; output shown here only, sent nowhere
    warning:  your account, NO sandbox: it can read, change and delete your files and use the network; pytest, npm test or make run this folder's code, which the model may have written: approving the command approves that code too
    hash:     <64 hex>
    expires:  <ISO> (UTC)
  ------------------------------------------------------------------------
  | command: python check.py
  | argv[0]  python
  | argv[1]  check.py
  ------------------------------------------------------------------------
  ```

  El hash (`ai-harness/workspace-run/v1`) cubre argv, programa encontrado y real, su identidad, la carpeta relativa, el entorno exacto (nombres y SHA-256 de cada valor), el plazo, los topes de salida, la sesión, el origen y el HMAC de la carpeta de trabajo; la identidad de la carpeta se comprueba otra vez antes de arrancar (D5). Pregunta de los botones: «Approve runs this one command now, exactly as shown; Reject runs nothing.» Un rechazo pide confirmación (`confirm_rejection`).
- **Por qué:** la persona aprueba lo que va a pasar, no una descripción. Una fila por palabra hace visible un espacio o un invisible dentro de una palabra.
- **Alternativas rechazadas:** mostrar solo la línea (`a b` y `"a b"` se verían igual); los valores del entorno (filtraría secretos en pantalla).
- **Impacto:** spec «Una caja por ejecución ligada a lo mostrado»; mutante M1.

### D10 · Sin «permitir siempre» en este corte

- **Qué:** cada ejecución pide su caja. El diseño seguro para el corte siguiente: una regla es el argv **exacto** + la carpeta relativa + la identidad del programa (ruta real y SHA-256 del fichero), por carpeta de trabajo (HMAC), guardada en la base con su caja propia, listable (`/run rules`) y revocable, que nunca vale si una palabra nombra una ruta fuera de la carpeta ni si el programa es de la carpeta o lo escribió el harness, y que **no** cubre el código que la orden ejecuta (un `conftest.py` nuevo). Las ejecuciones por regla quedan auditadas igual.
- **Por qué:** «permitir `pytest`» es permitir lo que el modelo escriba en los tests. Sin medir cuántas cajas molesta pedir, no se abre esa puerta.
- **Alternativas rechazadas:** reglas por prefijo o por programa (`pytest *`: cualquier argumento, `--rootdir=/`); reglas en un fichero de la carpeta (el modelo las escribiría).
- **Impacto:** ninguno en las specs de este corte; deuda 20.

### D11 · La costura del bucle, sin conectar

- **Qué:** `harness/workspace/run_step.py` define `RUN_ENTRY` (un `ToolEntry` `write`, nunca `auto_read`: `argv` como `lines` de 1–32 palabras de hasta 256 caracteres, `cwd` con el patrón de ruta, `timeout_s` 1–600), `RunBudget` (5 por bucle), `StepContext` y `run_step`, que llama al mismo `run_flow.run_command` con `source="model"`, la etiqueta «the model's plan X, step N (a proposal: you decide)» y adónde irá la salida, y devuelve el texto para el proveedor: la salida redactada y acotada con `/workspace send on`, `session.SEND_OFF` con `off`. El modo plan responde `plan_mode` sin caja; superar el presupuesto, `run_limit` con su fila. `RUN_ENTRY` **no** está en `TOOLS` y `loop_flow` no lo usa.
- **Por qué:** `agent-by-default` (en curso) cambia `loop_flow`, el catálogo y la caja: conectar ahora chocaría con esa rama. La costura deja probada la conducta que importa (misma caja, modo plan, límite, send off) para que conectar sea poner `RUN_ENTRY` en la vista del bucle y despachar `workspace.run` a `run_step` (tarea 6.2).
- **Alternativas rechazadas:** conectar en `loop_flow` ahora (conflicto seguro); esperar a `agent-by-default` (deja el MVP sin ejecutar).
- **Impacto:** spec «La ejecución como paso del bucle»; mutantes M9, M11 y M15.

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
2. PATH del arranque, solo entradas absolutas; se muestra y arranca la ruta absoluta; identidad comprobada antes de arrancar.
3. Shells, elevación, `env`/`setsid`/`nohup` y `.bat`/`.cmd` rechazados por nombre, como badén.
4. Un programa de la carpeta, o escrito por el harness en la sesión, se permite con una línea de aviso, no se rechaza.
5. Carpeta de la orden: raíz o subcarpeta confinada, nunca un enlace.
6. Entorno: `BASE_ENV_NAMES` + locale y `TERM=dumb NO_COLOR=1 GIT_TERMINAL_PROMPT=0 PYTHONDONTWRITEBYTECODE=1`; sin proxies ni tokens (un `uv`/`npm install` detrás de proxy falla).
7. Plazo 120 s por defecto, 600 s máximo; árbol terminado al vencer, con Ctrl+C y tras salir.
8. Salida: 2 KiB + 6 KiB y 120 líneas (30 de cabeza) por flujo, 400 caracteres por línea, con marca.
9. Aprobación por ejecución; sin «permitir siempre» (diseño en D10).
10. `/run` muestra la salida y no la envía; el bucle la enviará según `/workspace send`.
11. Auditoría: programa en claro si es un nombre simple; argv y carpeta con HMAC; la salida nunca.
12. Migración 018; fila SEC-17.
13. Una ejecución a la vez por proceso; otra se rechaza con `workspace_busy`.
14. Arranque con la utilidad del SDK y stderr por tubería.
15. Máximo 5 ejecuciones por bucle.

## Risks / Trade-offs

- [Sin sandbox: la orden aprobada hace lo que la cuenta puede] -> la caja lo dice en cada ejecución; aprobación por ejecución; sin «permitir siempre»; deuda 20.
- [Aprobar `pytest` aprueba el código de la carpeta, que el modelo pudo escribir] -> la caja lo dice; las escrituras del modelo pasaron por su propia caja con el diff; línea `inside` si el programa es de la carpeta.
- [Un proceso que llama a `setsid` o se demoniza sobrevive al fin del árbol] -> `setsid`/`nohup` rechazados como programa; el resto, deuda 20 (igual que la deuda 9 de MCP).
- [Si el harness muere, el grupo POSIX queda huérfano] -> la fila queda `running` y pasa a `uncertain` al recuperar; no se repite; deuda 20. En Windows el Job Object lo termina al cerrarse el handle.
- [Ventana entre la comprobación de identidad y el arranque (milisegundos)] -> igual que la deuda 16/18: el atacante del diseño no es un proceso concurrente con la cuenta de la persona.
- [La red no se bloquea] -> no hay forma portable desde la biblioteca estándar; deuda 20.
- [Funciones privadas del SDK] -> deuda 5; el test estructural y los tests de árbol fallan si cambian.
- [`shutil.which` en Windows busca en la carpeta actual] -> NOT RUN; la caja muestra la ruta absoluta encontrada.

## Windows (NOT RUN)

Mismo código, sin ramas por plataforma (`tests/unit/test_portability.py`). Sin ejecutar en Windows:

- fin del árbol por Job Object al vencer el plazo, con Ctrl+C y tras una salida limpia;
- stderr por `PIPE` con `create_windows_process` y el camino `FallbackProcess` del SDK;
- `shutil.which` buscando también en la carpeta actual, y la resolución con `PATHEXT`;
- el rechazo de `.bat`/`.cmd` y de `cmd`/`powershell` en la práctica;
- la semántica de `os.access(X_OK)` (`not_executable`);
- la decodificación de salida con CRLF;
- el test de pantalla completa de `/run`;
- los tests con enlaces simbólicos, que se omiten donde la cuenta no puede crearlos.

## Migration Plan

Migración aditiva `018`; las bases anteriores la toman al abrir. Revertir: no usar `/run`; la tabla queda sin filas nuevas.

## Open Questions

- ¿Qué lista de variables añade la persona (proxy, registro privado)? Corte siguiente, con caja.
- ¿«Permitir siempre» según D10? Tras medir cuántas cajas pide una sesión real.

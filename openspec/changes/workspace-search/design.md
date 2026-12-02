# Design

## Context

El motivo y las cifras están en `proposal.md`. Este change es el tramo B5 de `workspace-tools`, cuyo diseño (D5, D15) ya describe `glob` y `grep`. Aquí se mide lo que existe en `origin/develop` = `96bb8b7` (2026-11-28, macOS) antes de diseñar sobre ello:

| Pieza | Dónde | Medido |
|---|---|---|
| Confinamiento de una ruta | `harness/workspace/paths.py`: `check_relative`, `locate`, `read_located` | Tres fases; la tercera comprueba identidad, `st_nlink` y que resuelve dentro sobre el descriptor. Se reutiliza tal cual (D4). |
| Reglas fijas | `harness/workspace/rules.py`: `name_refusal`, `decode_checked` | Nombres y contenido; `decode_checked` da `credential_in_file`, `binary` (NUL o no UTF-8) o `too_large`. Se reutilizan (D4). |
| Recorrido de `list` | `harness/workspace/tools.py`: `_classify` | Marca enlaces, nombres prohibidos y nombres inservibles sin abrirlos; no entra en ellos. El recorrido de la búsqueda hace lo mismo (D4). |
| Argumento acotado | `harness/mcp/config.py`: `free_argument`, `BOUNDED_STRING_MAX_LENGTH` = 64 | Un `string` cuenta como acotado con un `pattern` y `max_length` ≤ 64; solo así corre por regla en `/agent` (A3-12 de `code-mode`). |
| Plazo de una llamada interna | `InternalServer.call_timeout_s` = 10; `server.bounded` | Espera en un hilo como mucho 10 s; el hilo no se puede cancelar (B2-9). |
| `re` en un hilo | medido aquí | `(a+)+$` con 25 «a» y «!» en un hilo: un `sleep(0.05)` del hilo principal volvió a los **2,54 s**. `re` no suelta el GIL: un plazo con hilos no llega a ejecutarse. |
| Comprobación de sintaxis de D5 | medido aquí (`re.search`, una línea de `n` «a» y «!») | `a*a*a*b`: 0,007 s (n = 100), 0,086 s (200), **1,18 s** (400). `\w*\w*\w*\w*b`: 0,014 s (50), 0,32 s (100), **8,7 s** (200). `\w*\w*\w*\w*\w*\w*b` con n = 200: **más de 30 s** (cortado). Ninguno tiene grupo cuantificado, referencia atrás ni «lookaround». |
| Arranque de un Python aislado | `subprocess.run([sys.executable, "-I", "-S", "-c", "import re, json, sys"])` | **21 ms** (5 medidas, 20,5–20,9 ms). |
| Auditoría de la carpeta | `014_workspace_codes.sql` | El `CHECK` de `workspace_events.code` enumera exactamente `codes.CODES`; `012_workspace_writes.sql` enumera `CODES` + los de escritura (`WRITE_RESULT_CODES`). Un código nuevo en `CODES` obligaría a reconstruir las dos tablas (D6). |
| Catálogo | `tests/unit/test_workspace_shell.py` | Las dos lecturas: **572** caracteres; tope 8 000. |

## Goals / Non-Goals

**Goals:**
- Que el modelo encuentre ficheros y líneas en una llamada, en vez de listar y leer a ciegas.
- Que nada de lo que `read` no leería salga por una búsqueda: el mismo código decide.
- Que ningún patrón pueda colgar la sesión ni el proceso del harness.

**Non-Goals:**
- La ergonomía completa de ripgrep: `.gitignore`, contexto, tipos de fichero, orden por fecha.
- Una orden de la CLI (decisión 1).
- Buscar fuera de la carpeta de trabajo, en el vault o en la memoria.

## Decisions

### D1. El patrón se busca en un proceso aparte con plazo, no con una sintaxis restringida (revisa D5 de `workspace-tools`)

- **Qué.**
  - `harness/workspace/matcher.py` arranca, una vez por llamada de `grep` y solo si hay algún fichero que buscar, `sys.executable -I -S -c <fuente fija del módulo>`, sin shell, con la salida de error a `os.devnull`.
  - El harness le manda por la entrada estándar, en una línea JSON en ASCII, el patrón; después, por cada fichero, sus líneas, ya leídas y comprobadas por el harness. El proceso responde con los **números** de las líneas que casan, nunca con texto.
  - Por cada fichero espera la respuesta como mucho `PATTERN_FILE_SECONDS` = **1 s** (o lo que quede de los 5 s de la llamada). Si no llega, mata el proceso (`kill` y `wait`) y la llamada se rechaza con `pattern_too_slow` (o, si lo que se agotó fue el tiempo de la llamada, termina con lo encontrado y la nota del tope, D5). Un proceso que no arranca, que no dice que está listo o que muere da `search_failed`.
  - El patrón se compila primero en el harness, que no busca con él: un patrón que no compila da `pattern_invalid` sin abrir ningún fichero ni arrancar nada.
  - El proceso tiene sus propios topes, para cuando nadie lo mata (D10). El harness lo arranca con un entorno que solo lleva `SYSTEMROOT`, y `atexit` mata los procesos vivos al salir.
- **Por qué.**
  - Las dos cifras de `Context`: un hilo no sirve (el GIL no se suelta), y la sintaxis de D5 deja pasar patrones de varios segundos con líneas de 200 caracteres. La premisa de D5 («el peor caso es polinómico y pequeño») no se cumple.
  - Matar un proceso es lo único portable que corta de verdad un `re.search`. 21 ms por llamada no se notan frente a una vuelta del proveedor.
  - El proceso no lee ficheros: solo ve líneas que el harness ya decidió que se podían leer, y devuelve números. `-I` deja fuera las variables `PYTHON*`, el directorio actual y el `site` del usuario; `-S`, el `site` entero.
- **Alternativas rechazadas.**
  - La comprobación de sintaxis de D5: medido arriba, no protege.
  - Un motor propio lineal (Thompson/Pike) en Python puro: correcto, pero [I] del orden de microsegundos por carácter y estado; 8 MiB por llamada serían decenas de segundos.
  - El módulo `regex` con `timeout`: dependencia nueva.
  - Cuantificadores posesivos o grupos atómicos forzados: cambian lo que casa (`.*+foo` no casa nunca).
  - Solo texto literal: el modelo pide expresiones (OpenCode, Claude Code y Codex las aceptan); un literal sigue siendo una expresión con `\` donde hace falta.
  - `multiprocessing`: con `spawn` vuelve a importar el módulo principal del harness; con `fork` no existe en Windows.
  - `harness.mcp.client.run_bounded`: cierra la entrada estándar y no admite un diálogo; el texto tendría que pasar por un fichero en disco.
- **Impacto.** D5 de `workspace-tools` queda revertida en su parte de expresiones: su requisito «Búsqueda acotada» (con `regex_not_supported` y `literal`) lo sustituye «Un patrón lento no bloquea la sesión» de este change. El servidor interno sigue sin ser un proceso; lo que es un proceso es el buscador, y solo existe dentro de una llamada a `grep`. Tests del patrón malo y de que el proceso ya no existe; requisito «Un patrón lento no bloquea la sesión».

### D2. Argumentos y catálogo cortos

- **Qué.**
  - `glob {pattern, path?}` y `grep {pattern, path?, glob?}`. `path` es el de `read` (`PATH_PATTERN`, 64 caracteres). Los patrones de `glob` (y el `glob` de `grep`) admiten `[A-Za-z0-9_.*?/-]`, y el de `grep`, cualquier carácter ASCII imprimible (`[ -~]+`); los dos, 64 caracteres.
  - Descripciones de una línea, sin la ruta de la carpeta: `glob`, «files of the work folder whose path matches (* ? **; no / = any folder)»; `grep`, «lines matching a Python regex in text files of the work folder; glob filters files».
  - Sin el `literal` de D5.
- **Por qué.**
  - 64 caracteres y un patrón hacen que los dos argumentos cuenten como acotados (A3-12), así que las búsquedas corren por regla en `/agent`, como `read`.
  - Cada argumento más es texto en cada envío (`prompt-economy`). Con D1, `literal` ya no protege de nada.
- **Alternativas rechazadas.**
  - 200 caracteres de patrón (D15 de `workspace-tools`): el argumento dejaría de estar acotado y `/agent` pediría la caja en cada búsqueda.
  - Opciones de mayúsculas o de contexto: `(?i)` dentro del patrón; el contexto, con `read` y `offset`.
- **Impacto.** `TOOLS` de `server.py`; el catálogo crece en dos líneas (cifra en tasks 3.1).

### D3. El patrón de `glob`: un comparador propio, sin `fnmatch`

- **Qué.** El patrón se parte por `/`. `*` casa con cualquier tramo de un nombre y `?` con un carácter, sin cruzar `/`; `**`, solo como componente entero, con cero o más carpetas. Sin `/`, casa con el nombre del fichero a cualquier profundidad. Se compara con el camino relativo a `path` (o a la carpeta), distinguiendo mayúsculas. La comparación es programación dinámica sobre nombre × patrón: lineal en el producto, sin retroceso. Vacío, absoluto, con un componente vacío, `.`, `..` o `**` dentro de un nombre: `pattern_invalid`.
- **Por qué.** `fnmatch` deja que `*` cruce `/` y no sabe de `**`; y traducir a `re` volvería a traer el retroceso de D1 a la búsqueda de nombres.
- **Alternativas rechazadas.** `pathlib.PurePath.full_match` (3.13): sigue el camino del sistema (en Windows, sin distinguir mayúsculas y con `\`), y el resultado tiene que ser igual en las dos plataformas. Clases `[]` y llaves `{a,b}`: más gramática que probar para la primera versión.
- **Impacto.** Requisito «Ficheros por patrón»; `search.glob_match`.

### D4. Un recorrido con las reglas de `list` y las lecturas de `read`

- **Qué.**
  - El recorrido empieza en `path` (forma, `check_names` y `locate`, como `read`; tiene que ser una carpeta para `glob`, carpeta o fichero para `grep`) y baja en profundidad, con los nombres ordenados (`sorted`, por punto de código).
  - Cada entrada se clasifica como en `list`: nombre inservible (su código de forma), nombre con una credencial de forma conocida (`credential_in_name`, D10), enlace o unión (`link`), componente o nombre prohibido (`denied_component`, `denied_name`), carpeta, fichero regular u otra cosa (`not_regular`). Lo que no es una carpeta permitida no se entra; lo que no es un fichero regular permitido no se lista ni se abre. Todo se cuenta por código.
  - Cada carpeta se lista solo si sigue siendo la que se clasificó (D10); si no, se salta con `changed`.
  - `grep` lee cada candidato con `read_located` y `decode_checked`, el mismo código que `read`; un `WorkspaceRefused` salta el fichero y suma uno a su código.
  - `.gitignore` no se interpreta y no hay carpetas que se salten por su nombre (decisión 2 de `workspace-tools`).
- **Por qué.** El mismo código que ya tiene sus mutaciones muertas (`workspace-tools` 2.12) decide qué se lee; no hay una segunda regla que pueda divergir.
- **Alternativas rechazadas.** `os.walk` o `Path.rglob`: siguen o no siguen enlaces según la versión y la plataforma, y no clasifican uniones. Saltarse `node_modules` y `.venv`: contradice la decisión 2.
- **Impacto.** Requisitos «Mismo confinamiento que las lecturas» y «Lo que read rechaza se salta y se cuenta»; `search.py`.

### D5. Topes, en un solo sitio

| Qué | Tope | Constante |
|---|---|---|
| Entradas recorridas (ficheros, carpetas y saltadas) | 5 000 | `SEARCH_MAX_ENTRIES` |
| Profundidad del recorrido | 32 carpetas anidadas bajo el inicio; la 33.ª se salta con `too_deep` | `SEARCH_MAX_DEPTH` |
| `glob`: ficheros mostrados | 200 | `GLOB_MAX_RESULTS` |
| `grep`: ficheros leídos / bytes leídos | 2 000 / 8 MiB | `GREP_MAX_FILES`, `GREP_MAX_BYTES` |
| `grep`: coincidencias mostradas | 100 | `GREP_MAX_MATCHES` |
| Línea citada | 300 caracteres y la marca ` … [line cut at 300 characters]` | `GREP_LINE_MAX_CHARS` |
| Salida | 16 KiB (`READ_MAX_OUTPUT_BYTES`) | `SEARCH_MAX_OUTPUT_BYTES` |
| Tiempo de la llamada / de un fichero en el buscador | 5 s / 1 s | `SEARCH_SECONDS`, `PATTERN_FILE_SECONDS` |
| Patrones | 64 caracteres | `PATTERN_MAX_CHARS` |

- **Qué.** Al llegar a un tope la llamada no falla: termina con lo encontrado y una nota del harness que dice qué tope fue y cuántos resultados más se vieron (`[truncated: N more …]`). Pasado el tope de mostrados, `glob` y `grep` siguen contando, dentro de los demás topes, para dar ese `N`.
- **Por qué.** Los números de D15 de `workspace-tools`, salvo tres: el patrón (64, D2), la línea buscada (no se salta ninguna línea larga: D1 ya protege, y saltarlas escondería coincidencias de un fichero minimizado) y el tiempo (5 s, por debajo de los 10 s de `call_timeout_s`, para que la llamada termine sola antes de que el servidor deje de esperarla).
- **Impacto.** Requisito «Topes y orden determinista»; mutaciones de tasks 5.1.

### D6. Tres códigos nuevos, fuera de los de escritura

- **Qué.** `pattern_invalid`, `pattern_too_slow` y `search_failed` van en `codes.SEARCH_CODES`. `EVENT_CODES` = `CODES` + `SEARCH_CODES` es la lista de `workspace_events`, que la migración **016** reconstruye como hizo la 014. `WRITE_RESULT_CODES` no cambia, así que `workspace_writes` (012) tampoco. `pattern_invalid` se decide con los argumentos solos: se audita como `denied`/`argument_invalid`, igual que un error de forma.
- **Por qué.** Una escritura nunca termina con un código de búsqueda. Meterlos en `CODES` obligaría a reconstruir también `workspace_writes`, que la rama de `/undo` puede estar tocando a la vez.
- **Alternativas rechazadas.** Reutilizar `forbidden_character` o `unreadable`: el código diría otra cosa que lo que pasó. Un resultado `ok` con una nota para el patrón lento: el modelo no distingue «no hay» de «no se buscó».
- **Impacto.** `codes.py`, `audit.py`, `016_workspace_search_codes.sql`, `tests/unit/test_workspace_audit.py` (que pasa a leer la 016; la 015 es la de `/undo`, #56).

### D7. Envío y auditoría: sin nada nuevo

- **Qué.** Las dos herramientas son del servidor `workspace`, así que `session.workspace_steps` ya las cuenta: con `/workspace send off` ningún paso suyo sale, haya casado, fallado o sido rechazado. La auditoría es `record_call`, con la ruta como HMAC y los argumentos (con el patrón) como HMAC de su JSON canónico.
- **Por qué.** El envío se decide por servidor desde la revisión de #54; una herramienta nueva no puede olvidarse de él.
- **Impacto.** Requisito «Búsqueda en el plan y en el bucle como las lecturas»; los tests de envío apagado de este change (también con un paso rechazado).

### D8. Redacción: la misma de `read`, y los ficheros con credencial ni se buscan

- **Qué.** Cada línea citada y cada ruta pasan por `render.shown_line` (visible, redactar, cortar, redactar). Un fichero con una credencial de forma conocida lo salta `decode_checked` antes de buscar en él.
- **Por qué.** Si se buscara en el texto sin redactar de un fichero con credencial y solo se redactara lo mostrado, el patrón serviría de oráculo («¿empieza por `ghp_a`?»). Saltar el fichero entero lo cierra para las formas que el harness conoce; para las que no conoce, la búsqueda dice lo mismo que diría `read`.
- **Impacto.** Requisito «Lo que read rechaza se salta y se cuenta».

### D9. Sin CLI

- **Qué.** No hay `main.py workspace glob|grep`.
- **Por qué.** La CLI de B1 existía para probar el confinamiento antes de la conversación; ahora la demo y los tests van por la conversación con el Mock, y cada orden más es texto de ayuda, códigos de salida y tests que mantener.
- **Impacto.** Decisión 1; la demo usa la conversación.

### D10. Lo que cambió tras la revisión independiente de #55 (2026-11-29)

La revisión no encontró fugas de confinamiento ni de contenido. Cada hallazgo se comprobó antes de arreglarlo, con un test que fallaba primero.

- **1. Un buscador huérfano (alta, comprobado en macOS).** Si el harness salía en mitad de una búsqueda lenta (la búsqueda va en un hilo *daemon*), el proceso seguía vivo con PPID 1 y al 100 % de un núcleo, quizá durante horas. Ahora hay tres defensas sin ramas por plataforma en el harness:
  - **El proceso se limita a sí mismo.** El temporizador de `faulthandler` con `exit=True` es un hilo de C que no necesita el GIL. Se arma a `CHILD_BUSY_SECONDS` = 3 s durante cada búsqueda y a `CHILD_IDLE_SECONDS` = 15 s mientras espera, y lo cierra aunque `re` tenga el GIL. Donde existe `resource`, además, `RLIMIT_CPU` = 15 s. Mientras espera, una entrada cerrada lo termina.
  - **El harness, al salir,** mata con `atexit` los procesos vivos.
  - **Lo que queda** (Windows tras una muerte de golpe) está en la deuda 19.
- **2. Adivinar un nombre con credencial (baja).** `glob` comparaba el patrón con el nombre en claro aunque lo mostrara redactado, así que `AKIA…E*` → 1 y `AKIA…X*` → 0 lo revelaban carácter a carácter. Ahora una entrada cuyo nombre tiene una credencial de forma conocida (`secret_kinds`) se salta y se cuenta (`credential_in_name`) antes de comparar, tanto en `glob` como en el filtro `glob` de `grep`; si es una carpeta, no se entra. Basta su propio nombre: ninguna credencial lleva `/`, y el `path` de inicio lo escribió el modelo y no se compara. Si un nombre así llega como `path`, se muestra redactado.
- **3. El entorno del proceso.** Antes heredaba el del harness, con los tokens que hubiera. Ahora solo lleva `SYSTEMROOT` (Windows lo necesita para arrancar).
- **4. Huecos de los tests.** Tests nuevos para la redacción de nombres, para el plazo de la llamada pasado al buscador y para el envío apagado con pasos `pattern_too_slow` y `search_failed`.
- **5. Profundidad.** El código entraba en 31 carpetas, no en 32: un error de uno. Ahora entra en 32 y salta la 33.ª, con un test en el límite.
- **6. La carrera del recorrido.** La carpeta se lista por un descriptor abierto con `O_NOFOLLOW | O_DIRECTORY` cuya identidad (`st_dev`, `st_ino`) es la de su `lstat` del recorrido; donde no hay listado por descriptor (Windows), la identidad se comprueba otra vez después de listar. Unas veinte líneas; lo que queda abierto en Windows está en la deuda 19.
- **Migración.** `/undo` (#56) se fusiona antes y se queda la 015; la de este change pasa a ser la 016.

### D11. `.`, `./` y `""` como `path` opcional son la carpeta entera (prueba del dueño, 2026-11-30)

**Qué pasó.** Con Copilot real, un plan se rechazó con `plan refused: argument_invalid (step buscar_calc): argument path does not meet its declared type or limits; nothing was run`. El modelo puso en `path` algo que `PATH_PATTERN` no acepta para decir «toda la carpeta»; el valor exacto no se pudo copiar, y lo más probable es `.`, `./` o `""`. La corrección que recibió el modelo solo repetía que el argumento no cumplía sus límites.

**Qué.**
- En las herramientas cuyo `path` es opcional (`list`, `glob`, `grep`), exactamente `""`, `.` y `./` se quitan del paso antes de cualquier comprobación (`WorkspaceServer.plan_arguments`, que el lector del plan llama solo para un servidor interno): es lo mismo que no poner `path`. Lo que se muestra, se resume con hash, se aprueba y se ejecuta es el paso sin `path`. Cualquier otro valor (`..`, `/`, `~`, `./src`, `.//`, con blancos) se comprueba como antes y se rechaza; un `path` obligatorio (`read`, `write`, `edit`) no se toca; un `path` que no es texto, tampoco.
- La corrección tras un `argument_invalid` de `path` añade una línea fija. La línea sale del propio servidor interno (`InternalServer.refusal_hint`, guardada en `Refusal.hint` al leer el plan), así que un servidor MCP externo con un argumento llamado `path` no la recibe (revisión de #70, BAJA 5).
  - Donde `path` es opcional: «Un path válido es relativo a la carpeta de trabajo, sin ./ ni / al principio y sin .. (por ejemplo src/app.py); para toda la carpeta, omite path.»
  - Donde es obligatorio (`read`, `write`, `edit`), la misma frase sin «omite path».
- La descripción de `glob` y `grep` en el catálogo termina en «; no path: the whole folder» (27 caracteres cada una; `list` ya lo decía).

**Por qué.** Es lo que un modelo escribe con naturalidad para «aquí», y no amplía nada: el paso resultante es uno que ya se aceptaba. El paso sigue siendo una lectura por regla con todos sus argumentos acotados (code-mode A3-12): se quita un argumento, no se añade ninguno.

**Alternativas consideradas y rechazadas.** *Ampliar `PATH_PATTERN` para aceptar `.`*: lo aceptaría también en `read`, `write`, `edit` y `cwd`, y dentro de rutas (`src/./x`). *Normalizar en la política del gateway*: la política es la de todos los servidores MCP; el sentido de `.` es de la carpeta de trabajo. *Normalizar al ejecutar*: lo aprobado y lo ejecutado serían dos textos distintos.

**Impacto.** Spec `workspace-search`: escenario «La carpeta entera como path». `InternalServer.plan_arguments` y `InternalServer.refusal_hint` (por defecto no cambian nada), `plan._spelled`, `Refusal.hint`. Sin migración. **Límite:** si el valor de la prueba fue otro (por ejemplo una ruta absoluta), se sigue rechazando, ahora con una corrección que dice cómo es una ruta válida.

## Riesgos / límites

- [El proceso buscador hereda la cuenta de la persona y podría leer cualquier fichero] → su código es una constante del harness, solo lee su entrada estándar y escribe números; lo arranca `sys.executable` con `-I -S`, sin shell. **Límite:** si alguien puede cambiar el intérprete del entorno, ya puede cambiar el harness.
- [Un hilo abandonado por `bounded` (Ctrl+C) sigue buscando] → la llamada tiene su propio plazo de 5 s y mata el proceso al acabarlo; el hilo no escribe nada y su resultado se descarta (B2-9).
- [El harness sale o muere en mitad de una búsqueda] → `atexit` y los topes del propio proceso (D10, 1). **Límite:** tras una muerte de golpe en Windows, hasta 3 s de un núcleo (deuda 19).
- [Carrera entre recorrer y abrir] → `read_located` comprueba identidad y que resuelve dentro; cada carpeta se lista solo si sigue siendo la clasificada (D10, 6). **Límite:** en Windows, un enlace puesto y quitado dentro del propio listado; serían solo nombres (deuda 19).
- [Coincidencias más allá del carácter 300 de una línea] → la línea se cita cortada y la coincidencia puede no verse; `read` con `offset` la muestra entera hasta 500.
- [Un patrón de `glob` no puede nombrar un fichero con espacios ni acentos] → `*` y `?` sí casan con ellos; lo mismo que `path` en `read`.
- [Windows] → NOT RUN: el arranque de `sys.executable` desde un entorno de `uv` con solo `SYSTEMROOT`, `kill`, el temporizador de `faulthandler` y el listado sin descriptor. Es el mismo código; las órdenes, en el runbook.
- **Límite que no se arregla:** el tope de 5 s cuenta también el arranque del buscador; en una máquina muy cargada una búsqueda grande puede acabar antes por tiempo y lo dice su nota.

## Decisiones del dueño (por defecto, 2026-11-28)

«Por defecto» quiere decir que se adopta la opción más segura y fina y que el dueño puede revisarla.

1. **Sin CLI** para `glob` y `grep` (D9).
2. **El patrón en un proceso aparte** con 1 s por fichero, en vez de la sintaxis restringida de D5 de `workspace-tools` (D1).
3. **Sin `literal`**: el patrón de `grep` es siempre una expresión regular de Python (D2).
4. **Patrones de 64 caracteres**, no 200, para que corran por regla en `/agent` (D2).
5. **`glob` sin `[]` ni `{a,b}`**, distinguiendo mayúsculas, y sin `/` casa con el nombre a cualquier profundidad (D3).
6. **Sin `.gitignore` ni carpetas saltadas por nombre** (decisión 2 de `workspace-tools`, D4).
7. **Las líneas largas se buscan enteras** y se citan cortadas a 300 caracteres (D5).
8. **Un patrón lento rechaza la llamada entera** (`pattern_too_slow`), sin las coincidencias de antes (D6).
9. **Los ficheros con nombre prohibido no aparecen en `glob`**, ni marcados: solo se cuentan (D4).

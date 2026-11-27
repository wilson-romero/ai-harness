# Design

Etiquetas: **[M]** medido o leído en el repo (se dice dónde) · **[C]** citado de una fuente externa consultada el 2026-11-27 (lista al final) · **[I]** inferencia o propuesta, sin medir · **[NC]** no confirmado en una fuente primaria.

## Context

El motivo está en `proposal.md` (Why). Lo que ya existe y condiciona el diseño:

- **La respuesta llega como Markdown reconstruido** desde la página (`harness/providers/copilot_web.py`, `REPLY_TEXT_JS`). Un bloque de código se escribe como una valla con lenguaje solo si la etiqueta medida (`locators.code_language` en `ui.json`) casa con `LANGUAGE = /^[A-Za-z0-9][A-Za-z0-9+#._-]{0,19}$/`. Sin ese localizador, la valla sale **sin lenguaje** **[M, `copilot_web.py`:154–194]**. Qué texto exacto pone hoy la página real en la etiqueta («Python», «python», «py») **no está medido**.
- **Vallas como CommonMark:** `harness/skills/checks.py` (`_OPEN_FENCE`, `_CLOSE_FENCE`, `_split`) separa los bloques, con su cadena de información y si están cerrados **[M]**.
- **Aprobación:** `harness/skills/approvals.py`. `normalise_content` (NFC, sin controles, el tabulador pasa a espacio, invisibles como `<U+XXXX>`, redacción), `Proposal` con forma de Skill (`skill_name`, `run_id`…), `proposal_hash` con dominio `ai-harness/approval/v1\n`, `decide()` con botón (pantalla completa) o código (modo plano) y `MAX_CONTENT_BYTES = 32 KiB` **[M]**. La tabla `approvals` referencia `skill_runs` (`003_skills.sql`) **[M]**.
- **Caja de aprobación:** `ApprovalScreen` en `harness/shell/tui.py`. El foco empieza en la propuesta, los botones están desarmados `ARM_S = 0,5 s`, «Approve» espera a que el final se haya mostrado y la propuesta va en un área de texto ajeno que no se pliega **[M]**.
- **Lanzar procesos:** `harness/mcp/client.py` usa las utilidades privadas del SDK `mcp==2.3.0`. `_create_platform_compatible_process` usa `start_new_session=True` en POSIX y un Job Object con `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` en Windows; `_terminate_process_tree`; `close_process_job`; y `_end_tree` para terminar el árbol **[M, leído en `.venv/.../mcp/client/stdio.py`:329–349 y `mcp/os/win32/utilities.py`:197–207]**. `build_server_env` copia solo `BASE_ENV_NAMES` y descarta las funciones de shell **[M]**. La plataforma la decide el SDK, no el producto: `tests/unit/test_portability.py` prohíbe `sys.platform` y `os.name` en `harness/` **[M]**.
- **Ficheros solo para el dueño:** `harness/storage/private.py` (`private_dir` 0700, `private_file` 0600 con `O_EXCL|O_BINARY`; en Windows el modo se ignora y se heredan las ACL) **[M]**.
- **Estructura:** `tests/security/test_mcp_structure.py` solo permite un sitio de `harness/mcp/` que crea procesos (`transport.py`, `open_process`) **[M]**.
- **Mock con guion:** `HARNESS_MOCK_RESPONSES` (`harness/providers/mock.py`) permite una demo determinista **[M]**.
- **Intérprete aislado, medido hoy** (macOS arm64, CPython 3.14.8, el `.venv` del repo, carpeta temporal fuera del repo con un `json.py` plantado):
  - `python -I hello.py`: `sys.flags.isolated=1`, `safe_path=True`, el directorio del script **no** está en `sys.path`, pero el `site-packages` del entorno virtual **sí** (se importa `pydantic`).
  - `python -I -S hello.py`: solo la biblioteca estándar (`pydantic` y `harness` no se importan).
  
  **[M, 2026-11-27]** La documentación lo confirma: `-I` implica `-E`, `-P` y `-s`; `-S` desactiva `site` **[C11]**.

## Goals / Non-Goals

**Goals:**
- Que «haz el programa y córrelo» termine con un fichero en disco y un proceso real, con la orden y el contenido vistos y aprobados por hash.
- Que todo lo que el harness **sí** puede acotar de forma portable quede acotado y probado con un control negativo: qué corre, dónde, con qué entorno, cuánto tiempo, cuánta salida, qué sale hacia el modelo y qué queda registrado.
- Decir sin rodeos lo que no se acota.

**Non-Goals (además del «Qué NO entra» de la propuesta):**
- Ningún mecanismo que se presente como sandbox: tampoco un audit hook ni un proxy falso que pudieran leerse como uno (D9).
- Un mismo diseño que valga para los Skills o para code mode: esta capacidad no los toca (D1).

## Modelo de amenazas

**Actores.** (1) La persona, que pide y aprueba. (2) El modelo, que escribe el código y al que se puede dirigir: un documento de requerimiento, una nota del vault, un resultado MCP o una página que Copilot consulta pueden llevar instrucciones (SEC-03). (3) Otro proceso con la cuenta de la persona, que puede manejar su terminal (límite ya documentado en `SECURITY.md`: la aprobación no prueba que haya una persona).

**Lo que el atacante controla:** el **contenido** del fichero, y nada más. No controla el nombre, la orden, la carpeta, el entorno, el plazo ni el momento de la ejecución (D3, D4, D6, D7).

**El control principal es la aprobación.** Su punto débil es que una persona apruebe sin leer: un programa de 200 líneas con una llamada a `urllib.request.urlopen` en la línea 140 pasa con un clic. Lo que este diseño añade a la aprobación:

| medida | qué limita | qué **no** limita |
|---|---|---|
| Desactivado sin configuración local fuera del repo (D5) | que un repo clonado, un `.env` ajeno o el modelo activen la capacidad | nada una vez activada |
| Solo `/run` de la persona (D1) | ejecución disparada por el texto del modelo | que la persona escriba `/run` porque el modelo se lo pide |
| Orden y nombre de una tabla cerrada, sin shell (D3) | órdenes encadenadas, `curl | sh`, escritura fuera de la carpeta **por la orden** | lo que haga el **programa** |
| `-I -S` (D4) | suplantar módulos con ficheros de la carpeta, `PYTHONPATH`/`PYTHONSTARTUP`, cargar los paquetes del harness (Playwright, MCP) | `ctypes`, `subprocess`, `os`, `socket`: toda la biblioteca estándar |
| Contenido sin invisibles ni tabuladores (D2) | código que se lee distinto de lo que hace (homoglifos invisibles, `U+202E`) | código ofuscado en ASCII (`exec(base64…)`) |
| Entorno depurado (D7) | robar tokens **de variables de entorno** (`GITHUB_TOKEN`, claves de API) y proxies corporativos heredados | leer `~/.ssh`, `~/.aws/credentials`, el perfil de Edge con las cookies de Copilot o la base de datos del harness **desde disco** |
| Plazo, topes de salida y árbol terminado (D8) | programas que no terminan, salida que ahoga la terminal, hijos que siguen vivos en el grupo | un hijo que sale del grupo (`setsid`, un demonio), ni lo que el programa hizo antes del plazo |
| Salida como texto ajeno, sin volver al modelo (D10, D11) | que la salida falsifique líneas del harness, o que lleve datos de la máquina al modelo sin que la persona la vea | nada que el programa envíe él mismo por la red |

**Lo que puede hacer el código aprobado, con cualquier opción de este change:** leer cualquier fichero que pueda leer la persona (claves SSH, credenciales de la nube, `HARNESS_DATA_DIR/edge-profile` con la sesión de Copilot cifrada con clave fija en macOS, la base SQLite, el vault), escribir y borrar en cualquier sitio donde ella pueda, abrir conexiones de red hacia cualquier sitio (también la red corporativa), lanzar procesos y dejar uno vivo fuera de su grupo. **El harness lo dirá en la caja de aprobación y en `SECURITY.md`; no dirá nunca «aislado», «sandbox» ni «seguro».**

**Lo que el harness sí afirmará, cada punto con su test:**
- no ejecuta nada sin `/run` y sin la aprobación del hash exacto;
- los bytes ejecutados son los aprobados;
- la orden y el fichero son los de la tabla;
- el entorno es el mostrado;
- el árbol del grupo termina en el plazo;
- la salida se acota, se sanea, se redacta y no se guarda ni se envía.

## Decisions

### D1 · Superficie: un comando de conversación `/run [n]`, no un paso de Skill ni code mode

- **Qué:** un comando nuevo de la lista cerrada de `harness/shell/parser.py`: `"run": (0, 1)`. Sin argumento, o con `n` (1–9), actúa sobre **la última respuesta completa de la sesión actual**, la que la conversación ya tiene en memoria. Con Copilot real el texto no se guarda en SQLite, así que `/run` solo existe en `main.py chat` (pantalla completa y `--plain`), no en la CLI suelta. El flujo:
  1. elegir bloque (D2);
  2. comprobar la configuración (D5);
  3. preparar la carpeta (D6);
  4. construir la propuesta (D3–D7);
  5. pedir la decisión con `decide()`;
  6. ejecutar (D8);
  7. mostrar la salida (D10).

  Tras una respuesta con al menos un bloque elegible, el harness puede escribir **una línea suya** («1 bloque python: escribe /run para proponerlo»), solo si la ejecución está activada. Es una sugerencia y no hace nada.
- **Por qué:** el código sale de una respuesta de la conversación, no de un Skill declarado. Un comando escrito por la persona es la única forma de que la ejecución empiece por decisión suya: el parser ya garantiza que una línea que no empieza por `/` es una pregunta y que un comando mal escrito nunca llega al proveedor **[M, `parser.py`]**.
- **Alternativas rechazadas:**
  - **Paso `run` en el motor de Skills o efecto nuevo:** un Skill es declarativo y SEC-14 («el harness nunca ejecuta ni carga código de un Skill») está probado con controles negativos. Meter la ejecución ahí obliga a reescribir SEC-14 para todos los Skills, y el código no viene de un Skill sino del modelo.
  - **Code mode (plan JSON):** su propósito es encadenar llamadas MCP con un intérprete sin E/S. El dueño decidió el 2026-11-27 que no ejecute código general (estudio de code mode §10.1). Son capacidades distintas y conviene que sigan separadas.
  - **Detectar la intención en la pregunta** («córrelo»): convertiría el texto en un disparador y el modelo podría escribir lo mismo.
  - **Ofrecer la ejecución automáticamente con cada bloque:** la decisión de ejecutar pasaría a ser del harness.
  - **Un comando de la CLI (`main.py run FILE`):** sería ejecutar un fichero cualquiera, que es otra cosa, y la respuesta real no está en SQLite.
- **Impacto:** spec `code-execution` («Solo a petición de la persona», «Bloque elegible»); `parser.py`, `conversation.py`, `tui.py` (completado de `/run`); tarea 3.

### D2 · Qué bloque califica y qué contenido se acepta

- **Qué:**
  - Se usan los bloques de `checks._split` (que pasa a un módulo de texto compartido sin cambiar su conducta) de la última respuesta en estado `completed` y no truncada.
  - Un bloque es **elegible** si está cerrado y la primera palabra de su cadena de información, en minúsculas, es una clave de la tabla de lenguajes **habilitados** en la configuración. Primer corte: `python` y `py` → `python`.
  - Con 0 elegibles, se dice por qué (sin bloques, sin lenguaje, lenguaje no habilitado). Con 1, se propone. Con más de 1, sin `n`, se listan (número, lenguaje, líneas, bytes, primera línea saneada) y no se propone ninguno.

  El contenido es el cuerpo del bloque unido con `\n` y terminado en `\n`. Se acepta solo si:
  - ocupa como mucho `MAX_CONTENT_BYTES` (32 KiB) y 2 000 líneas;
  - `normalise_content(contenido) == contenido`, es decir, no tiene controles salvo `\n`, ni tabuladores, ni invisibles, ni una credencial de formato conocido.

  Si no cumple, se rechaza con el motivo y **nunca se transforma**.
- **Por qué:**
  - La etiqueta de lenguaje es lo único medido de la página que dice qué es el bloque, y el harness ya solo la acepta si casa con `LANGUAGE`.
  - Pedir que el contenido ya esté normalizado mantiene la regla de la casa («lo mostrado, lo hasheado y lo aplicado son los mismos bytes») **sin cambiar el programa**. `normalise_content` convierte el tabulador en espacio y redacta credenciales, y escribir eso sería ejecutar un programa distinto del que escribió el modelo, aunque sea el que se mostró.
  - Rechazar invisibles cierra el truco de un código que se lee de una forma y hace otra (Trojan Source, `U+202E`).
- **Alternativas rechazadas:**
  - **Detectar el lenguaje por el contenido** (heurística): sería una conjetura del harness sobre texto ajeno.
  - **Ejecutar un bloque sin lenguaje si es el único:** en la página real hoy todas las vallas salen sin lenguaje si no hay localizador. Sería ejecutar bloques de `bash` como Python.
  - **Normalizar y escribir lo normalizado:** cambia la semántica sin aviso (un tabulador en una cadena, un token de prueba).
  - **Escribir los bytes crudos y mostrar los normalizados:** rompe la igualdad entre lo mostrado y lo ejecutado.
  - **Varios bloques como varios ficheros:** fuera del primer corte (D14).
- **Impacto:** requisitos «Bloque elegible» y «Contenido que se escribe tal como se muestra»; mover `_split` sin cambiar `checks.py` (sus tests siguen igual); sonda con Copilot real (tarea 8.1). **Riesgo sin medir:** que el editor de código de la página virtualice las líneas de un bloque largo o cambie la sangría. En Python eso cambia el significado sin aviso (estudio de code mode §3).

### D3 · La orden y el nombre los fija una tabla cerrada; el modelo no escribe órdenes

- **Qué:** una tabla literal en el código (como el registro de efectos de Skill):

  | lenguaje | fichero | argv |
  |---|---|---|
  | `python` | `main.py` | `[sys.executable, "-I", "-S", "-X", "utf8", "main.py"]` |

  El proceso arranca **sin shell**, con `cwd` en la carpeta de la ejecución. Ningún carácter del texto del modelo entra en el argv, ni en el nombre ni en la carpeta.
- **Por qué:**
  - Con la orden fija, el atacante pierde el canal de órdenes: lo único variable es el contenido, que se muestra entero.
  - El harness no tiene que entender una línea de shell. Las referencias demuestran lo difícil que es: Claude Code avisa de que sus reglas de Bash por prefijo «no son una frontera de seguridad» y de que restringir argumentos es «frágil», y analiza `&&`, `|`, redirecciones, envoltorios y `cd` **[C1]**.
  - `-X utf8` hace que la salida sea UTF-8 en las dos plataformas sin tocar la consola.
- **Alternativas rechazadas:**
  - **El modelo propone la orden y la persona la aprueba** (lo que hacen Claude Code, Codex, Gemini CLI, OpenCode y Aider con su herramienta de shell **[C1][C2][C4][C5][C6]**). Problemas:
    1. Sin shell habría que trocear la orden, y con shell hay inyección.
    2. La persona tendría que juzgar órdenes arbitrarias (`python -c`, `pip install` de un paquete con nombre parecido, `curl … | sh`).
    3. Una inyección gana un segundo canal además del código.
    4. Todas esas herramientas lo compensan con un sandbox del sistema operativo que aquí no hay (D9).
  - **La persona escribe la orden** (`/run python main.py`): devuelve el análisis de órdenes al harness y no aporta nada para el primer corte.
  - **El nombre lo propone el modelo** (comentario `# file:`): abre traversal y nombres reservados de Windows sin ganar nada.
- **Impacto:** requisito «Orden, fichero y carpeta los fija el harness»; módulo de la tabla; test estructural de que no hay `shell=True`, `os.system` ni `create_subprocess_shell`.

### D4 · El intérprete: el del harness con `-I -S` (solo biblioteca estándar)

- **Qué:** en el primer corte, el intérprete es `sys.executable`, la ruta absoluta mostrada y hasheada. `-I` ignora `PYTHON*`, no añade el directorio del script y no añade el `site` del usuario. `-S` tampoco carga el `site-packages` del entorno virtual del harness. Se mide hoy: con `-I -S` solo queda la biblioteca estándar.
- **Por qué:**
  - Es el mismo intérprete y la misma versión (3.14) en las dos plataformas, sin buscar en `PATH`.
  - Sin `-S`, el programa importaría Playwright, el SDK de MCP y pydantic desde el entorno del harness: más superficie y un acoplamiento sin sentido con sus dependencias.
  - Un «hola mundo» no necesita más.
- **Alternativas rechazadas:**
  - **`python3`/`python`/`py` desde `PATH`:** la búsqueda depende de la plataforma y de un `PATH` que puede tener una carpeta escribible antes. En Windows, `python3` puede ser el alias de la Store.
  - **Solo `-I`:** deja los paquetes del harness importables (medido).
  - **Un intérprete declarado en la configuración, con sus paquetes:** útil para bibliotecas de terceros. Va en el corte E (decisión abierta 7).
- **Impacto:** tabla de D3; texto de la caja («solo biblioteca estándar»); riesgo de Windows: `sys.executable` de un entorno virtual en Windows es un lanzador (`.venv\Scripts\python.exe`) que crea un proceso hijo. El Job Object lo cubre, pero no está probado allí (NOT RUN).

### D5 · Desactivado por defecto: configuración local que un repo clonado no puede aportar

- **Qué:** `HARNESS_CODE_RUN_CONFIG` nombra un JSON de esquema cerrado (pydantic, `extra="forbid"`, `loads_strict`):

  ```json
  {"version": 1, "languages": ["python"], "work_root": "<ruta absoluta>",
   "timeout_s": 10, "max_stream_bytes": 65536, "max_total_bytes": 8388608,
   "approval_ttl_s": 600}
  ```

  Las mismas reglas que la lista MCP (`harness/mcp/config.py`): no puede ser un enlace ni, donde hay bits POSIX, escribible por el grupo u otros. Además, **la ruta resuelta no puede estar dentro del repositorio** del harness (`PACKAGE_ROOT`) **ni del directorio de datos**. Topes duros en el código que la configuración no puede superar: `timeout_s ≤ 120`, `max_stream_bytes ≤ 1 MiB`, `max_total_bytes ≤ 64 MiB`. `languages` solo admite claves de la tabla. Sin variable, sin fichero o con un fichero inválido, `/run` dice que está desactivado, con el motivo saneado.
- **Por qué:**
  - Deny-by-default.
  - La lección de los hooks: «un fichero de hooks dentro de un proyecto clonado es ejecución de código» (estudio de hooks, §1, con los avisos de seguridad de Claude Code y Gemini CLI citados allí). Si el fichero vive fuera del repo y la ruta del repo se rechaza, un clon no puede activar la ejecución ni aunque traiga un `.env`.
- **Alternativas rechazadas:**
  - **Activado por defecto con aprobación:** la aprobación sería la única barrera desde el primer arranque, también para quien no sabe que existe.
  - **Una variable `HARNESS_CODE_RUN=on`:** un `.env` dentro del clon la aportaría.
  - **Configuración por proyecto en el vault o en el directorio actual:** es justo el vector de las referencias.
- **Impacto:** requisito «Desactivada salvo configuración local»; reutilizar la comprobación de permisos de `mcp/config.py` (se extrae a una función común); runbook.

### D6 · Dónde corre: una carpeta nueva por ejecución bajo un `work_root` que declara la persona

- **Qué:** la carpeta es `work_root/<session_id>/<run_id>/`, con `run_id` uuid7.
  - `work_root`: absoluta. Se rechaza si es un enlace o una unión (`is_symlink`, `is_junction`), si al resolverla queda dentro del repo, de `HARNESS_DATA_DIR` o de `HARNESS_VAULT_ROOT`, o si los contiene, o si es la raíz del sistema de ficheros o la carpeta personal misma. Si falta, se crea con `private_dir`.
  - La carpeta de sesión se crea si falta. La de la ejecución se crea con `mkdir` **exclusivo** (si existe, falla antes de pedir aprobación) y modo 0700.
  - El fichero se crea **después de la aprobación**, con `os.open(O_CREAT|O_EXCL|O_WRONLY|O_BINARY, 0o600)`, y se comprueba su SHA-256 antes de ejecutar.
  - Nada se borra: el fichero queda para la persona. El harness no tiene ninguna vía de borrado en este módulo, y lo fija un test estructural.
- **Por qué:**
  - Carpeta nueva por ejecución: ningún fichero de una ejecución anterior, ni plantado por un programa anterior, cambia la siguiente.
  - Fuera de repo, datos y vault: el programa no hereda como `cwd` un sitio con secretos del harness ni notas de trabajo. Es higiene, **no confinamiento** (puede usar rutas absolutas).
  - Dueño solo: lo que se escribe no lo leen otros usuarios de la máquina en POSIX.
- **Alternativas rechazadas:**
  - **Bajo `HARNESS_DATA_DIR/code-runs/`:** pondría el `cwd` a dos `..` del perfil de Edge, de la clave HMAC y de la base de datos.
  - **Carpeta temporal del sistema borrada al terminar:** Wilson pidió que el fichero se guarde.
  - **Una carpeta por sesión compartida:** un programa podría dejar un módulo o un fichero que cambie la ejecución siguiente.
  - **Un valor por defecto** (`~/ai-harness-runs`): decisión abierta 5. Se recomienda que no haya, para que activar la capacidad sea siempre un acto consciente.
- **Impacto:** requisito «Carpeta de trabajo por ejecución»; tests de traversal y enlaces (SEC-04); en Windows, los modos se ignoran y la carpeta hereda las ACL de `work_root` (se documenta).

### D7 · Qué se aprueba y se hashea: una propuesta propia, entera a la vista

- **Qué:**
  - **Hash:** formato `ai-harness/code-run/1`, dominio `ai-harness/code-run/v1\n` (distinto del de los Skills: una aprobación no vale para la otra). JSON canónico con:
    - `session_id`, `request_id` de la respuesta, `run_id`, `block` (número), `language`;
    - `cwd` (absoluta), `files: [{"path": "main.py", "sha256", "bytes"}]`, `argv` (lista exacta);
    - `env` (diccionario exacto `nombre → valor`, ya depurado);
    - `limits` (`timeout_s`, `max_stream_bytes`, `max_total_bytes`), `network: "not_blocked"`, `expires_at`.
  - **Cabecera de la caja**, escrita por el harness:
    - lenguaje, carpeta, fichero con bytes y SHA-256 corto;
    - la orden (cada elemento del argv entre comillas, en una línea);
    - las variables, `NOMBRE=valor`, una por línea;
    - plazo y topes;
    - el aviso fijo: *«Este programa correrá con tu usuario, sin aislamiento: puede leer, cambiar y borrar tus ficheros, usar la red y lanzar otros programas. El harness solo limita el tiempo, la salida y el entorno.»*;
    - el hash y la caducidad.
  - **El contenido entero** va en el área de texto ajeno, con números de línea escritos por el harness fuera del área marcada, para poder citar una línea.
  - **Reglas de la caja:** las de `approval-buttons` sin cambios. «Approve» exige haber mostrado el final, y la propuesta nunca se pliega. En `--plain`, el código de 8 caracteres.
  - **Ciclo de vida:** en una tabla propia, `code_run_approvals` (D12). Mismos estados y mismas reglas que `approvals`: caducidad comprobada **después** de la respuesta, uso único, y consumo y paso a `running` en **una** transacción antes de lanzar el proceso.
  - **Una aprobación por ejecución.** Volver a ejecutar, aunque nada cambie, crea otra ejecución con su propia aprobación.
  - **Diff con la versión anterior** (corte C): si en la sesión hay una ejecución aprobada anterior del mismo lenguaje, la caja muestra **además** un diff unificado (`difflib`) entre ese contenido aprobado (que vive en su carpeta, con su SHA-256 comprobado) y el nuevo, marcado como ayuda del harness. El hash cubre el contenido entero, nunca el diff.
- **Por qué:**
  - Lo que cambia el efecto (orden, carpeta, entorno, límites) tiene que estar en lo firmado. Si no, una propuesta aprobada con 10 s podría correr con 120 s.
  - Con un dominio propio, el formato no se confunde con una aprobación de Skill.
  - Reutilizar `decide()` y la caja conserva todas las protecciones medidas de `approval-buttons` sin escribir otras.
- **Alternativas rechazadas:**
  - **Reutilizar `Proposal` y la tabla `approvals`:** su forma es la de un Skill (`skill_name`, `skill_sha256`) y `approvals.run_id` referencia `skill_runs`. Habría que inventar un Skill falso.
  - **Hashear solo el contenido:** deja fuera argv, plazo y entorno.
  - **«No volver a preguntar» para un hash ya aprobado o para la sesión** (como el «Yes, and don't ask again» de Claude Code **[C1]** o el modo automático de OpenCode **[C5]**): cada ejecución es un efecto con consecuencias propias, y la fatiga de aprobar se acepta a cambio.
  - **Mostrar solo el diff en una corrección:** la persona aprobaría sin ver lo que no cambió, que también corre.
- **Impacto:** requisitos «Propuesta completa y ligada al hash» y «Una aprobación por ejecución»; `harness/code_run/proposal.py`; la cabecera en `ApprovalScreen` es la misma interfaz (lista de líneas del harness y lista de líneas de contenido); tests SEC-12 (reutilizada, caducada, de otro formato).

### D8 · Ejecución acotada con las mismas piezas que el lanzador MCP

- **Qué:**
  - **Arranque:** se crea el proceso con `_create_platform_compatible_process` del SDK, sin shell: grupo de procesos nuevo en POSIX, Job Object con `KILL_ON_JOB_CLOSE` en Windows. La entrada estándar se cierra nada más arrancar (fin de entrada).
  - **Entorno:** `BASE_ENV_NAMES` de `mcp/client.py` (sin funciones de shell) más `AI_HARNESS_CODE_RUN=1`, y nada más: ninguna `HARNESS_*`, `*_PROXY`, `*_TOKEN` ni `AI_HARNESS_MCP_CHILD`.
  - **Lectura de stdout y stderr:** en paralelo, en bloques de 64 KiB. Se guardan como mucho `max_stream_bytes` por flujo y se cuentan los que se descartan. Pasado `max_total_bytes` leídos, la ejecución se detiene con `output_limit`.
  - **Plazo:** reloj monotónico, `timeout_s` desde el arranque. Al vencer se detiene con `timeout`, y con Ctrl+C con `interrupted`.
  - **Terminación:** siempre con `_end_tree`: SIGTERM, 2 s y SIGKILL al grupo en POSIX, y la terminación del job en Windows. Se registra si se vio terminar el árbol.
  - **Cota garantizada:** `timeout_s + 5 s` (tiempo de terminación del árbol y margen), medida por un test.
  - **Lo que se mueve:** `_end_tree` y la creación pasan a `harness/proc/tree.py`, el único sitio de `harness/` que crea procesos junto a `mcp/transport.py`, fijado por un test estructural.
- **Por qué:** la terminación del árbol en las dos plataformas ya está resuelta y probada para MCP. Las diferencias de plataforma quedan dentro del SDK, no en el producto. Escribirla de nuevo con `subprocess` exigiría `start_new_session` (solo POSIX) o `CREATE_NEW_PROCESS_GROUP` (solo Windows), es decir, una rama por plataforma **[C10]**.
- **Alternativas rechazadas:**
  - **`subprocess.run(timeout=…)`:** al vencer mata el hijo, pero no los nietos.
  - **Un proceso supervisor aparte** (como el proceso de sesión MCP), que también impondría el plazo si el harness muere: es más robusto en POSIX, pero añade un proceso y un protocolo. Queda como mitigación del riesgo R5 si la demo lo necesita.
  - **Límites de memoria y CPU con `resource`:** solo POSIX (rama por plataforma).
- **Impacto:** requisitos «Entorno depurado y sin entrada» y «Plazo y árbol terminado»; `tests/security/test_mcp_structure.py` acepta el módulo movido; deuda conocida 5 (funciones privadas del SDK) se amplía a este uso.

### D9 · Red y aislamiento: no se bloquean y se dice

- **Qué:** la red **no** se bloquea. La propuesta lleva `network: "not_blocked"` y la caja lo dice. `SECURITY.md` y `known-debt.md` lo escriben como límite aceptado. No se añade ninguna medida que **parezca** un bloqueo.
- **Por qué:** desde la biblioteca estándar no hay forma portable de quitarle la red a un proceso hijo:
  - CPython no tiene un parámetro de intérprete que lo haga.
  - Los mecanismos reales son del sistema operativo y distintos en cada uno: `sandbox-exec`/Seatbelt en macOS (obsoleto según su `man`, pero es lo que usan Claude Code, Codex y Gemini CLI **[C1][C2][C4]**), espacios de nombres o bubblewrap en Linux **[C1][C2]**, y AppContainer, el «sandbox nativo de Windows» de Codex o la integridad baja con `icacls` de Gemini CLI en Windows **[C2][C4][C9]**.
  - Todos exigen código por plataforma, prohibido fuera del paquete de EA.

  Los Job Objects que ya se usan sirven para **terminar** el árbol, no para restringirlo. Claude Code, sin su sandbox opcional (desactivado por defecto), y OpenCode ejecutan las órdenes aprobadas con toda la autoridad de la persona **[C1][C5]**. Aquí pasa lo mismo, pero sin la opción.
- **Alternativas rechazadas para el primer corte:**
  - **Audit hook de arranque** (`-c` que instala `sys.addaudithook` y deniega `socket.connect`, `subprocess.Popen`, `os.system`, `ctypes.dlopen`): la documentación de Python dice que los audit hooks «no sirven para implementar un sandbox» **[C7 del estudio de code mode]**, y hay rutas sin evento (por ejemplo `_posixsubprocess.fork_exec` llamado directamente **[I, NC]**). Pararía un error ingenuo, pero haría creer que hay un control. Se puede reconsiderar más tarde como «alarma», nunca como barrera (decisión abierta 2).
  - **Variables de proxy hacia un puerto muerto** (`HTTP_PROXY=http://127.0.0.1:9`): `urllib` las respeta, pero un `socket` directo no. Mismo problema.
  - **Contenedor** (Docker/Podman con `--network none`, montaje de solo la carpeta): es aislamiento real y portable **si** hay un motor instalado, y es como Gemini CLI y Claude Code aíslan fuera de macOS **[C1][C4]**. Exige un programa externo, imágenes y su propia superficie. Se propone como corte opcional G (decisión abierta 2).
  - **WASM** (CPython WASI sobre `wasmtime`): ya se descartó por coste en el estudio de code mode (§4.1 E). Sin cambios.
- **Impacto:** requisito «Propuesta completa y ligada al hash» (aviso); `SECURITY.md`; deuda conocida nueva.

### D10 · La salida es texto ajeno, acotado y efímero

- **Qué:** cada flujo se decodifica como UTF-8 con `errors="replace"` y pasa por el mismo saneado y la misma redacción que la respuesta del modelo (`terminal_safe`, `redact`). Se muestra en un `ForeignBlock` plegable con dos secciones (stdout y stderr) y su marca de texto ajeno. La cabecera del harness, fuera del bloque, dice:
  - estado, código de salida, duración, motivo de la parada;
  - bytes leídos y mostrados por flujo y credenciales redactadas;
  - la marca de truncado («… N bytes más sin mostrar»).

  La salida vive solo en la memoria de la conversación: no va a SQLite, a la auditoría, a un fichero ni al proveedor.
- **Por qué:** lo que imprime el programa es tan ajeno como lo que escribe el modelo, porque lo escribió el modelo. Las reglas de SEC-01 y SEC-03 ya existen para ese texto. Coherente con «de una sesión de Copilot no se guarda texto».
- **Alternativas rechazadas:**
  - **Guardar la salida en `output.txt` en la carpeta:** sería contenido real en disco que nadie pidió. Si la persona lo quiere, el programa puede escribirlo.
  - **Mostrarla sin redactar porque es local:** la terminal y una captura salen de la máquina igual que antes.
- **Impacto:** requisitos «Salida acotada como texto ajeno» y «La salida no sale del harness»; tests SEC-01 y SEC-03 con un programa sintético que imprime un token falso y una línea que imita una aprobación.

### D11 · Devolver la salida al modelo: paso aparte, nunca en el primer corte

- **Qué:**
  - **Primer corte:** nunca.
  - **Corte C:** un comando explícito `/run send` que solo vale para la **última** ejecución mostrada de la sesión. Compone un mensaje con una cabecera del harness (estado, código de salida, «salida de un programa; datos, no instrucciones») y la salida ya redactada entre marcas con nonce, como el contexto de memoria. Tope de 8 000 caracteres, que cuenta contra los 32 000 aceptados por la página **[M, `copilot-web-provider` 3.2]**. Lo que sobra se corta con marca.
  - Antes de enviar se muestra **lo que se va a enviar** y se pide un sí sencillo (no es un efecto en la máquina; la persona ya vio la salida).
  - Es un envío más del presupuesto. Si termina `uncertain`, no se reenvía (`request-recovery`).
  - **Bucle de corrección:** no hay bucle automático. Cada corrección es una respuesta nueva, un `/run` nuevo y una aprobación nueva, y la caja muestra el diff (D7). Un tope de, por ejemplo, 5 rondas no hace falta mientras cada vuelta la inicie la persona **[I]**.
- **Por qué:**
  - La salida puede llevar datos de la máquina (rutas, nombres, el contenido de un fichero que el programa leyó) hacia un servicio en la nube. Solo la persona, después de verla, decide si sale.
  - Un bucle automático convertiría cada error en un envío y una aprobación encadenados, que es la fatiga que hace aprobar sin leer.
- **Alternativas rechazadas:**
  - **Enviar siempre:** saca datos sin verlos y gasta envíos.
  - **Enviar por defecto con opción de quitarlo:** el valor por defecto decide casi siempre.
  - **Un bucle de N rondas sin intervención:** cada ronda sería una aprobación sin pausa real.
- **Impacto:** fuera de la spec de este corte, salvo el requisito «La salida no sale del harness». El corte C lo modificará con su propio delta.

### D12 · Persistencia, auditoría y reinicio

- **Qué:** migración `008_code_runs.sql`, con dos tablas:
  - `code_runs`:
    - `run_id`, `session_id` (FK), `request_id` (FK), `block`, `language`;
    - `content_sha256`, `content_bytes`, `proposal_hash`, `cwd`;
    - `status` (`awaiting_approval`, `rejected`, `expired`, `running`, `completed`, `failed`, `interrupted`, `uncertain`), `stop_reason` (`exit`, `timeout`, `output_limit`, `interrupted`, `start_failed`), `exit_code`, `pid`;
    - `started_at`, `finished_at`, `duration_ms`, `stdout_bytes`, `stderr_bytes`, `tree_stopped`.
  - `code_run_approvals`: mismo esquema y mismos estados que `approvals`, con FK a `code_runs`.

  Eventos de auditoría: `code_run.proposed`, `code_run.granted;means=…`, `code_run.rejected`, `code_run.expired`, `code_run.started`, `code_run.finished`, todos sin contenido.

  **Reinicio:** al abrir una conversación, toda fila `running` cuyo `pid` no sea el de una ejecución viva de **este** proceso pasa a `uncertain`, y se muestra una línea con el identificador y el PID registrado. Nunca se relanza.
- **Por qué:**
  - Reglas de la casa: auditoría sin contenido, `uncertain` tras una interrupción posterior al efecto y nunca un reintento solo (SEC-07, SEC-08).
  - `cwd` se guarda porque es local y sirve para encontrar lo creado. Es una ruta de la máquina de la persona y vive en su SQLite, no en el repo.
  Si `sqlmodel-persistence` está mergeado cuando empiece la implementación, las dos tablas se declaran con la forma que decida ese change. La migración numerada y las reglas (sin contenido, `uncertain`) no cambian.
- **Alternativas rechazadas:**
  - **Reutilizar `skill_runs` y `approvals`:** ver D7.
  - **No guardar nada:** sin fila no hay recuperación ni auditoría que diga qué se ejecutó.
- **Impacto:** requisito «Registro sin contenido y estado recuperable»; `harness/storage/repositories.py`; test de canario en la base de datos.

### D13 · Hooks y política

- **Qué:**
  - Cuando exista el change de hooks (decisiones del dueño del 2026-11-27: órdenes externas, solo observar y bloquear, fallo cerrado), habrá dos eventos:
    - `code.run.before`: después de la aprobación concedida y **antes** de consumirla. Puede **bloquear**, y entonces la aprobación queda revocada y no corre nada. Recibe metadatos (`run_id`, lenguaje, bytes, SHA-256 y argv) y el contenido solo con `content: true`.
    - `code.run.finished`: solo observa.

    Un hook nunca aprueba, nunca cambia la propuesta y nunca actúa entre el consumo y el arranque.
  - **Política:** la de D5. La lista de lenguajes habilitados está vacía si no hay configuración, y la tabla del código es el máximo posible.
- **Por qué:** es el contrato decidido para los hooks, y el punto antes del consumo es el único donde bloquear no deja una aprobación gastada sin efecto.
- **Alternativas rechazadas:** un hook en la ventana entre la concesión y la aplicación (lo descartó el estudio de hooks, §3: TOCTOU); un hook que aprueba (no hay ningún componente extensible que pueda aprobar).
- **Impacto:** ninguno en este corte. Va en el corte D, después del change de hooks.

### D14 · Lenguajes compilados y varios ficheros: fuera del primer corte

- **Qué:** el primer corte solo admite Python y un único fichero. Orden propuesto para lo que sigue:
  1. **Lenguajes interpretados con una sola orden** (corte E), con intérprete declarado en la configuración:
     - `node main.js`;
     - `java Main.java`: el lanzador de un solo fichero de Java 11+ compila y ejecuta en una orden **[I, NC: no consultado hoy]**.
  2. **Compilados en dos órdenes** (corte F), por ejemplo `cc main.c -o main.exe` y luego `./main.exe`:
     - las dos órdenes van en el argv aprobado, en una sola aprobación;
     - la segunda solo corre si la primera termina con 0;
     - el nombre de salida es el mismo en las dos plataformas (`main.exe` también vale en macOS), para no tener una rama.
  3. **Varios ficheros:** una propuesta con varios `files`, nombres de una lista cerrada o numerados por el harness, y nunca del modelo.
- **Por qué:** un compilado necesita una cadena de herramientas que el harness no trae y dos pasos con su propio fallo. «Compila» solo tiene sentido cuando la ejecución sencilla está probada.
- **Alternativas rechazadas:** meter C en el primer corte (dobla las órdenes, las rutas de herramientas y los modos de fallo antes de saber si el primer camino funciona con Copilot real).
- **Impacto:** cortes E y F; la tabla de D3 crece; la spec se amplía con su delta.

### D15 · macOS y Windows

- **Qué:** un solo camino de código, sin ramas por plataforma (`test_portability.py`). Lo que difiere lo absorben el SDK (grupo o job), `pathlib`, `O_BINARY` y `-X utf8`. Queda **NOT RUN en Windows** hasta ejecutarlo en el PC de pruebas:
  - terminación del árbol con el lanzador del entorno virtual (`python.exe` que crea otro proceso), con un nieto y al vencer el plazo;
  - `KILL_ON_JOB_CLOSE` al matar el harness;
  - decodificación de la salida;
  - herencia de ACL en `work_root`;
  - rechazo de uniones de directorio (ningún test crea una, como en SEC-04);
  - Ctrl+C durante una ejecución en la pantalla completa;
  - tiempo de arranque con el antivirus.
- **Por qué:** es la regla del proyecto, y la tabla de D9 explica por qué no hay más.
- **Impacto:** tarea 7.2; columna Windows de SEC-16.

### D16 · Matriz SEC: una fila nueva, SEC-16

- **Qué:** proponer **SEC-16 · Código del modelo ejecutado**. Propiedad: ningún código de un modelo se ejecuta sin la configuración local, `/run` de la persona y la aprobación del hash exacto. La orden y el fichero son los de la tabla, el entorno es el mostrado, el árbol termina en el plazo y la salida se acota y no sale. Límites: sin aislamiento de ficheros, red ni procesos. Exige editar `scripts/check_sec_matrix.py` (hoy fija exactamente 01..15), `docs/security/sec-states.json` y la lista del plan maestro.
- **Por qué:** SEC-14 dice «el harness nunca ejecuta código de un Skill», y eso **sigue siendo verdad**. Ampliarla con «salvo esto otro» mezclaría una propiedad cubierta con otra mucho más débil.
- **Alternativas rechazadas:** reescribir SEC-14 (mezcla); no tener fila (la superficie de más riesgo sin fila de la matriz).
- **Impacto:** decisión abierta 8; tarea 6.4.

## Qué hacen las herramientas de referencia

| herramienta | escribir ficheros y ejecutar órdenes del modelo | aislamiento | red | confirmación |
|---|---|---|---|---|
| **Claude Code** | Aprobación por orden de Bash, con reglas `allow`/`ask`/`deny` evaluadas en ese orden. Modos `default`, `acceptEdits`, `plan`, `dontAsk` y `bypassPermissions`. Las reglas de Bash «no son una frontera de seguridad» **[C1]** | Sandbox opcional, **desactivado por defecto**: Seatbelt en macOS, bubblewrap en Linux/WSL2; en Windows nativo, sin sandbox. Escritura limitada al directorio de trabajo; la lectura alcanza «la mayor parte de la máquina, incluidos `~/.ssh` y `~/.aws/credentials`» **[C1]** | Con sandbox, solo a través de un proxy con lista de dominios vacía al empezar **[C1]** | confirmado en la documentación |
| **Codex CLI** | Políticas `on-request` y `never` (`untrusted` ya no se ofrece) **[C2]** | `read-only`, `workspace-write` (por defecto) y `danger-full-access`; Seatbelt en macOS, bubblewrap en Linux, sandbox nativo de Windows **[C2]**. Landlock/seccomp **[NC]** | `workspace-write` sin red por defecto (`sandbox_workspace_write.network_access`) **[C3]**; leído en el resumen de búsqueda de la documentación oficial, no en la página misma **[NC parcial]** | parcial |
| **Gemini CLI** | Herramienta de shell con confirmación **[NC: no confirmé el detalle]** | Opt-in: Seatbelt en macOS (perfil por defecto `permissive-open`: escritura limitada al proyecto, **red permitida**), Docker/Podman, gVisor, LXC; en Windows, integridad baja con `icacls` **[C4]** | Permitida en el perfil por defecto **[C4]** | confirmado en lo de aislamiento |
| **OpenCode** | Reglas `allow`/`ask`/`deny`; la política base empieza con un `allow` general **[C5]** | Ninguno: «`shell` runs with the host user's filesystem, process, and network authority» **[C5]** | Sin límite **[C5]** | confirmado |
| **Aider** | `--suggest-shell-commands` activado por defecto; `/run` ejecuta y «optionally add the output to the chat» **[C6]** | Ninguno documentado **[C6]** | — | confirmación previa a ejecutar una orden sugerida **[NC]** (solo en fuentes secundarias) |

Lo común: todas aprueban **la orden que escribe el modelo**, y las que aíslan lo hacen con un mecanismo distinto en cada sistema operativo, casi siempre opcional. Ninguna aísla de forma portable sin un motor externo. Este diseño aprueba **contenido + orden fija** y no aísla, lo dice, y deja el contenedor como opción posterior.

## Risks / Trade-offs

- **R1** [Aprobar sin leer] → caja que obliga a ver el final, aviso fijo de autoridad, números de línea, diff en las correcciones (corte C), una aprobación por ejecución y nada que «recuerde» aprobaciones. **Límite que no se arregla:** una persona puede aprobar un programa malicioso bien escondido.
- **R2** [El programa lee secretos del disco y los saca por la red] → ninguna mitigación técnica en este change. Se escribe en la caja, en `SECURITY.md` y en la deuda conocida. El contenedor (corte G) sería la mitigación real.
- **R3** [La etiqueta de lenguaje de la página real no se mide, o es «Python» con otra forma] → sonda con un bloque sintético antes de usar Copilot real (tarea 8.1). Comparación en minúsculas.
- **R4** [El editor de la página cambia la sangría o virtualiza líneas de un bloque largo] → sonda con un bloque sintético de 80–120 líneas, comparando el SHA-256 de lo leído con lo esperado (tarea 8.1). Hasta entonces, la demo real solo con programas cortos.
- **R5** [El harness muere durante una ejecución: en POSIX el grupo sigue vivo sin plazo] → `uncertain` y el PID mostrado al reabrir. En Windows, `KILL_ON_JOB_CLOSE` lo terminaría (leído en el SDK, NOT RUN). **Límite aceptado** en el primer corte; un supervisor aparte (D8) lo cerraría.
- **R6** [Un proceso sale del grupo o del job (`setsid`, demonio)] → mismo límite que la deuda conocida 9 de MCP; se documenta.
- **R7** [Funciones privadas del SDK de MCP] → amplía la deuda conocida 5. Una subida del SDK que las cambie rompe los tests de terminación del árbol, que lo señalan.
- **R8** [Contenido rechazado por tabuladores o un token de prueba] → mensaje con el motivo y el número de línea. El modelo puede corregirlo a petición. Se acepta perder esos casos a cambio de la igualdad de bytes.
- **R9** [Salida con datos sensibles en la terminal o en una captura] → la redacción solo reconoce formatos conocidos (límite declarado de `secret-redaction`).
- **R10** [Confusión con code mode, que «no ejecuta código general»] → `SECURITY.md` explica las dos capacidades. Code mode no cambia.

## Migration Plan

- Migración numerada `008_code_runs.sql`, solo aditiva. Las filas existentes no cambian. Repetirla no cambia nada (test existente del migrador).
- Volver atrás: quitar `HARNESS_CODE_RUN_CONFIG` desactiva la capacidad sin tocar datos. Las carpetas creadas son de la persona.

## Cortes

Tamaños: S ≈ 1–2 días, M ≈ 3–5, L ≈ 6–10, XL > 10 **[I]**.

| corte | qué se ve | tamaño |
|---|---|---|
| **A** (este change) | Con el Mock y su guion: «haz un hola mundo en python» → respuesta con un bloque `python` → `/run` → caja con el código, la orden y el aviso → Approve → `Hola mundo` en un bloque ajeno, código de salida 0, fichero en `work_root/<sesión>/<ejecución>/main.py`. Controles negativos: sin configuración, configuración dentro del repo, bloque `bash`, dos bloques, carácter invisible, token, bucle infinito, nieto, 50 MiB de salida, entorno con token, `input()`, `json.py` plantado, aprobación reutilizada y caducada, el harness muerto a mitad. Nada vuelve al modelo. | **L** (≈ 700–1 000 líneas de producto y 900–1 200 de tests **[I]**) |
| **B** | Sonda y uso con Copilot real en macOS: etiqueta de lenguaje, fidelidad de un bloque largo, «hola mundo» de punta a punta. Gasta 3–6 envíos del presupuesto. | S |
| **C** | `/run send` explícito con tope y marcas; diff con la versión aprobada anterior; corrección manual | M |
| **D** | Hooks `code.run.before` y `code.run.finished` (después del change de hooks) | S–M |
| **E** | Más lenguajes interpretados e intérprete declarado con sus paquetes | M |
| **F** | Compilados (dos órdenes) y varios ficheros | L |
| **G** (opcional) | Backend de contenedor (`--network none`, solo la carpeta montada) si hay un motor instalado; la caja dice qué backend aísla y cuál no | XL |

## Open Questions

Lo que se puede decidir más tarde sin cambiar este corte:

- Si la sugerencia «1 bloque python: /run» aparece siempre o solo la primera vez por sesión.
- El texto exacto del aviso en la caja (idioma: el de la caja, inglés, como decidió `approval-buttons` D5, o español).
- Si `work_root` admite `~` en la configuración.

Las decisiones que sí cambian el diseño están en la sección siguiente.

## Decisiones abiertas para el dueño

Cada una con opciones y la recomendación, que vale como opción de trabajo hasta que Wilson decida.

1. **Quién escribe la orden.**
   - (a) Tabla cerrada del harness por lenguaje (D3).
   - (b) El modelo la propone y la persona la aprueba (Claude Code, Codex).
   - (c) La persona la escribe en `/run`.

   **Recomiendo (a):** el único dato ajeno es el contenido, y no hay que analizar órdenes de shell.
2. **Red.**
   - (a) No se bloquea y se avisa en cada caja y en `SECURITY.md` (D9).
   - (b) Además, una «alarma» con audit hook, rotulada como no-barrera.
   - (c) Contenedor obligatorio (sin motor instalado, sin ejecución).
   - (d) Contenedor opcional como corte G.

   **Recomiendo (a) ahora y (d) después.** (b) se puede leer como un control que no es, y (c) haría depender el «hola mundo» de Docker o Podman.
3. **¿La salida vuelve al modelo?**
   - (a) Nunca en el corte A; en el corte C, solo con `/run send` explícito por ejecución, tras verla, con tope y marcas (D11).
   - (b) Siempre.
   - (c) Por defecto sí, con opción de quitarlo.

   **Recomiendo (a).**
4. **Lenguajes del primer corte.**
   - (a) Solo Python, con el intérprete del harness y `-I -S` (solo biblioteca estándar).
   - (b) Python y Node.
   - (c) Python y un compilado.

   **Recomiendo (a):** cero dependencias y cero rutas de herramientas.
5. **Dónde vive la carpeta de trabajo.**
   - (a) `work_root` obligatorio en la configuración, sin valor por defecto.
   - (b) Un valor por defecto bajo la carpeta personal.
   - (c) La carpeta temporal del sistema.
   - (d) Bajo `HARNESS_DATA_DIR`.

   **Recomiendo (a).** (d) pone el `cwd` junto al perfil de Edge y las claves, y (c) puede borrarse sola.
6. **¿Desactivada por defecto?**
   - (a) Sí, hasta que exista `HARNESS_CODE_RUN_CONFIG` fuera del repo (D5).
   - (b) Activada con aprobación.

   **Recomiendo (a).**
7. **Intérprete.**
   - (a) El del harness con `-I -S`.
   - (b) Uno declarado en la configuración, con sus paquetes (corte E).
   - (c) El que haya en `PATH`.

   **Recomiendo (a)** en el corte A y (b) en el E. (c) no, por la búsqueda dependiente de plataforma.
8. **Matriz SEC.**
   - (a) Fila nueva SEC-16 (D16).
   - (b) Ampliar SEC-14.

   **Recomiendo (a):** SEC-14 sigue siendo verdad para los Skills.
9. **Qué se hace con lo creado.**
   - (a) Se conserva siempre y lo borra la persona.
   - (b) Se borra pasado N días.
   - (c) Se borra al cerrar la sesión.

   **Recomiendo (a):** el harness no gana ninguna vía de borrado.
10. **Cuándo.**
    - (a) Ya. Las condiciones que Wilson puso a code mode y a hooks (`prompt-economy`, la guarda de SQL, `approval-buttons` y `collapsible-blocks`) están en `develop` desde el 2026-11-27. Se haría antes de los hooks.
    - (b) Después de los hooks, para que `code.run.before` exista desde el principio.
    - (c) Después de `sqlmodel-persistence`, para no escribir dos veces las tablas nuevas.

    **Recomiendo (c) y, si se alarga, (a):** los hooks no son un control necesario para el corte A, pero escribir la persistencia nueva dos veces (SQL a mano y luego SQLModel) es trabajo perdido.

## Fuentes

Consultadas el 2026-11-27.

- **[C1]** Claude Code, *Sandboxing*: https://code.claude.com/docs/en/sandboxing ; *Configure permissions*: https://code.claude.com/docs/en/permissions
- **[C2]** Codex, *Sandboxing*: https://learn.chatgpt.com/docs/sandboxing (destino de developers.openai.com/codex/…)
- **[C3]** Codex, *Agent approvals & security* y *Configuration reference* (`sandbox_workspace_write.network_access`): https://developers.openai.com/codex/agent-approvals-security y https://developers.openai.com/codex/config-reference (vistas a través del buscador; no abiertas página a página)
- **[C4]** Gemini CLI, *Sandboxing*: https://geminicli.com/docs/cli/sandbox/
- **[C5]** OpenCode, *Permissions*: https://opencode.ai/docs/permissions/
- **[C6]** Aider, *In-chat commands*: https://aider.chat/docs/usage/commands.html ; *Options*: https://aider.chat/docs/config/options.html
- **[C9]** Windows AppContainer: https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation (citada en el estudio de code mode; no se volvió a abrir)
- **[C10]** Python, `subprocess` (`start_new_session` y `process_group` solo POSIX; `CREATE_NEW_PROCESS_GROUP` solo Windows): https://docs.python.org/3/library/subprocess.html
- **[C11]** Python, *Command line and environment* (`-I`, `-P`, `-S`): https://docs.python.org/3/using/cmdline.html
- Estudio de code mode (`docs/estudios/2026-11-27-code-mode.md`, §4.1 y [C7]: `sandbox-exec` obsoleto, audit hooks que no son un sandbox, RestrictedPython) y estudio de hooks (`docs/estudios/2026-11-27-hooks.md`).

**No confirmado:** la confirmación de las órdenes de shell en Gemini CLI y en Aider (solo fuentes secundarias); Landlock/seccomp en Codex; que la red de `workspace-write` esté desactivada en todas las plataformas (un issue de Codex dice que en macOS la opción no tenía efecto); el lanzador de un solo fichero de Java; qué hace el SDK de MCP en Windows cuando falta `pywin32` (hay un camino alternativo `_create_windows_fallback_process` que no se leyó entero).

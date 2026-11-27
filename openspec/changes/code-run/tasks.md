# Tasks

Estado: **solo planificado** (2026-11-27). Las decisiones del dueño están en `design.md` («Decisiones del dueño (2026-11-27)»). La implementación empieza cuando estén mergeadas `command-completion`, `tui-spacing`, `reply-rendering` y `response-mode`; no espera a `sqlmodel-persistence` (D12). Cada tarea del corte A lleva su oráculo, su control negativo (la comprobación tiene que haber dicho NO) y un hueco para el recibo.

## 1. Antes de escribir código

- [ ] 1.1 Medir de nuevo la premisa: ningún camino de `harness/` lleva un bloque de una respuesta a un proceso.
  - Oráculo: `grep -rn -E "subprocess|create_subprocess|open_process|os\.system|os\.exec|os\.spawn|Popen" harness/`. Solo aparece `harness/mcp/transport.py` (y `client.py` con las utilidades del SDK).
  - Recibo: salida del grep con el SHA de `develop`.
- [ ] 1.2 Repetir la medición de `-I` y `-I -S` del design (Context) con el intérprete del proyecto, en una carpeta temporal fuera del repo con un `json.py` plantado.
  - Oráculo: `sys.flags`, `sys.path` y si `pydantic` se importa, con y sin `-S`.
  - Control negativo: sin `-I`, el `json.py` plantado sí se importa.
- [ ] 1.3 Añadir el **Corte 11 · Ejecución de código aprobada** a `docs/plan/2026-11-24-ai-harness-cortes.md` (fila, riesgo N2, SEC, plataformas, dependencias), solo con la aprobación de Wilson.
  - Se ve hecho: el diff del plan, aprobado en el PR.

## 2. Configuración, tabla y carpeta (D3, D4, D5, D6)

- [ ] 2.1 `harness/code_run/config.py`: esquema cerrado, `HARNESS_CODE_RUN_CONFIG`, topes duros, reglas de permisos extraídas de `mcp/config.py` a una función común sin cambiar su conducta, y rechazo de la ruta dentro del repo o del directorio de datos.
  - Oráculo: `tests/unit/test_code_run_config.py`. Casos: sin variable; fichero ausente; campo desconocido; `timeout_s` 121; lenguaje fuera de la tabla; fichero dentro del repo; dentro del directorio de datos; enlace; escribible por el grupo (se omite donde no hay bits POSIX, con motivo visible). Los tests MCP de permisos siguen en verde.
  - Control negativo: quitar la comprobación «dentro del repo» → falla su caso.
- [ ] 2.2 Tabla cerrada de lenguajes (`python`, `py` → `main.py`, argv con `sys.executable -I -S -X utf8`).
  - Oráculo: un test que fija la tabla entera y comprueba que el argv no contiene ningún texto de la respuesta (un bloque cuya primera línea es `# run: python main.py; rm -rf ~`).
  - Control negativo: añadir un elemento tomado de la cadena de información del bloque → falla.
- [ ] 2.3 `work_root` y carpeta por ejecución: rechazo de enlaces y uniones, de rutas dentro o encima del repo, de los datos o del vault, de la raíz y de la carpeta personal; sesión creada si falta; ejecución con `mkdir` exclusivo (0700); fichero `O_CREAT|O_EXCL|O_BINARY` 0600 creado solo tras la aprobación.
  - Oráculo: `tests/security/test_code_run_paths.py`. Casos: traversal en el nombre imposible por construcción; `work_root` enlace (se omite si no se pueden crear enlaces); carpeta de ejecución preexistente → falla antes de la aprobación; modos 0700/0600 (solo POSIX).
  - Control negativo: `exist_ok=True` en el `mkdir` de la ejecución → falla el caso de la carpeta preexistente.
- [ ] 2.4 Test estructural: en `harness/code_run/` no hay `unlink`, `rmdir`, `rmtree`, `remove` ni `replace`.
  - Control negativo: un `os.unlink` añadido a una función → falla.

## 3. Bloque elegible y contenido (D1, D2)

- [ ] 3.1 Mover `_split` y `_Fence` de `checks.py` a un módulo de texto compartido sin cambiar su conducta.
  - Oráculo: los tests de `tests/unit/test_skill_checks.py` sin cambios y en verde.
- [ ] 3.2 Selección de bloques: solo de la última respuesta `completed` no truncada; bloque cerrado; lenguaje en minúsculas en la tabla y habilitado; 0, 1 o más de 1 bloques; `n` fuera de rango.
  - Oráculo: `tests/unit/test_code_run_blocks.py`, con respuestas sintéticas: `python` más `bash`, sin lenguaje, dos `python`, sin cerrar, `uncertain` con texto parcial, truncada y `Python` con mayúscula.
  - Control negativo: aceptar un bloque sin lenguaje cuando es el único → falla.
- [ ] 3.3 Contenido aceptado solo si `normalise_content(c) == c`, como mucho 32 KiB y 2 000 líneas, y con el motivo y la línea en el rechazo.
  - Oráculo: casos con U+200B, U+202E, un tabulador, un token sintético de formato conocido (el mensaje no lo repite), 32 KiB + 1 y un CRLF.
  - Control negativo: normalizar y aceptar → falla el test de bytes iguales.

## 4. Propuesta, aprobación y persistencia (D7, D12)

- [ ] 4.1 Migración `008_code_runs.sql` (`code_runs`, `code_run_approvals`) en SQL plano, y un único módulo de repositorio con SQL literal y parámetros `?` (D12, compatible con `sqlmodel-persistence`). La guarda de SQL lo acepta.
  - Oráculo: el test del migrador (dos veces, sin cambios) y un test de esquema que comprueba que no hay columnas de contenido ni de salida.
  - Control negativo: añadir una columna `stdout` → falla el test de esquema.
- [ ] 4.2 Propuesta `ai-harness/code-run/1` con dominio propio. Hashea cwd, ficheros, argv, entorno, límites, red y caducidad.
  - Oráculo: `tests/unit/test_code_run_proposal.py`: cambiar cualquier campo cambia el hash, y el mismo contenido como propuesta de Skill da otro hash.
  - Control negativo: quitar `limits` del diccionario → falla el caso del plazo.
- [ ] 4.3 Aprobación con `decide()` (botón o código), caducidad comprobada tras la respuesta, uso único, y consumo más `running` en una sola transacción antes de lanzar el proceso.
  - Oráculo: `tests/unit/test_code_run_approval.py`. Casos: concedida (botón y código), rechazada (no se crea fichero ni proceso), caducada, reutilizada, pulsación con otro hash, contenido que dibuja `[ Approve ]`, el modelo que dice «aprobado».
  - Control negativo: aceptar una aprobación `consumed` → falla el caso de la reutilizada (SEC-12).
- [ ] 4.4 Cabecera de la caja: aviso fijo de autoridad, orden, entorno, límites, red «no bloqueada», números de línea fuera del área ajena. La propuesta nunca se pliega y «Approve» exige el final.
  - Oráculo: test de la pantalla completa con un programa de 120 líneas (reutiliza el arnés de `test_shell_tui_buttons.py`) y test del texto plano.
  - Control negativo: quitar el aviso → falla el test que busca su texto.

## 5. Ejecución acotada (D8, D9)

- [ ] 5.1 Mover `_end_tree` y la creación del proceso a `harness/proc/tree.py`. MCP lo usa sin cambiar su conducta. `tests/security/test_mcp_structure.py` y un test estructural nuevo fijan los dos únicos sitios de `harness/` que crean procesos, ambos sin shell.
  - Oráculo: toda la batería MCP en verde, más el test estructural.
  - Control negativo: un `subprocess.run(..., shell=True)` en `harness/code_run/` → falla el estructural.
- [ ] 5.2 Entorno: `BASE_ENV_NAMES` más `AI_HARNESS_CODE_RUN=1` y nada más; stdin cerrado.
  - Oráculo: `tests/integration/test_code_run_exec.py`. Un programa sintético imprime su entorno con `GITHUB_TOKEN`, `HTTPS_PROXY`, `HARNESS_DATA_DIR` y `AI_HARNESS_MCP_CHILD` definidos en el padre, y ninguno aparece. Otro llama a `input()` y termina con `EOFError` antes del plazo.
  - Control negativo: copiar `os.environ` entero → falla.
- [ ] 5.3 Plazo, tope de salida, Ctrl+C y árbol.
  - Oráculo, con programas sintéticos:
    - un bucle infinito con plazo de 2 s termina en ≤ 2 s + la cota (medido);
    - un hijo y un nieto que duermen no siguen vivos tras el plazo (comprobado por PID);
    - 50 MiB en stdout dan `output_limit`, se muestran como mucho `max_stream_bytes` y aparece la marca de truncado;
    - `sys.exit(3)` da código de salida 3;
    - una interrupción simulada da `interrupted`.
  - Control negativo: terminar solo el proceso padre → falla el caso del nieto (SEC-15).
- [ ] 5.4 Un `json.py` plantado en la carpeta de la ejecución no se importa.
  - Control negativo: quitar `-I` del argv → falla.

## 6. Salida, auditoría, SEC y documentación (D10, D12, D16)

- [ ] 6.1 Salida saneada y redactada en un bloque ajeno plegable, con la cabecera del harness fuera del bloque.
  - Oráculo: `tests/security/test_code_run_output.py`, con un programa que imprime un token sintético, una línea con forma de aprobación del harness y secuencias de escape.
  - Control negativo: mostrar la salida sin `redact` → falla (SEC-01, SEC-03).
- [ ] 6.2 Nada de la salida ni del código sale del harness.
  - Oráculo: un canario sintético único en el código y en la salida. Tras ejecutar y hacer otra pregunta, el canario no está en la base de datos, en el directorio de datos ni en el texto enviado al Mock (salvo en `main.py` de la carpeta de trabajo, que es lo aprobado).
  - Control negativo: añadir la salida al siguiente prompt → falla.
- [ ] 6.3 Reinicio: matar el proceso de la conversación durante una ejecución larga y reabrir. La fila queda `uncertain` con su PID y no se relanza.
  - Oráculo: `tests/integration/test_code_run_crash.py` (proceso real). Si la plataforma lo permite, el test termina por su cuenta el grupo que quedó huérfano y lo anota (R5).
  - Control negativo: marcar `failed` en vez de `uncertain` → falla (SEC-07, SEC-08).
- [ ] 6.4 SEC-16 en `docs/security/sec-matrix.md`, `sec-states.json`, `scripts/check_sec_matrix.py` y la lista del plan maestro, según la decisión del dueño (adoptada por defecto el 2026-11-27). Si la revisa, se amplían los límites de SEC-14 sin cambiar su propiedad.
  - Oráculo: `scripts/check_sec_matrix.py` en verde.
  - Control negativo: citar un test que no existe → falla.
- [ ] 6.5 Documentación: sección «Ejecución de código» en `SECURITY.md` (qué garantiza y qué no, con las frases del modelo de amenazas), deuda conocida nueva (sin aislamiento, red sin bloquear, huérfano en POSIX si muere el harness, funciones privadas del SDK), `docs/runbook/code-run.md` (cómo activarla, dónde quedan los ficheros, cómo desactivarla) y `README.md`.
  - Oráculo: `scripts/check_public_safety.py` en verde. Sin rutas personales: la configuración de ejemplo usa rutas sintéticas.
  - Control negativo: una ruta `/Users/<alguien>/…` en el runbook → el guard la señala.
- [ ] 6.6 Portabilidad: `tests/unit/test_portability.py` en verde con el código nuevo, sin `sys.platform` ni `os.name`, y todo `os.open` con `O_BINARY`.
  - Control negativo: un `if os.name == "nt"` en `harness/code_run/` → falla.

## 7. Demo con el Mock y Windows

- [ ] 7.1 `scripts/demo_code_run.py` con `HARNESS_MOCK_RESPONSES`:
  1. «haz un hola mundo en python»;
  2. respuesta con un bloque `python`;
  3. `/run` en modo plano con el código;
  4. `Hola mundo` y código 0;
  5. el SHA-256 de `main.py` igual al de la propuesta;
  6. los controles negativos del corte (sin configuración, `bash`, bucle infinito, token en el entorno).
  - Oráculo: la última línea es `demo: PASS`. Recibo con el SHA.
- [ ] 7.2 Windows en el PC de pruebas (`powershell.exe` desde WSL): la batería del corte sin la marca `edge` y la demo.
  - En concreto: el nieto termina por el Job Object, `KILL_ON_JOB_CLOSE` al matar el harness y la decodificación de la salida.
  - Estado inicial: **NOT RUN**. Confirmación opcional, no puerta.

## 8. Copilot real (corte B, después del merge del corte A)

- [ ] 8.1 Sonda sin ejecutar nada, con 2–3 envíos del presupuesto y solo textos sintéticos:
  - qué etiqueta pone la página a un bloque de Python (texto exacto y si `code_language` está medido en `ui.json`);
  - si un bloque de 100 líneas llega con los mismos bytes (SHA-256 de lo esperado frente a lo leído), con sangría y líneas en blanco.
  - Estado inicial: BLOCKED hasta el merge del corte A.
- [ ] 8.2 «Hola mundo» de punta a punta con Copilot real en macOS, en la pantalla completa y con el botón. Wilson aporta solo las cifras: envíos, tiempos, bytes y código de salida.
  - Estado inicial: BLOCKED por 8.1.

## 9. Demo del corte

- [ ] 9.1 Demo del Corte 11 (corte A). Wilson reproduce en `main.py chat` con el Mock, en la pantalla completa:
  1. «haz un hola mundo en python»;
  2. `/run`;
  3. lee la caja (orden, entorno, aviso) y pulsa Approve;
  4. ve `Hola mundo`, el código 0 y el fichero en su carpeta;
  5. repite `/run` y comprueba que pide otra aprobación;
  6. rechaza y comprueba que no se crea nada.

  Con el SHA de la rama. Evidencia: el log de `scripts/demo_code_run.py` con `demo: PASS` y una captura de texto de la terminal de la caja y de la salida. Estado: **NOT RUN**.

## Workflow follow-up

- Archivar el change cuando 9.1 esté en PASS y Wilson apruebe el merge.
- Cortes C–G: un change o un delta por corte, cada uno con su propia decisión del dueño.

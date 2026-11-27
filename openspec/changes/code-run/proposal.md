# Proposal

## Why

Wilson escribió en la conversación «haz un hola mundo en python» y luego «haz el programa y córrelo». Copilot Web (una página de chat sin llamadas a herramientas) respondió con **un** bloque de código y **afirmó haberlo ejecutado**; el harness ejecutó **0** procesos y escribió **0** ficheros (relato de Wilson del 2026-11-27; con Copilot Web no existe otro camino: `harness/` no tiene hoy ninguna vía que lleve un bloque de una respuesta a un proceso, comprobado con el grep de la tarea 1.1). La única forma de que el código «corra» es que el harness lo guarde y lo ejecute. Wilson decidió el 2026-11-27 la forma: **guardar y ejecutar con aprobación**. El harness muestra el código exacto y la orden exacta, Wilson aprueba con el botón ligado al hash exacto, el fichero se guarda en una carpeta de trabajo aparte y se ejecuta con límite de tiempo. La salida se le muestra a él y, más adelante y como paso aparte, puede volver al modelo para que corrija.

Es la capacidad de más riesgo del proyecto. Por primera vez, texto ajeno (escrito por un modelo al que se puede dirigir con una inyección desde un documento, una nota o un resultado de herramienta) se convierte en un proceso que corre con la cuenta de la persona. El estudio de code mode (`docs/estudios/2026-11-27-code-mode.md`, §4.1, opción C') descartó «Python en subproceso sin sandbox» por dar «autoridad ambiente», y este change lo hace a propósito. La única puerta fuerte es la persona. Este change dice qué limita el daño además de esa puerta y qué no limita nada.

## What Changes

- **Nuevo comando de conversación `/run [n]`** (pantalla completa y modo plano). Toma el bloque de código número `n` de la **última respuesta completa** de la sesión actual, que el harness guarda en memoria. Solo valen los bloques cuya etiqueta de lenguaje está en la tabla cerrada; en el primer corte, solo `python`/`py`. El harness **nunca** ejecuta nada sin que la persona escriba `/run`.
- **La orden no la escribe el modelo.** Sale de una tabla cerrada por lenguaje: `python` → `[<intérprete del harness>, "-I", "-S", "-X", "utf8", "main.py"]`. El nombre del fichero también lo fija la tabla. Del modelo solo sale el contenido del fichero.
- **Propuesta y aprobación propias** (formato `ai-harness/code-run/1`, dominio de hash propio). El hash cubre la ruta del fichero, su SHA-256 y sus bytes, el argv exacto, la carpeta de trabajo, el entorno exacto que recibirá el proceso, los límites y la postura de red. La caja de aprobación existente lo muestra entero, con un aviso fijo del harness: «corre con tu usuario: puede leer y cambiar tus ficheros y usar la red». «Approve» solo se habilita cuando el final ya se ha mostrado, y la propuesta nunca se pliega. Una aprobación vale para una ejecución: caduca y se usa una sola vez.
- **Desactivado por defecto.** Sin un fichero local `HARNESS_CODE_RUN_CONFIG` (fuera del repo, con las mismas reglas de permisos que la lista MCP), `/run` responde que está desactivado y no crea nada. Un repo clonado no lo puede aportar.
- **Carpeta de trabajo por ejecución**, `<work_root>/<sesión>/<ejecución>/`. `work_root` lo declara la persona. Se rechaza si está dentro del repo, del directorio de datos o del vault, o si los contiene. Las carpetas se crean solo para el dueño y en exclusiva, y el fichero también. Lo creado se conserva y el harness no borra nada.
- **Ejecución acotada:** sin shell, con entorno depurado (las variables básicas de la lista MCP, sin tokens ni proxies), stdin cerrado, plazo de reloj (10 s por defecto, 120 s como máximo), salida acotada por flujo con marca visible de truncado, terminación del árbol de procesos (grupo de procesos en POSIX, Job Object en Windows, ambos mediante las utilidades del SDK de MCP que ya se usan) y código de salida registrado.
- **Salida como texto ajeno.** Se sanea, se redactan las credenciales, se muestra en un bloque plegable marcado como ajeno y **no se guarda** en SQLite ni en disco. **Nada vuelve al modelo** en el primer corte.
- **Auditoría y estado** en una migración nueva (`008_code_runs.sql`), sin contenido: identificadores, hashes, tamaños, estado, código de salida, duración y motivo de la parada. Una ejecución interrumpida porque el harness murió queda `uncertain` y nunca se repite sola.
- **Fila nueva de la matriz SEC: SEC-16, «código del modelo ejecutado»**, propuesta como decisión abierta. Exige editar `scripts/check_sec_matrix.py` y `docs/security/sec-states.json`.

## Qué NO entra en el alcance

Lo que un lector daría por supuesto y no está:

- **No hay sandbox.** El programa aprobado puede leer y borrar los ficheros de la persona, abrir conexiones de red, lanzar otros procesos y quedarse vivo si sale de su grupo (`setsid`, un demonio). El harness no lo encierra y no dice que lo encierre: ni `sandbox-exec`, ni Job Objects como restricción, ni AppContainer, ni contenedores, ni WASM en este change. La red **no** se bloquea.
- No se ejecutan órdenes escritas por el modelo, de shell ni de ningún otro tipo. Tampoco `pip install`, argumentos del modelo, entrada por stdin, programas interactivos o con ventana, ni servidores que se quedan escuchando.
- No hay lenguajes compilados, ni varios ficheros, ni más lenguajes que Python, ni un intérprete distinto del del harness, en el primer corte.
- No se envía la salida al modelo ni hay bucle de corrección automático. Una corrección es otra respuesta del modelo, otro `/run` y otra aprobación.
- No hay paso `run` en un Skill (SEC-14 no cambia), ni ejecución desde `skill`, `ask` o la CLI, ni ejecución disparada por el texto del modelo. El plan JSON de code mode es otra cosa y no se toca.
- No se limita la memoria ni la CPU: no hay forma portable desde la biblioteca estándar.
- No se prueba con la página real de Copilot en el primer corte. Antes hace falta la sonda de la etiqueta de lenguaje (tarea 8.1).

## Corte, riesgo, SEC y plataformas

- **Corte:** **11 · Ejecución de código aprobada** (nuevo; hay que añadirlo a `docs/plan/2026-11-24-ai-harness-cortes.md` con la aprobación de Wilson, tarea 1.3). Es una forma del «Experimento de agente» (punto 4 del orden del Corte 9) Las cuatro ramas que el estudio de code mode puso como condición previa ya están en `develop` (comprobado el 2026-11-27 con `git log origin/develop`: `prompt-economy` en `57c413d`, la guarda de SQL en `f4437b1`, `collapsible-blocks` en `1611064` y `approval-buttons` antes). `sqlmodel-persistence` sigue abierto y decide la forma de las tablas nuevas (design D12).
- **Riesgo: N2.** Ejecuta código ajeno con la cuenta de la persona.
- **SEC que cubre:** 01 (credenciales en la salida y en la auditoría), 03 (inyección: el texto del modelo no elige la orden, el fichero ni la carpeta, y no aprueba), 04 (traversal y enlaces en la carpeta de trabajo), 07 (ejecución interrumpida → `uncertain`, sin repetir), 08 (reinicio), 12 (aprobación ligada al hash exacto, de un solo uso y con caducidad), 15 (plazo y tope de salida) y la nueva **16** (si Wilson la aprueba; si no, una ampliación de 14).
- **Plataformas:** la puerta es macOS. En Windows el mismo código queda **NOT RUN** hasta ejecutarlo en el PC de pruebas de Wilson. Allí se comprueban en concreto la terminación del árbol por Job Object, el intérprete del entorno virtual, la decodificación de la salida y la herencia de ACL de la carpeta de trabajo.

## Capabilities

### New Capabilities
- `code-execution`: qué bloque de una respuesta del modelo se puede proponer para ejecutar, cómo el harness fija el fichero, la orden, la carpeta y el entorno, qué se aprueba y se hashea, cómo se ejecuta con límites, cómo se muestra la salida y qué se registra. Desactivada salvo configuración local.

### Modified Capabilities
Ninguna. Grep del 2026-11-27 sobre `openspec/specs/` (`grep -rn -i "ejecut\|subproceso\|proceso\|bloque de código"`): ningún requisito vigente trata de ejecutar código o procesos. Los únicos aciertos son «el usuario ejecuta `<comando>`» en escenarios de `memory-*` y `llm-provider`. `human-approval`, `interactive-shell` y `secret-redaction` (deltas de `mcp-gateway`) viven en changes sin archivar. Este change **reutiliza** su conducta (caja de aprobación, botones, redacción) sin cambiar sus requisitos. Lo nuevo va en `code-execution`.

## Impact

- **Código nuevo (en la implementación, no en esta propuesta):** `harness/code_run/` (tabla de lenguajes, extracción del bloque, propuesta, carpeta de trabajo, ejecución acotada, configuración), `/run` en `harness/shell/parser.py` y `conversation.py`, y la migración `harness/storage/migrations/008_code_runs.sql`.
- **Código que se mueve:** la terminación del árbol (`_end_tree` y la creación del proceso con las utilidades del SDK) pasa de `harness/mcp/client.py` a un módulo compartido. `tests/security/test_mcp_structure.py` y un test estructural nuevo fijan los dos únicos sitios que pueden crear un proceso.
- **Dependencias:** ninguna nueva. Biblioteca estándar, el SDK `mcp==2.3.0` que ya está y sus funciones privadas, lo que aumenta la deuda conocida 5.
- **Documentación:** `SECURITY.md` (sección nueva «Ejecución de código»), `docs/security/sec-matrix.md` (SEC-16), `docs/security/known-debt.md` (sin sandbox, red sin bloquear, proceso huérfano si muere el harness en POSIX), `docs/runbook/code-run.md` y el plan por cortes.
- **Sin cambios:** los Skills, la política MCP, el proveedor de Copilot y la vista que hoy tiene la caja de aprobación de los Skills.

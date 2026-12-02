# Deuda conocida

Lo que el harness no hace, no prueba o hace de forma más débil de lo que un lector supondría, con la decisión tomada o pendiente. Escrita el 2026-11-25 sobre `develop` = `ee550b6` (`v0.2.0`) y actualizada el 2026-11-27 tras mergear `develop` (`57c413d` y después `1b460ea`, con los botones de aprobación y la guarda de SQL literal) y corregir los hallazgos de la revisión de seguridad de ese día. Complementa la [matriz SEC](sec-matrix.md); no repite el [`README.md`](../../README.md) ni [`SECURITY.md`](../../SECURITY.md).

Decisiones posibles: **aceptado** (se convive con ello, escrito), **arreglar** (en el change que se nombra), **pendiente de Wilson**, **aplazado (proyecto educativo)**. El dueño de todas las decisiones es Wilson.

## 1. La aprobación no prueba que haya una persona delante

- **Qué:** una aprobación se concede escribiendo en una terminal interactiva los 8 primeros caracteres del hash de la propuesta. Se registra el usuario local, que no es una autenticación.
- **Riesgo:** un programa que corre con tu misma cuenta y maneja una pseudoterminal puede leer la propuesta y escribir el código: puede aprobar en tu nombre, también la escritura de la nota en el vault. Desde `develop` = `1b460ea`, la caja de aprobación de la pantalla completa aprueba o rechaza con botones (la auditoría anota `means=button` o `means=code`); el código escrito sigue en texto plano y en la línea de órdenes. Un programa que maneja la terminal de la persona puede pulsar ese botón exactamente igual que podría escribir el código: un botón no añade ninguna prueba de que haya una persona. Además, el camino real de la terminal (`isatty()` e `input()`) no lo ejercita ningún test automático: los tests usan una terminal inyectada.
- **Decisión:** aceptado por Wilson el 2026-11-24 para el MVP. Un canal más fuerte (diálogo del sistema, segundo dispositivo) necesitaría un change propio.
- **Dueño:** Wilson.

## 2. El perfil dedicado de Edge guarda las cookies de sesión con una clave fija

- **Qué:** en macOS, Edge se lanza con opciones que hacen que las cookies del perfil dedicado se cifren con una clave fija en lugar de la del llavero del sistema (en `develop` desde el merge de `copilot-web-provider`).
- **Riesgo:** quien copie la carpeta del perfil (`HARNESS_DATA_DIR`) puede usar la sesión iniciada de Copilot sin la contraseña ni el MFA.
- **Decisión:** Wilson decidió el 2026-11-25 mantenerlo para no perder la sesión iniciada; se revisa cuando la sesión caduque. El texto que lo sostiene está en `SECURITY.md` («Perfil dedicado de Edge») y en el design de `copilot-web-provider`.
- **Dueño:** Wilson.

## 3. Windows: lo que no se ha ejecutado o solo en parte

- **Qué:**
  - En un PC personal con Windows, sobre `develop` = `57c413d` (2026-11-27): la batería sin tests de navegador dio 1592 pasados, 17 omitidos y 1 fallo por carga (`tests/integration/test_mcp_cli.py::test_a_tool_that_never_ends` venció su plazo y pasó 5 de 5 solo); todas las demos, `demo: PASS`. Los tests con marca `edge` **no se ejecutaron** (NOT RUN, falta de disco), así que Copilot Web, el lanzador de Edge y su sandbox no se han probado en Windows.
  - Segunda ejecución, sobre `develop` = `79cde60` (2026-11-27, Windows 11, con Edge): 5 fallos sin navegador y 1 con Edge.
    - Tres son del producto: `private_file` ante una carpeta (otro error que en POSIX), el armado de la caja de aprobación solo por reloj (unas teclas llegadas tras el plazo aprobaron en una máquina lenta) y el perfil de Edge en uso, que en Windows no se reconocía.
    - Dos son tests que no esperaban a la caja montada.
    - Las correcciones (`bugfix/windows-parity-2`) se sostienen en Windows en la tercera ejecución.
  - Tercera ejecución, sobre `develop` = `a9c51fe` (2026-11-27, Windows 11, con Edge y con `feature/hardening` mergeado): 2321 pasados y 3 fallos sin navegador; 188 pasados y 1 fallo con Edge. `sec-matrix: PASS` y las 10 demos en `demo: PASS`.
    - Uno es del producto: una recogida de `scripts/check_sec_matrix.py` fuera de plazo terminaba en `PermissionError` y dejaba su carpeta temporal, porque el lanzador de uv deja vivo unos milisegundos al intérprete real con el fichero abierto.
    - Uno es un test que contaba todos los hilos del proceso, y otro un test de plazo del plan con un servidor sintético lento en arrancar (lo corrige otra rama).
    - El de Edge (la página no estuvo lista a tiempo en la primera pregunta de un caso de `response-mode`) no se ha reproducido y su causa no está confirmada; el mensaje dice ahora qué mostraba la página y qué plazo cortó la espera.
    - Las correcciones de esta ronda están en `bugfix/windows-parity-3`: su ejecución en Windows está **NOT RUN**.
  - El defecto de `v0.2.0` con la clave de los HMAC MCP está corregido en `0.2.1`. Para recuperar una instalación de `0.2.0` afectada, con ningún proceso del harness en marcha se borra `keys/mcp-args.key` y el siguiente `mcp call` crea otra; los HMAC guardados antes no se pueden comparar con los nuevos.
  - Probado solo en macOS, porque en Windows esos tests se omiten por capacidad: el rechazo de enlaces simbólicos, el informe de carpetas ilegibles y las comprobaciones de permisos (`0600`/`0700`, dueño de la lista MCP). Las uniones de directorio no las crea ningún test. **En Windows los modos `0600`/`0700` no se usan y el harness no fija ni comprueba ACL** (clave HMAC, logs, lista MCP, directorio de datos, base de datos, bloqueos y `copilot/login.json`): lo creado hereda los permisos de la carpeta padre.
  - Confirmaciones opcionales en Windows sin hacer: `mcp-gateway` 5.3, `skill-engine` 7.6, `architecture-skills-llm` 6.6 y 7.11 (vault en OneDrive), `copilot-web-provider` 7.4.
- **Riesgo:** algo que pasa en macOS puede fallar en Windows, como ya pasó con la clave HMAC; y en Windows los ficheros privados del directorio de datos tienen los permisos que herede la carpeta.
- **Decisión:** aceptado: Windows es confirmación opcional, no puerta de un corte (`openspec/config.yaml`).
- **Dueño:** Wilson.

## 4. Condiciones de uso de Microsoft para el acceso automatizado

- **Qué:** el harness automatiza Copilot Web con un navegador. Las condiciones de uso de los servicios de Microsoft regulan el acceso automatizado.
- **Riesgo:** usar el harness contra un servicio real puede no estar permitido por esas condiciones o por la política de la organización.
- **Decisión:** aceptado: cumplir las condiciones del servicio es responsabilidad de quien usa el harness (lo dice el README). Este documento no las interpreta.
- **Dueño:** quien use el harness; para este repositorio, Wilson.

## 5. Dependencia de funciones privadas del SDK MCP fijado

- **Qué:** `harness/mcp/transport.py` y `harness/mcp/client.py` importan funciones privadas de `mcp==2.3.0` (`_create_platform_compatible_process`, `_terminate_process_tree`, `_close_pipe`, `_drain_stdout`, `_get_executable_command`, `_group_alive`). El design de `mcp-gateway` dice que solo las usa `transport.py`; no es así, y ningún test fija esa lista.
- **Riesgo:** una versión nueva del SDK puede cambiarlas o quitarlas sin aviso, y lo que se rompería es justo el cierre del árbol de procesos y los plazos.
- **Decisión:** aceptado con la versión fijada con `==`; los tests de ciclo de vida (por ejemplo `tests/integration/test_mcp_review.py::test_a_grandchild_of_the_server_is_killed_too`) son el oráculo al subir de versión. Corregir la frase del design al archivar `mcp-gateway`: pendiente de Wilson.
- **Dueño:** Wilson.

## 6. Detección débil de decisiones duplicadas

- **Qué:** el identificador de una nota de decisión sale del proyecto y del título normalizado, y el título lo elige el modelo (`tests/integration/test_architecture_memory.py::test_the_same_title_again_is_a_duplicate_without_an_approval`).
- **Riesgo:** la misma decisión extraída otra vez con otras palabras se escribe como nota nueva; una decisión escrita a mano sin `decision_id` tampoco se detecta.
- **Decisión:** aceptado y documentado en el README («Deduplicación»).
- **Dueño:** Wilson.

## 7. Enterprise Architect en pausa

- **Qué:** `ea-read`, `ea-test-write` y `architecture-skills-ea` no se han empezado (solo la sonda escrita de `ea-read`).
- **Riesgo:** SEC-11 y la parte de COM de SEC-10 no tienen ninguna prueba.
- **Decisión:** pausado por Wilson el 2026-11-25 hasta tener EA instalado; se retoma con la tarea 1.2 de `ea-read`.
- **Dueño:** Wilson.

## 8. Cerrado: el stderr de los servidores MCP se guarda redactado

- **Qué:** `HARNESS_DATA_DIR/logs/mcp/<servidor>.stderr.log` guardaba el stderr tal cual. Desde la revisión de `mcp-gateway` del 2026-11-25 (en `develop`) se guarda línea a línea con las credenciales de formato conocido redactadas, y desde el 2026-11-27 se quitan antes las secuencias de escape de la terminal, que dejaban en claro una credencial pegada a un color.
- **Riesgo que queda:** lo que la redacción del stderr no cubre (`SECURITY.md`): formatos desconocidos, una credencial con un carácter invisible dentro, una cadena hecha a mano de credenciales pegadas, una clave de más de 32 KiB.
- **Decisión:** redactar al guardar (hecho). Se lista para que nadie lo reabra.
- **Dueño:** Wilson.

## 9. Un proceso que escapa del grupo o del Job Object sobrevive

- **Qué:** un proceso que un servidor MCP lance en otra sesión (`setsid`) o fuera del Job Object no se termina, y la auditoría dice `server_stopped = 1` (`tests/integration/test_mcp_review.py::test_a_grandchild_in_its_own_session_escapes_as_documented`).
- **Riesgo:** un servidor de terceros puede dejar procesos vivos sin que el harness lo vea.
- **Decisión:** aceptado y documentado en `SECURITY.md`; añade a la lista solo servidores en los que confíes.
- **Dueño:** Wilson.

## 10. Medición sobre el vault real sin hacer

- **Qué:** el rendimiento y los saltos de la lectura de memoria no se han medido sobre el vault real de Wilson (follow-up de `project-memory`, NOT RUN).
- **Riesgo:** con archivos a petición (OneDrive, iCloud), leer todas las notas puede descargar el vault entero; no está medido.
- **Decisión:** pendiente de Wilson (medir, o cerrarlo como no aplicable a un proyecto que solo usa prompts sintéticos).
- **Dueño:** Wilson.

## 11. Cerrado: argumentos MCP con HMAC y clave local

- **Qué:** los argumentos de cada llamada MCP se guardaban como SHA-256 sin sal; desde `mcp-gateway` 6.11 son un HMAC con una clave local aleatoria.
- **Decisión:** hecho. Se lista para que nadie lo reabra.
- **Dueño:** Wilson.

## 12. Revisión de seguridad del 2026-11-27: hallazgos y estado

Una revisión de seguridad de `develop` (sobre `5af28ed`, con datos sintéticos y el Mock) encontró 7 hallazgos de severidad baja y 2 pendientes de validar; ninguno permite saltarse la aprobación por hash, ejecutar código ni escribir fuera del vault o del directorio de datos. Cada uno se volvió a comprobar sobre el árbol con `develop` mergeado y se corrigió en `feature/hardening` (tareas 5.1–5.9 de `openspec/changes/hardening/tasks.md`, con el test que lo vio fallar antes de corregirlo):

| Hallazgo (en términos generales) | Estado |
|---|---|
| F-01 · Los tokens de GitLab del formato actual, más largo, no se redactaban. | Corregido. Límite: un cuerpo de más de 300 caracteres no se reconoce. |
| F-02 · En el log de stderr MCP, una credencial pegada a una secuencia de escape no se redactaba. | Corregido: las secuencias se quitan antes de redactar. |
| F-03 · `ask` e `history` imprimían el texto del proveedor sin limpiar las secuencias de la terminal. | Corregido, con la misma limpieza que la conversación. |
| F-04 · El aviso de aprobación de `skill run`/`skill resume` no marcaba como ajeno el contenido del modelo, que podía dibujar un final de aviso falso. | Corregido: cada fila del contenido lleva `| ` o `|+`; lo aprobado y su hash no cambian. |
| F-05 · El tope de la respuesta de Copilot solo existía en el JavaScript de la página. | Corregido: se aplica también en Python y lo cortado se avisa. |
| F-06 · `scripts/verify.sh` reescribía un `uv.lock` desfasado antes de comprobarlo. | Corregido: el lock se comprueba primero, `UV_LOCKED=1` impide reescribirlo y la puerta falla si el árbol cambia. |
| F-07 · `memory maintain --dry-run` crecía de forma superlineal con el vault. | Corregido en parte (enlaces lineales, una búsqueda por nombre) y acotado (100 000 pares por pasada, con aviso): ver el punto 13. |
| F-08 (pendiente de validar) · El directorio de datos, la base, los bloqueos y `copilot/login.json` se creaban legibles por otros. | Confirmado el modo (0755/0644 con umask 022 en macOS); no se comprobó si otra cuenta de la máquina llega a la carpeta. Corregido: se crean solo para su dueño. Lo que ya existía conserva sus permisos; en Windows los modos no se usan (punto 3). |
| F-09 (pendiente de validar) · Un emoji con selector de presentación se contaba más estrecho de lo que se dibuja, y una fila ajena podía empezar sin marca en `chat --plain`. | Confirmado con la medida de anchura de Rich; no observado en emuladores reales. Corregido: el selector cuenta una columna. |

- **Dueño:** Wilson.

## 13. Trabajo cuadrático que queda acotado, no eliminado

- **Qué:** `memory maintain --dry-run` compara cada par de notas de `Memoria-CC/` para proponer duplicados: es cuadrático por naturaleza. Desde el 2026-11-27 cada pasada se para a los 100 000 pares (unas 450 notas curadas; unos 2,5 s en la Mac), lo que encontró se mantiene y un aviso por stderr dice que el informe está incompleto. La búsqueda de encabezados de un paso `validate` usa una expresión regular con retroceso cuadrático en el peor caso (segundos con 16 KiB de entrada hostil; mucho más cerca del límite de tamaño), retiene el GIL y no tiene plazo por paso.
- **Riesgo:** un vault muy grande da un informe de duplicados incompleto (avisado); una salida del modelo hostil puede tener ocupado un paso `validate` mucho tiempo, hasta que la persona lo interrumpe.
- **Decisión:** el primero, aceptado con el tope y el aviso. El segundo, pendiente de Wilson (reescribir la búsqueda sin retroceso y dar un plazo al paso, en un change propio).
- **Dueño:** Wilson.

## 14. Endurecimiento señalado por la revisión del 2026-11-27, sin camino de ataque demostrado

- **Qué:** la allowlist de URL compara solo el nombre del host (no el esquema ni el puerto); algunas opciones predeterminadas de Playwright siguen activas y conviene revisarlas; el cuerpo de una nota puede imitar la cabecera de nota del contexto de memoria; el listado de decisiones aplica su tope antes de filtrar y la deduplicación por hash de origen no se vuelve a comprobar bajo el bloqueo; una carrera en la recuperación puede pasar a `uncertain` una sesión ya cerrada; el guard de seguridad pública tiene huecos (ficheros en UTF-16, nombres de fichero de credenciales, cambios de tipo, y el hook es opcional); no hay una edad mínima para las dependencias nuevas; y varias asperezas menores (el entorno completo del proceso de sesión MCP, un doble Enter rápido en la pantalla completa, Ctrl+C durante la espera de un efecto ocupado).
- **Riesgo:** cada uno debilita un control sin un camino de ataque demostrado en el modelo de amenaza del proyecto (una sola persona, su propia cuenta).
- **Decisión:** pendiente de Wilson: cada uno, si se aborda, en un change propio.
- **Dueño:** Wilson.

## 15. Un motivo del proveedor anterior al envío se pierde si el plazo vence mientras Edge se cierra

- **Qué:**
  - Condición exacta: el proveedor de Copilot Web lanza, antes de enviar nada, `AuthenticationRequired` (`_sign_in_needed`: la página pide iniciar sesión) o el `ProviderError` de la página de invitado. Al salir, ese error atraviesa el cierre de Edge (`close_owned`), y el cierre dura más que lo que queda hasta el plazo de la pregunta, que es la reserva de `min(SHUTDOWN_S, 25 %)` de `HARNESS_REQUEST_TIMEOUT_S`, 2 s con 8 s.
  - El plazo del servicio vence durante el cierre, y la pregunta termina en `timeout` con «the deadline expired before the prompt was sent» en vez de su motivo. Un `AuthenticationRequired` debería terminar en `authentication_required`, con la sesión en ese estado y el consejo de `copilot login`.
  - Solo el «not ready in time» (`ProviderTimeout`) viaja con la cancelación desde `bugfix/windows-parity-3` (`copilot-web-provider` 10.3).
- **Riesgo:** no se envía nada y no se reintenta solo, así que no hay duplicado ni pérdida de datos. La persona ve un plazo genérico en vez de «inicia sesión» o «la dirección es la página de invitado», y la sesión no queda marcada como `authentication_required`.
- **Decisión:** pendiente de Wilson; fuera del alcance de la ronda de paridad con Windows, que solo cubre el motivo de `timeout`. El arreglo natural es llevar cualquier motivo previo al envío con la cancelación y que el servicio lo clasifique por su tipo.
- **Dueño:** Wilson.

## 16. Carpeta de trabajo: la carrera que queda abierta y Windows sin ejecutar (rama `feature/workspace-tools`)

- **Qué:**
  - **La carrera.** Entre el paseo componente a componente y la apertura de un fichero de la carpeta de trabajo, otro proceso con la cuenta de la persona puede cambiar una carpeta intermedia por un enlace. El harness detecta:
    - el cambio del fichero mismo: la identidad sobre el descriptor, `O_NOFOLLOW` y la nueva resolución dentro de la carpeta;
    - el de la carpeta raíz: su identidad se comprueba al principio de cada llamada (no durante ella).

    Pero no puede cerrar la ventana de las carpetas intermedias: `os.open` no admite `dir_fd` en Windows, así que no hay `openat` portable.
  - **Windows.** En Windows no se ha ejecutado nada de los tramos B1 y B2 (NOT RUN). Las uniones reales, `st_nlink` en NTFS, los nombres cortos 8.3, los flujos alternativos y las rutas largas se rechazan por regla y se prueban simulados en macOS.
  - **El plazo de una llamada (revisión de `d0a65d8`, hallazgo 5).** Una llamada de `/plan` o `/agent` espera como mucho `call_timeout_s` (10 s) y Ctrl+C o el plazo del plan la cortan, pero lo que se acota es la **espera**: un `read` o un `list` sobre un disco de red que no contesta queda bloqueado dentro del sistema en un hilo aparte, que no se puede cancelar, hasta que el sistema responde (después su resultado se descarta). `main.py workspace` y la elección de la carpeta (`--root`, `/workspace`, con su búsqueda de un segundo camino) no tienen plazo: sobre un disco así, se quedan esperando.
  - **El segundo camino a una carpeta protegida (hallazgo 1).** Se listan tres niveles de carpetas (la elegida, sus subcarpetas y las de estas); un segundo camino más profundo no se ve. Desde `bugfix/windows-parity-5` la búsqueda tiene tope de entradas y de tiempo, y al alcanzarlo **rechaza** la carpeta (`too_large_to_check`); antes paraba a las 2 000 carpetas y aceptaba sin decir nada. Desde `bugfix/workspace-root-bound` el tope es de 1 000 000 de entradas (antes 100 000, que rechazaba un `node_modules` de 1 200 paquetes de 90 entradas; ese se acepta ahora en 0,066 a 0,074 s en macOS, Apple M5) y sigue en 5 s. Una carpeta con más entradas en esos tres niveles se rechaza aunque sea un proyecto legítimo. El tope de tiempo depende de la carga de la máquina: en una máquina muy cargada, una carpeta grande puede rechazarse una vez y aceptarse la siguiente. Los puntos de montaje **dentro** de la carpeta se atraviesan sin aviso. Las rutas de red y de dispositivo de Windows (`\\?\GLOBALROOT\…`, `\\localhost\C$\…`) se rechazan por su forma; que no haya otra en Windows no se ha comprobado (NOT RUN).
  - **Lo que vuelve al proveedor (tramo B2; sin paso de consentimiento desde B2-12, decisión del dueño del 2026-11-28).** Dentro de `/agent`, un fichero hostil de la carpeta puede convencer al modelo de leer otro fichero normal de ella y de mandar su contenido en la vuelta siguiente, sin caja. Lo acotan las reglas fijas, el tope de 4 KiB por paso, que cada vuelta se muestra antes de salir y `/workspace send off`, pero no se impide.
- **Riesgo:**
  - un proceso local que ya tiene la cuenta de la persona podría hacer leer al harness un fichero de fuera de la carpeta. Ese proceso podría leerlo igualmente sin el harness;
  - con el envío encendido por defecto, el texto de un fichero normal de la carpeta puede llegar al proveedor sin que la persona lo pidiera expresamente;
  - una diferencia de conducta del sistema en Windows que la simulación no reproduzca.
- **Decisión:** aceptado. El atacante de este diseño es el contenido de la carpeta, no un proceso concurrente. Las órdenes para el PC de pruebas están en `docs/runbook/workspace-tools.md` («Windows») y en `openspec/changes/workspace-tools/tasks.md` 8.1 y 8.2.
- **Dueño:** Wilson.

## 17. La batería de Edge en Windows: temporales que se acumulan y un coste que se dobló

- **Qué** (medido por Wilson en Windows sobre `develop` = `1f8b275`, 2026-11-28; anotado en `bugfix/windows-parity-5`, sin arreglar):
  - Edge deja sus propias carpetas temporales (`edge_DO_*`, `msedge_*`, `Importer_*`) en el temporal del sistema y se acumulan entre ejecuciones: 317 carpetas, 0,26 GB;
  - la batería de Edge tardó en Windows el doble tras `tests/integration/test_copilot_turn_speed.py`: 3 781 s frente a 1 904 s, con un `basetemp` de 7,7 GB frente a 3,7 GB. No se ha medido qué tests se llevan el aumento.
- **Riesgo:** disco que se llena en el PC de pruebas y una batería de Edge que tarda más de una hora; ninguno toca la seguridad del producto.
- **Decisión:** pendiente de Wilson. Primero medir (`--durations` y el tamaño de cada carpeta de `basetemp`) antes de cambiar nada.
- **Dueño:** Wilson.

## 18. Escribir en la carpeta de trabajo: la ventana antes de publicar, sin cerrojo y Windows sin ejecutar (rama `feature/workspace-write`)

- **Qué:**
  - **La ventana.** Justo antes de publicar se comprueba otra vez la identidad de la carpeta y del fichero (y, en una edición, su SHA-256), pero entre esa comprobación y `os.link`/`os.replace` quedan milisegundos en los que otro proceso con la cuenta de la persona puede cambiar la carpeta por un enlace. Lo mismo que en la deuda 16: no hay `openat` portable.
  - **Sin cerrojo entre procesos.** Dos harness que escriban el mismo fichero se detectan por hash (`changed_since_prepare`), no se excluyen.
  - **Windows.** NOT RUN: `os.replace` sobre un fichero abierto por otro programa (`target_busy`), `os.link` en NTFS y FAT (en un sistema sin enlaces duros, `write` falla con `write_failed`), los bits de permiso y la copia previa con los permisos heredados.
  - **El contenido aprobado.** Lo que la persona aprueba puede ser ejecutado después por otra herramienta; el harness no lo examina más allá de credenciales e invisibles, y solo rechaza los ficheros que Python ejecuta por sí solo (`*.pth`, `sitecustomize.py`, `usercustomize.py`, `site-packages/`).
  - **`--read-sha256` es un bloqueo optimista.** En la CLI, citar el hash prueba que el fichero no cambió desde ese hash, no que la persona lo leyera.
  - **La copia previa de una escritura rechazada.** Se guarda antes de publicar, así que también existe para una publicación que luego se rechaza; `/undo` (`workspace-undo`) solo usa la de una fila `applied` (`tests/unit/test_workspace_undo.py::test_an_uncertain_last_write_is_not_undone`). La misma ventana de milisegundos vale para `/undo`, que publica por el mismo camino.
  - **Temporales de un proceso matado.** Si el harness muere entre crear el temporal y publicar, `.<nombre>.ai-harness-<hex>.tmp` queda en la carpeta y `list`/`read` lo muestran hasta la siguiente escritura de ese fichero, que lo borra si tiene más de 60 s.
- **Riesgo:** un proceso local con la cuenta de la persona podría hacer que el harness publique en otra carpeta durante esos milisegundos; ese proceso podría escribir ahí igualmente sin el harness.
- **Decisión:** aceptado, como la deuda 16: el atacante del diseño es el contenido de la carpeta y lo que propone el modelo, no un proceso concurrente. Las órdenes para el PC de pruebas están en `docs/runbook/workspace-tools.md` («Windows») y en `openspec/changes/workspace-write/tasks.md` 7.5.
- **Dueño:** Wilson.

## 19. Buscar en la carpeta de trabajo: el proceso que busca, la carrera del recorrido y Windows sin ejecutar (rama `feature/workspace-search`)

- **Qué:**
  - **El proceso que busca.** El patrón de `grep` corre en `sys.executable -I -S -c <fuente fija>`, que recibe por su entrada estándar las líneas ya leídas y devuelve números de línea. Tiene la cuenta de la persona: podría leer cualquier fichero si alguien cambiara el intérprete del entorno, que es tanto como cambiar el harness.
  - **Un hilo abandonado.** Si `/plan` o `/agent` dejan de esperar la llamada (Ctrl+C), el hilo sigue hasta los 5 s de la búsqueda y entonces mata el proceso; lo que encuentra se descarta.
  - **Un harness que muere de golpe (revisión de #55, hallazgo 1).** Si el harness sale con normalidad a mitad de una búsqueda, `atexit` mata el proceso. Si lo matan de golpe (`SIGKILL`, `TerminateProcess` en Windows, un fallo del intérprete), no corre nada suyo. Entonces el proceso termina solo: el temporizador de `faulthandler` (un hilo de C que no necesita el GIL) lo cierra a los 3 s de una búsqueda o a los 15 s de espera; y donde existe `resource` (macOS, Linux), el sistema lo mata pasados 15 s de procesador. Medido en macOS con `os._exit` del padre: vivo al cabo de 1 s, ya no a los 3,5 s. **Lo que queda en Windows:** hasta 3 s de un núcleo al 100 % tras una muerte de golpe, sin el segundo tope del sistema (`resource` no existe). Un *Job Object* que mate a los hijos con el padre lo cerraría, pero es código solo de Windows (`ctypes`) y queda fuera.
  - **La carrera del recorrido (revisión de #55, hallazgo 6), cerrada donde se puede.** Una carpeta que se cambia por un enlace (o por otra carpeta) entre su comprobación y su listado. Donde el sistema lista por descriptor (macOS, Linux), la carpeta se abre con `O_NOFOLLOW | O_DIRECTORY` y se lista ese descriptor tras comprobar que su identidad es la del recorrido: la carrera está cerrada. Donde no (Windows), se comprueba la identidad otra vez **después** de listar: un enlace que sigue allí se ve. Lo que queda abierto en Windows: un enlace o unión que se pone y se quita **dentro** del propio listado; entonces `glob` listaría **nombres** de fuera, nunca texto, porque cada fichero que `grep` abre pasa por `read_located`. Se salta con `changed`.
  - **El arranque del camino `path`.** `locate` recorre los componentes de `path` con `os.listdir`, como `read` y `list`: la misma ventana que la deuda 16, sin cambio aquí.
  - **Coincidencias que no se ven.** Una línea se cita cortada a 300 caracteres: una coincidencia más allá no se ve en la fila.
  - **Windows.** NOT RUN: el arranque de `sys.executable` desde el entorno de `uv` con solo `SYSTEMROOT` en su entorno, su muerte con `kill`, el temporizador de `faulthandler` y el listado sin descriptor.
- **Riesgo:** en Windows, un proceso local con la cuenta de la persona podría hacer que `glob` liste nombres de otra carpeta, si acierta a cambiar la carpeta dentro del listado; ese proceso ya podría leerlos sin el harness. Tras una muerte de golpe del harness, hasta 3 s de un núcleo (Windows) o lo que tarde el primer tope (macOS, Linux).
- **Decisión:** aceptado, como la deuda 16. Las órdenes para el PC de pruebas están en `docs/runbook/workspace-tools.md` («Windows»).
- **Dueño:** Wilson.

## 20. Ejecutar órdenes: sin sandbox, procesos que se escapan y Windows sin ejecutar (rama `feature/code-run`)

- **Qué:**
  - **Sin sandbox.** Una orden aprobada con `/run` corre con la cuenta de la persona: lee, cambia y borra sus ficheros, usa la red y lanza procesos. No hay `sandbox-exec`, AppContainer, contenedor ni WASM. **La red no se bloquea** y no se limita memoria ni CPU: no hay forma portable desde la biblioteca estándar.
  - **El código que la orden ejecuta.** Aprobar `python -m pytest`, `npm test` o `make` aprueba ejecutar los `conftest.py`, scripts y tests de la carpeta, que el modelo pudo escribir en la sesión (cada escritura pasó por su caja con el diff). La caja lo dice; el harness no lo examina.
  - **Procesos que se escapan.** Un proceso que llama a `setsid`, se demoniza (doble bifurcación) o se sale del Job Object sobrevive al fin del grupo (igual que la deuda 9); la línea del resultado dice «its process group was ended; a program that left the group is not tracked». Los shells y las elevaciones se rechazan **por nombre**, como comodidad: `python -c`, `perl -e`, `xargs`, `script`, `nice`, `caffeinate`, una copia de `sh` con otro nombre y, en Windows, `cscript`, `wscript`, `mshta` o `forfiles` pasan (revisión de #63, hallazgo 9).
  - **Credenciales en disco.** Con `HOME` en el entorno, la orden lee `~/.ssh`, `~/.aws`, `~/.npmrc`, `~/.netrc`, `~/.gitconfig` y el llavero de macOS (`security`). La lista blanca solo quita los tokens **del entorno**.
  - **Lo que lee el programa no se liga.** La aprobación liga el fichero del programa, no los que lee: `/run python t.py` ejecuta `t.py` tal como esté al arrancar. La caja lo avisa (`files:`), sin impedirlo. El aviso de rutas fuera de la carpeta (`paths:`) es aproximado.
  - **Una clave cortada entre cabeza y cola.** Solo la clave PEM cruza líneas en `redact`; se enmascara hasta su END o, con la clave abierta en la cabeza, las líneas base64 del principio de la cola. Un formato de varias líneas que `redact` no conoce no se trata.
  - **Grupo huérfano si el harness muere (POSIX).** Si el proceso del harness muere con una orden en marcha, nadie termina su grupo; la fila queda `running` y la recuperación la pasa a `uncertain` sin repetirla. En Windows el Job Object (`KILL_ON_JOB_CLOSE`) termina el árbol al cerrarse su handle.
  - **La identidad del programa en Windows.** Allí `st_ctime` es la hora de creación: una reescritura en el sitio que conserva tamaño y `mtime` no se ve antes de arrancar.
  - **La ventana antes de arrancar.** Entre la última comprobación de la identidad del programa y de la carpeta y el arranque quedan milisegundos en los que un proceso con la cuenta de la persona podría cambiar el fichero; como en las deudas 16 y 18, no hay `fexecve` portable.
  - **Funciones privadas del SDK** (`_create_platform_compatible_process`, `_close_pipe`, y `_end_tree` del supervisor): amplía la deuda 5.
  - **Sin «permitir siempre».** Cada ejecución pide su caja; el diseño seguro de una regla está en `openspec/changes/code-run/design.md` D10, sin implementar.
  - **El agente propone órdenes.** Un mensaje normal o `/agent` puede proponer `workspace.run`: cada una pide su caja, pero el texto que el modelo lee (un fichero, una salida anterior) puede convencerlo de proponer una orden dañina; la caja es la única barrera, como para los cambios. La salida vuelve al proveedor con las rutas absolutas como `<path>`, pero cualquier otro dato que imprima la orden (un nombre de usuario, un secreto que `redact` no conoce) sale con ella mientras `/workspace send` esté activo.
  - **Lo que el harness nunca lee, leído por una orden (segunda revisión de #63, ALTA-1).** Las reglas de lectura son del harness, no de la orden. El rechazo `denied_name_in_argv` de una orden del modelo que nombra `.env`, una clave o `.git` mira las palabras y la carpeta tal como se ven: un nombre armado al correr (`python -c "open('.e'+'nv')"`), una lectura recursiva (`grep -r`, `find -exec` sin nombre, `tar`, `cp -r`) o un homoglifo (una letra cirílica) pasan; un patrón que puede nombrar uno (`.en*`, `*`) se rechaza desde la tercera revisión. La retención de las líneas que parecen llevar credenciales es una heurística (tabla de `tests/credential_table.py`): una clave sin marcas de forma desconocida, un secreto corto sin nombre delante o una clave partida entre stdout y stderr salen; una línea inocente que lo parece (un hexadecimal de 32 caracteres, un `pin: 1234`) se retiene de más, sola: el resto de la salida vuelve. Las dos son de mejor esfuerzo: la caja es la barrera y dice «a command can read any file your account can».
  - **Formas que la retención no ve (revisión independiente de #65).** Desde esa revisión se quitan los colores y enlaces de terminal (`grep --color`, `pytest --color`) antes de mirar la línea, se mira el token de `Authorization: <esquema> <token>`, y se retienen las cookies (`Set-Cookie: sid=…`), `--password valor` con espacio, `mysql -pvalor`, un valor de solo letras tras un nombre de contraseña (`password: correcthorse`) y nombres como `DBPASS`, `PGPASS` o `CREDS`; `find -regex` que puede nombrar un fichero que el harness nunca lee se rechaza como un patrón. **Quedan sin tratar, documentados:** el valor en la línea siguiente a su nombre (YAML `password:` y debajo el valor, JSON con el valor partido), XML (`<password>…</password>`), las líneas de `.pgpass` (`host:puerto:base:usuario:clave`), un `-p` pegado a un programa que no es un cliente de MySQL (`sshpass -pclave`), una contraseña de una palabra que es también una de las palabras de estado (`Password: incorrect` pasa) y una expresión regular que solo nombra el fichero con una barra invertida (se parte como una ruta de Windows).
  - **El entorno por lista blanca rompe** un `uv sync`/`npm install` detrás de un proxy (los proxies no pasan), un registro privado con token en el entorno y un `.venv` activado por `VIRTUAL_ENV`.
  - **Windows.** NOT RUN: el fin del grupo por Job Object (plazo, Ctrl+C, tras salir), stderr por tubería con `create_windows_process` y el camino `FallbackProcess` del SDK, la búsqueda a mano con el `PATHEXT` fijado (simulada en macOS: `tests/unit/test_workspace_run_review.py`), el rechazo de `.bat`/`.cmd`, la semántica de `os.access(X_OK)`, la decodificación con CRLF y el test de pantalla completa de `/run`. Los tests con enlaces simbólicos se omiten donde la cuenta no puede crearlos.
- **Riesgo:** una orden aprobada sin leer la caja puede hacer cualquier cosa que la cuenta de la persona pueda hacer.
- **Decisión:** aceptado en el primer corte (decisiones por defecto del dueño, `openspec/changes/code-run/design.md`, revisables): la puerta es la caja por ejecución, que dice todo lo anterior.
- **Dueño:** Wilson.

## 21. Preferencias y arranque: lo que viaja en cada pregunta y una procedencia ligada a la clave local (rama `feature/memory-recall-a`)

- **Qué:**
  - **Se envía en cada pregunta.** La sección de preferencias (hasta 1500 bytes de líneas) y el arranque (hasta 4500 bytes) van en cada pregunta de la conversación y en la vuelta 1 de cada `/agent`, no una vez por sesión. Con Copilot, el texto se repite mientras la conversación del proveedor ya lo tiene, hasta que `prompt-economy` D4 sepa que la conversación sigue siendo la misma. `/recall off` lo quita todo.
  - **La procedencia es de este equipo.** Una nota es preferencia solo si sus bytes casan con una fila `applied` de `memory_notes` firmada con `keys/mcp-args.key`. Sin la clave, con otra base de datos o desde otro equipo que sincroniza el vault, la nota vale como dato, sin aviso de cambio.
  - **El nombre de la nota en la procedencia.** `request_context` guarda la ruta de la preferencia, cuyo nombre sale de la primera línea dictada (`feedback_<slug>-<id8>.md`); igual que hoy con el bloque del proyecto, no con HMAC.
  - **El modelo.** Que Copilot real aplique la preferencia está sin medir (runbook, «Preferencias y arranque», NOT RUN). Un texto del arranque puede seguir convenciendo al modelo, como cualquier nota del bloque del proyecto (SEC-03).
  - **Windows.** NOT RUN: HMAC sobre bytes con CRLF, rutas con `\` y nombres con acentos.
- **Riesgo:** bajo: el texto es tuyo o de tu vault y ya viajaba como dato del proyecto; ahora viaja también sin proyecto.
- **Decisión:** aceptado en el corte A (decisiones del dueño del 2026-11-29, `openspec/changes/memory-recall/design.md`).
- **Dueño:** Wilson.

## 22. El modelo lee el vault sin caja: exfiltración elegida por el modelo (rama `feature/memory-search`)

- **Qué:**
  - **Lectura y envío sin caja.** `memory.search` y `memory.read` corren por regla y lo que devuelven va al proveedor en la vuelta siguiente sin caja (design D11). Una nota inyectada puede pedir al modelo que lea `Memoria/personas.md` y la resuma: el modelo **elige qué** nota personal sale. Lo acotan el vault como única raíz, los topes (4 y 8 KiB por llamada), la línea al abrir, `/output whole` y `/recall off`.
  - **Credenciales de mejor esfuerzo.** Se retienen las líneas que parecen credenciales y se redactan las formas conocidas; una contraseña en prosa sale.
  - **Más instrucciones por pregunta.** Con vault, un mensaje sin carpeta de trabajo va al agente: unos 4,7 KB de reglas del plan y dos líneas de catálogo más por pregunta (`memory-search-ranking` les suma 320 bytes: los argumentos `synonyms` y `translation` y la frase que pide mandarlos en una sola búsqueda, con sus topes).
  - **Historia.** El plan que el modelo propone (con los términos y la ruta) queda en `messages`, como cualquier respuesta suya; el texto de la nota no se guarda.
  - **Carrera con el vault (sospechada, revisión independiente de #73).** Entre la comprobación de cada parte de la ruta y la apertura, otro proceso con acceso al vault puede cambiar una carpeta intermedia por un enlace: la apertura lo sigue y no se detecta. Lo que sí se comprueba sobre el fichero abierto: que es el mismo (dispositivo e inodo), regular y sin otro nombre (enlace duro). Cerrarlo pide abrir parte a parte sin seguir enlaces, que no es portable; el riesgo exige ya un proceso que escriba en tu vault.
  - **Tope del catálogo.** `memory.search` y `memory.read` cuentan en los 64 de un catálogo: con una lista MCP local que ya llegue al tope y un vault, el catálogo se pasa: `/plan` y `/agent` se rechazan sin enviar nada y un mensaje va como chat simple. `/recall off` las quita del catálogo.
  - **Windows.** NOT RUN: nombres con acentos en NTFS, enlaces y uniones dentro del vault.
- **Riesgo:** medio: el texto es de tu vault y va al mismo proveedor que ya recibe el bloque del proyecto, pero ahora sin que lo veas antes.
- **Decisión:** aceptado por el dueño (decisión 4 del 2026-11-29: «todo el vault de memoria, sabiendo que viaja a Copilot»; D11).
- **Dueño:** Wilson.

## 23. Carpeta de trabajo en Windows: un `node_modules` grande se acerca al plazo de la búsqueda (Windows run 14)

- **Qué:** la búsqueda de una segunda ruta de la carpeta (`MIRROR_SEARCH_SECONDS`, 5 s) recorre dos niveles. En Windows, 12 000 carpetas (3 000 paquetes de 3 carpetas) tardaron 3,1-4,0 s (run 14, 3 de 3); en macOS, 0,26-0,29 s. Extrapolado, un `node_modules` real de unas 15 000-19 000 carpetas en esos dos niveles pasaría de 5 s en Windows y la carpeta se rechazaría con `too_large_to_check`. El test (`tests/unit/test_workspace_root.py::test_a_project_with_a_large_node_modules_is_accepted_quickly`) exige el 40% del plazo en POSIX; en Windows exige que la carpeta se acepte (dentro del plazo) e imprime lo que tardó, sin un segundo límite que en una batería cargada solo sería frágil.
- **Riesgo:** bajo para la seguridad (el fallo es un rechazo, nunca una carpeta aceptada sin comprobar); molesto en un proyecto Node grande en Windows.
- **Decisión:** pendiente de Wilson: subir el plazo en Windows, recorrer menos, o aceptarlo.
- **Dueño:** Wilson.

## 24. Buscar en la segunda memoria: lo que la búsqueda por palabras no encuentra, su coste con vaults grandes y la búsqueda semántica pendiente (rama `feature/memory-search-ranking`)

- **Qué:**
  - **Paráfrasis y otro idioma.** `memory.search` ordena por BM25 con acentos y mayúsculas plegados, pero sigue buscando palabras: una pregunta dicha con otras palabras o en otro idioma no encuentra la nota si el modelo no manda sinónimos y traducción en `synonyms` y `translation`. Las instrucciones se lo piden; que Copilot real lo haga está sin medir. Tampoco hay raíces (`reintento` no encuentra `reintentos`). Y el chino o el japonés sin espacios es una sola «palabra» por frase: `東京` ya no encuentra `東京タワー` (la búsqueda vieja buscaba subcadenas); partirlo pediría un segmentador.
  - **Lo oculto en los topes del recorrido.** El recorrido elige antes de abrir nada las 2 000 capturas más recientes por nombre y como mucho 20 000 ficheros. Cualquier nota que el recorrido acepta y la búsqueda luego oculta (una captura de la sesión en curso, un nombre de secreto, un nombre de la lista cerrada de la carpeta de trabajo o una preferencia comprobada con `/recall prefs off`) ocupa una plaza: en un vault que llega al tope puede dejar fuera una nota visible más antigua (la cola lo dice). Ya pasaba antes de este change; contar solo lo visible obligaría a abrir capturas que el recorrido nunca abre. Fijado por tests (design D4 de `memory-search-ranking`).
  - **Coste por llamada.** Sin índice: cada búsqueda vuelve a leer y contar todas las notas que recorre (cifras medidas en `openspec/changes/memory-search-ranking/design.md`, «Coste»). **Disparador:** hacia 10 000 notas leídas por búsqueda, una caché FTS5 desechable en el directorio de datos (no en el vault); no se construye ahora.
  - **Búsqueda semántica (mejora futura, no hecha).** Opcional y apagada por defecto, fusionada con el orden por palabras: un modelo multilingüe pequeño en local (`paraphrase-multilingual-MiniLM-L12-v2`, ≈1 GB de RAM, o `jina-embeddings-v2-base-es`, ≈2,3 GB, el mejor en español e inglés) con onnxruntime y numpy, sin base de datos vectorial (ChromaDB fue lo peor medido y no aporta con unos miles de notas). Por qué no ahora: primero las palabras; en el estudio, sobre un vault **sintético** y en **una sola máquina**, recall@5: actual 20 %, BM25 62 %, MiniLM 74 %, MiniLM fusionado con palabras 84 %, jina 90 %. **Disparador:** tras este change, 30 o más preguntas reales de la persona con recall@5 por debajo de ≈75 %, o más de ≈1 de cada 4 búsquedas que necesitan otra vuelta. **Condiciones:** el índice es una caché desechable en el directorio de datos, nunca en el vault sincronizado; se construye solo con notas que acepta el lector confinado y con las líneas de credenciales retenidas antes; cada resultado se vuelve a leer por el lector confinado; con `/recall off` no se consulta; el texto de una nota nunca va a un servicio de embeddings externo; el modelo se descarga una sola vez.
  - **El detector de líneas con credenciales** (segunda revisión de #81): (a) no tiene tabla de letras parecidas: una línea con la palabra clave en una forma que NFKC pliega y letras cirílicas en otra parte de su estructura pasa (una combinación artificial); (b) una fila de tabla Markdown `| contraseña | <valor> |` o `| password | … |` no se retiene (ya pasaba antes, también en develop, y es plausible en un vault): para su propio change del detector; (c) mirar la línea plegada sube la constante en texto que no es ASCII hasta ≈3,7× (1,29 s frente a 0,35 s con una línea de 1 MiB), sigue lineal.
  - **Windows.** NOT RUN: el plegado de acentos es el mismo código, sin ramas.
- **Riesgo:** bajo: es calidad de la búsqueda, no confinamiento; lo que no se encuentra no sale.
- **Decisión:** aceptado; la semántica, aplazada con su disparador (decisión del dueño del 2026-12-01).
- **Dueño:** Wilson.

## 25. Linux: la identidad `(st_dev, st_ino)` no distingue un fichero borrado y vuelto a crear (encontrado por el primer run de CI en Linux, 2026-12-02)

- **Qué:** la carpeta de trabajo y la memoria comparan la identidad `(st_dev, st_ino)` de un fichero o una carpeta entre la comprobación y la apertura o la publicación, para rechazar algo cambiado entre medias. Los sistemas de ficheros que reutilizan enseguida el número de inodo de lo borrado (ext4 en Linux; APFS y NTFS no lo hacen así) dan a un fichero o carpeta borrado y vuelto a crear la misma identidad que al original, y la comparación no lo ve. En esos sistemas la protección «cambiado entre la comprobación y el uso» es más débil que en macOS y Windows. Dos tests que simulaban el cambio borrando y volviendo a crear ahora apartan el original con un rename (`tests/security/test_workspace_confinement.py::test_a_file_replaced_by_another_between_the_walk_and_the_open`, `tests/unit/test_workspace_write.py::test_a_file_replaced_by_a_copy_since_it_was_read_is_not_edited`), así que en Linux ya no ejercitan el borrar y volver a crear.
- **Riesgo:** necesita un proceso local con tu misma cuenta que gane una carrera en el mismo sistema de ficheros; el resto del confinamiento sigue igual (forma de la ruta, recorrido sin enlaces, nombres prohibidos). Una edición conserva además la defensa por el hash del contenido leído (`changed_since_read`).
- **Decisión:** pendiente de Wilson. Las clases de arreglo: resolver la ruta componente a componente con descriptores de carpeta y sin seguir enlaces, o añadir a la identidad una marca de cambio (`st_ctime_ns`) además de `st_dev` y `st_ino`.
- **Dueño:** Wilson.

## 26. Envenenamiento persistente por lo curado (rama `feature/memory-curator-d2`)

- **Qué:**
  - **Un fragmento envenenado sobrevive a su sesión.** El resumen de una sesión cerrada (`memory-curator`, corte D2) copia, limpios con las reglas de hoy, lo que pidió la persona y fragmentos de las respuestas del modelo. Si Copilot obedeció una inyección de un fichero que leyó, ese fragmento queda en el resumen; si el modelo lo busca o lo lee más adelante con `memory.search` o `memory.read`, llega al proveedor (etiquetado `resumen`, dentro del bloque de resultados con nonce y el aviso de datos) y el modelo puede volver a obedecerlo. Lo que pueda hacer sigue pasando por su caja (`write`, `edit`, `run`); **lo que no**: las lecturas sin caja (`workspace.read`, `memory.read`) y su envío al proveedor, ya aceptado en la entrada 22. Con la misma puntuación, un resumen sale antes que una captura (peso de capa), así que un fragmento así se ve antes que su captura.
  - **Nada de esto se carga solo** (comprobado por `tests/security/test_memory_curation_attacks.py`): un resumen no va en el bloque del proyecto, ni en las preferencias, ni en el bloque de inicio, y nunca es una preferencia.
  - **Un secreto en prosa** que llegó a una captura llega también a su resumen: el detector de líneas es de mejor esfuerzo (entrada 22).
  - **Retirar.** En el corte D2 un resumen se quita a mano en Obsidian; `/forget` con caja llega en el corte D5, y la rotación de capturas en el D3.
  - **Windows.** Sin ejecución manual para este corte (la CI corre las pruebas en windows-latest): el código es el mismo (sin llamadas solo POSIX; enlaces duros y `fstat` como la captura), y las mismas pruebas con enlaces y uniones de la captura valen aquí.
- **Riesgo:** medio: el texto es de tus propias sesiones y va al mismo proveedor, pero un fragmento envenenado deja de ser de una sola sesión.
- **Decisión:** aceptado por el dueño (decisión 1 del 2026-12-01: la curación es automática; design D9 de `memory-curator`). `HARNESS_MEMORY_CURATE=off` solo para los resúmenes **nuevos**: los ya escritos siguen en el vault y siguen saliendo por `memory.search` y `memory.read`. Lo que se puede hacer hoy con uno sospechoso: borrarlo a mano en Obsidian (la línea `memory: curated …` de la conversación da su ruta) y, en la sesión en curso, `/recall off` para que el modelo no busque en la memoria; `/forget` con caja llega en el corte D5 (revisión de #86).
- **Dueño:** Wilson.

## Fuera del alcance: aplazado (proyecto educativo)

Decidido por Wilson el 2026-11-25: el proyecto sirve para aprender a construir un harness, no para producción. Se aplaza lo que solo sirve para operar en producción:

- **Copia y restauración de `HARNESS_DATA_DIR`.** Los datos de un piloto con prompts sintéticos se regeneran. Lo que hay en el directorio (base SQLite, bloqueos, clave HMAC, logs de stderr MCP, el perfil de Edge y `copilot/`) no se copia fuera de la máquina.
- **Retención y purga de filas de SQLite.** La base crece sin límite.
- **Rotación de logs.** Solo existe la de una generación (`.1`) de los logs de stderr MCP, que ningún test comprueba.

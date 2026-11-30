# Seguridad

Este repositorio es **público**. El código está pensado para trabajar con sistemas corporativos, pero nada de esos sistemas vive aquí.

## Qué no entra nunca

- Secretos: contraseñas, tokens, claves, cadenas de conexión, cookies o estado de sesión del navegador.
- Datos reales: prompts o respuestas de Copilot, notas del vault de trabajo, modelos de Enterprise Architect (`.qea`, `.eap`, `.eapx`, `.feap`), bases SQLite, logs.
- Lo que identifica a una organización: nombres de empresa, clientes o sistemas, URL de tenant, GUID de modelos reales, correos, rutas personales, direcciones IP.
- Evidencia capturada sobre sistemas reales: capturas de pantalla, trazas, HAR o vídeos de Playwright.

Las pruebas y los ejemplos usan solo datos sintéticos. Lo que se mide sobre un sistema real (selectores, URL, identificadores) se guarda fuera del repo, en `HARNESS_DATA_DIR`.

## Cómo se comprueba

`scripts/check_public_safety.py` rechaza ficheros prohibidos, patrones de secretos, rutas personales, correos, IP y los términos de una lista local. Se ejecuta en tres sitios:

1. **Antes de cada commit**, con el hook de `.githooks/`. Se activa una vez por clon:

   ```sh
   git config core.hooksPath .githooks
   ```

2. **En `scripts/verify.sh`**, que es la puerta antes de un merge.
3. **En GitHub**, con secret scanning y push protection activados en el repositorio.

### Lista local de términos

Los nombres de empresa, clientes y sistemas no se pueden escribir en un repo público ni siquiera para prohibirlos. Van en un fichero **fuera del repo**, un término por línea:

```
~/.config/ai-harness/public-denylist.txt
```

Cada término se compara como palabra completa y sin distinguir mayúsculas. Si un nombre es además una palabra corriente, se escribe con el prefijo `cs:` y la mayúscula exacta (`cs:Nombre`): así solo coincide escrito de esa forma y no marca la palabra en minúscula.

La ruta se puede cambiar con `HARNESS_PUBLIC_DENYLIST`. Si el fichero no existe, el guard lo avisa en cada ejecución: sin él, esos nombres no se están comprobando.

### Excepciones

Una línea revisada a propósito lleva el marcador `public-safety: allow`. Cada uso se justifica en el PR.

## Límites

El guard reconoce formatos conocidos; no detecta un secreto con forma desconocida ni un dato sensible escrito en prosa. No sustituye a leer el diff antes de publicar.

## Aprobaciones de Skills

Una aprobación se concede solo en una terminal interactiva, escribiendo los 8 primeros caracteres del hash de la propuesta o, en la pantalla completa de `chat`, pulsando «Approve» en su caja (desde el 2026-11-27). Se registra el usuario local del sistema operativo que la concedió, y cómo se concedió (`means=code` o `means=button` en la auditoría). **Esa identidad no es una autenticación.**

Se garantiza:

- El código se deriva del contenido exacto que se muestra (y de su destino, la ejecución, el paso y el Skill). Lo mostrado, lo hasheado y lo aplicado son los mismos bytes: sin caracteres de control ni de formato, con los demás invisibles escritos como `<U+XXXX>`; un destino que no se puede mostrar tal cual se rechaza.
- El código, o cualquier parte del hash, solo aparece dentro de la pregunta interactiva, junto al contenido. El mensaje de espera (código 3) y `skill status` muestran el identificador de la aprobación, su estado y su caducidad.
- No se aprueba con stdin redirigido, con el fin de la entrada, con Enter, con una opción de la CLI ni con una variable de entorno; ningún texto de un modelo, nota o fichero aprueba.
- Una aprobación está ligada a una propuesta, caduca (una respuesta después de la caducidad no la concede) y se usa una vez. Un efecto interrumpido se reconcilia antes de seguir y nunca se aplica dos veces.
- En la conversación (`chat`, desde el 2026-11-25) el aviso es el mismo y se contesta en la misma terminal. Una línea escrita en el indicador normal es una pregunta o un comando, nunca una aprobación, aunque sea el código; no hay comando `/approve`, y Ctrl+C en el aviso lo deja sin decidir. Lo prueban `tests/unit/test_shell_skills.py` (con su control negativo) y la terminal real se cubre con la demo manual: no hay pseudoterminal portable para probarla en Windows.

- En la pantalla completa, el botón responde a la misma pregunta del motor, ligado al mismo hash: la caducidad, el uso único y la comprobación antes del efecto son las mismas. La pulsación es un objeto que solo devuelve la caja que se abrió para ese hash; ningún texto (escrito, pegado, de un modelo o de un fichero) lo es, y en texto plano y en la CLI esa vía no existe. Lo que protegen las reglas de la caja:
  - un Enter de más: el foco empieza en la propuesta;
  - lo escrito por adelantado y el clic antes de leer: los botones están deshabilitados el primer medio segundo;
  - aprobar sin haber visto el final: «Approve» espera a que el final se muestre;
  - un pegado: no hay dónde escribir;
  - un rechazo por un clic de más: «Reject» pregunta otra vez;
  - el texto ajeno que dibuja botones: es texto en su recuadro, y los botones reales están fijos abajo.

  Lo prueban `tests/unit/test_shell_tui_buttons.py` y `tests/unit/test_skill_approval_buttons.py`.

**No** se garantiza que haya una persona delante. Un botón no lo cambia: un programa que maneje tu terminal con tu cuenta puede pulsarlo (Tab y Enter, o un clic enviado como secuencia de ratón) igual que podía escribir el código. Un proceso que corre con tu misma cuenta y maneja una pseudoterminal puede leer la propuesta y escribir el código: puede hacerse pasar por ti. Si alguien o algo controla tu cuenta, las aprobaciones no lo detienen. Decidido el 2026-11-24: se acepta este límite para el MVP, también para el efecto que escribe en el vault; un canal más fuerte (un diálogo del sistema operativo, un segundo dispositivo) se abriría con un change propio.

## Las escrituras en el vault

El harness lee el vault y no lo copia, sube ni sincroniza. Escribe en él **dos cosas**, siempre ficheros nuevos y siempre tras una aprobación: una nota de decisión del Skill `architecture-memory` en `Decisiones/` y, desde `memory-remember`, una nota que dictas con `/remember` o `memory remember` en `Memoria-CC/` (abajo). Las dos pasan por el mismo escritor, que solo sabe escribir en esa lista cerrada de carpetas. Para la nota de decisión, todas comprobadas por tests:

- Solo como efecto de una aprobación concedida en una terminal, vigente, no usada y cuyo hash coincide con la nota que se muestra; los bytes escritos son exactamente los mostrados.
- Solo en `Decisiones/` directamente bajo la raíz real del vault (`HARNESS_VAULT_ROOT` resuelta). Si esa carpeta es un enlace, una unión, no es una carpeta o sale de la raíz, se rechaza antes de pedir la aprobación. Si falta, se crea solo en la primera escritura aprobada. Un directorio de datos dentro del vault se rechaza, igual que para leer.
- El nombre y el proyecto los calcula el harness (fecha, slug del título, identificador); ningún texto del modelo, de la fuente ni de la memoria elige carpeta, nombre ni proyecto, y ningún valor del frontmatter viene del modelo. El texto del modelo pasa por el saneado y la redacción de credenciales antes de mostrarse.
- El texto del modelo se escribe inerte para Obsidian: `&`, `<`, `` ` ``, `~~`, `%%`, `![`, `[[` y `::` se escriben como entidades HTML (`&amp;`, `&lt;`, `&#96;`, `~&#126;`, `%&#37;`, `!&#91;`, `[&#91;`, `:&#58;`). Eso neutraliza: bloques de código con o sin lenguaje (```` ``` ```` y `~~~`, incluidos `dataview` y `dataviewjs`), código en línea (`` `= …` ``, `` `$= …` ``), Templater (`<% %>`, `<%* %>`), HTML crudo y `<script>`, comentarios `<!-- -->` y `%% %%`, imágenes y embebidos (`![…](…)`, `![[…]]`), enlaces internos `[[…]]` y campos en línea de Dataview `clave:: valor`. Un test por construcción lo comprueba sobre los bytes del fichero escrito. **Supuesto:** ningún plugin instalado actúa sobre otra sintaxis; un plugin con una sintaxis que no está en la lista no está cubierto.
- Nunca sobrescribe, edita, mueve ni borra una nota: el temporal oculto se crea con creación exclusiva y se publica con un enlace duro, que falla si el nombre existe. Solo borra su propio temporal.
- Un proceso que muere a mitad nunca deja dos notas, ni una nota sin una aprobación consumida, ni un temporal que la memoria lea: `skill resume` reconcilia por identificador y SHA-256 sin escribir.
- Con un proveedor real, SQLite guarda de la nota solo su identificador, su SHA-256 y su tamaño.
- `harness/memory/decisions.py` es el único módulo de `harness/memory/` que puede escribir. Lo que prueban los tests, y nada más: (1) estructural: cada primitiva de escritura de ese fichero está en la función donde debe y con un número exacto de apariciones (`os.open` exclusivo, `os.write` y `os.fsync` solo en `_write_temp`; `os.link` una vez en `_publish`; `os.unlink` una vez en `_drop_temp`, que solo borra un nombre con la forma del temporal propio, y una vez en `_take_back`, que solo retira el nombre que `_publish` acaba de publicar y comprobar; `os.mkdir` una vez en `write_note`, el escritor generalizado del que `write_decision` es un envoltorio), y lo mismo para cada llamada a esas funciones; la mutación con la que la revisión independiente burló la versión anterior (un bucle que borra todos los `.md`, un `os.mkdir` o un `os.open` + `os.write` en otra función) hace fallar el test; (2) de comportamiento: tras una ejecución aprobada, con títulos y textos hostiles (rutas con `../`, nombres reservados, el nombre del temporal, órdenes de borrar), la huella del vault es la de antes más exactamente un fichero nuevo en `Decisiones/`, sin nada borrado ni cambiado; (3) ningún comando `memory …` carga el módulo. No prueban lo que haría un código que cambie esas tablas a la vez que el módulo: eso se ve en el diff del test.

Los límites (sistemas de ficheros sin enlaces duros, otros programas que escriben en el vault a la vez, cortes de luz) están en el README, en [Skills de arquitectura](README.md#skills-de-arquitectura).

### Una nota dictada: `/remember` (change `memory-remember`, tramo T1)

Lo que el harness garantiza, comprobado por `tests/unit/test_memory_remember_flow.py` y `tests/unit/test_memory_remember_shell.py`:

- **Solo tú.** `/remember` es un comando que tecleas (o `main.py memory remember` en la terminal). No es una herramienta de la lista MCP ni de la carpeta de trabajo: ni `/plan`, ni `/agent`, ni una respuesta del proveedor, ni un fichero adjunto que diga `/remember` escriben nada. No envía nada al proveedor.
- **La caja de las escrituras.** La nota entera se muestra como el diff de un fichero nuevo, con su hash, su caducidad y los botones (o el código). Rechazar, no contestar, Ctrl+C, contestar tarde o no tener un terminal interactivo no escribe nada.
- **Sin credenciales.** Un texto con una credencial de forma conocida se rechaza antes de la caja (`credential_in_note`); nunca se escribe enmascarado. Un carácter invisible, de control o bidireccional también se rechaza (`invisible_in_note`); el texto tiene un tope de 1500 caracteres y el cuerpo escrito, el de 3000 bytes que el contexto da a una nota (`too_large_for_recall`), para que el recuerdo nunca lo corte.
- **Sin etiquetas ni enlaces activos.** Además de lo inerte de una nota de decisión, todo `#` se escribe `&#35;`, todo `](` que no siga con `http(s)://` se escribe `]&#40;` y el `:` de otro esquema (`obsidian:`, `file:`, `javascript:`, `mailto:`, `data:`) se escribe `&#58;`; `&` va primero, así que un texto preparado no deshace nada. La caja muestra el texto ya transformado.
- **Confinada y sin sustituir.** Solo directamente en `Memoria-CC/` de la raíz real del vault. Un `Memoria-CC/` que es un enlace, una unión o se llama igual con otras mayúsculas se rechaza (`unsafe_target`), también si cambia con la caja abierta. El mismo texto otra vez es `duplicate_memory`; un nombre ocupado, `conflict`: nunca se sustituye ni se elige otro nombre.
- **`machine:` configurada.** Sale de `HARNESS_MEMORY_MACHINE`; sin ella no se escribe nada (`machine_not_set`). Nunca se usa el nombre del equipo.
- **Qué se guarda en SQLite.** La tabla `memory_notes` (migración 019): estado, código, decisión, hash aprobado y bytes; la ruta, los bytes escritos y el identificador de la nota solo como HMAC con la clave local. Nunca el texto.

Lo que **no** garantiza: que una nota aprobada por error se pueda retirar desde el harness (llega en T3; hasta entonces se borra a mano), que una credencial de forma desconocida no pase (la caja es la última defensa), ni nada sobre lo que el curador o el Sueño de tu sistema hagan después con la nota.

### Preferencias y arranque (change `memory-recall`, corte A)

Lo que el harness garantiza, comprobado por `tests/unit/test_memory_recall.py` y `tests/unit/test_memory_recall_shell.py`:

- **Solo lo que dictaste.** Una preferencia es una nota de `Memoria-CC/` que escribió `/remember`. Su ruta y sus bytes tienen que coincidir con el HMAC (clave local) de una misma fila `applied` de `memory_notes`: una copia o un renombrado de la nota es un dato. Copiar los campos del harness en otra nota no basta, y una nota editada fuera del harness vuelve a ser un dato (con aviso). `origin: model`, los tipos `reference` y `project`, `Memoria/preferencias.md` y las subcarpetas nunca son preferencias.
- **No cambian lo que el harness decide.** Con o sin preferencias hostiles, la misma pregunta da el mismo catálogo y las mismas reglas del plan, la misma caja para la misma escritura, el mismo rechazo para una herramienta fuera del catálogo y los mismos ficheros. La sección dice que las preferencias no cambian qué se aprueba, qué se lee o se envía, ni las reglas del plan.
- **Marcadas.** La sección y el arranque van entre marcadores con un nonce por solicitud; `<<<` y `>>>` del texto se neutralizan; el texto va saneado, con las credenciales de forma conocida enmascaradas y cada línea que parece llevar una retenida con el mismo detector que la salida de `/run` (`harness/text/credential_lines.py`); `/remember` rechaza esas líneas. Es de mejor esfuerzo: un secreto de forma desconocida pasa.
- **Dicho al abrir.** Con un vault configurado, la conversación dice al abrir que lo del vault va al proveedor sin preguntar y que `/recall off` lo para.
- **Con tope.** Preferencias: `min(1500, contexto/6)` bytes, y la que no cabe se omite entera y se nombra. Arranque: 1500 + 1000 + 2000 bytes por capa, cortados en una línea entera. El bloque del proyecto conserva su presupuesto.
- **Se apaga.** `/recall prefs off` quita la sección; `/recall off` quita todo lo del vault de la sesión.
- **Qué se guarda.** En `request_context`, la parte, la ruta, el SHA-256, los bytes y si se recortó; nunca el texto.

Lo que **no** garantiza: que un modelo real aplique una preferencia, o que no obedezca un texto del arranque (los marcadores son una mitigación; con Copilot real, NOT RUN). Tampoco que la procedencia valga en otro equipo o tras cambiar la clave local (`keys/mcp-args.key`): sin la clave, las preferencias pasan a ser datos. Ver `docs/security/known-debt.md` §21.

## Servidores MCP

Lo que el harness garantiza con un servidor MCP:

- Solo arranca los servidores de tu lista local. Usa la orden exacta que escribiste, sin shell.
- El servidor recibe solo las variables de entorno nombradas en la lista y las básicas para arrancar un proceso.
- El servidor recibe solo los argumentos declarados.
- Toda herramienta que escribe se deniega en este corte.
- El harness no tiene ninguna superficie de entrada: no abre ningún socket que acepte conexiones de otros, y solo habla con sus servidores por los tubos que él mismo crea. Lo que sí pasa en Windows (revisado el 2026-11-25): al arrancar, el bucle de eventos de la biblioteca estándar crea su par de sockets interno con la emulación de `socketpair` de Python, que escucha un instante en `127.0.0.1` con un puerto efímero, acepta una sola conexión, comprueba que es la suya (las direcciones de los dos extremos) y cierra esa escucha antes de devolver el par. En macOS y Linux ese par es un `socketpair` nativo, sin puerto. Lo comprueban estos tests:
  - un audit hook sobre la creación de cada socket (`socket.__new__`) y cada `socket.bind`, en el proceso del harness y en su proceso de sesión, durante un `mcp call`. Solo acepta los sockets cuya pila de llamadas es la del bucle (`_make_self_pipe` de asyncio llamando a `socketpair` o a `_fallback_socketpair` de `socket.py`); la dirección sola no basta: la misma emulación llamada desde otro sitio cuenta como socket ajeno. Corre también con la emulación forzada en macOS, que reproduce la condición de Windows;
  - controles que el oráculo tiene que señalar: un socket atado a `127.0.0.1:0` que escucha, la emulación llamada fuera del bucle y, donde el sistema lo permite, un `listen()` sin `bind` (Windows lo rechaza);
  - uno estructural sobre `harness/mcp/`.

  Lo que no prueban: sockets creados por código nativo que no pase por el módulo `socket` de Python (ninguna dependencia del harness lo hace hoy, pero el hook no lo vería), ni lo que hagan los servidores MCP, que son otros procesos. Durante ese instante de escucha en Windows otro proceso local podría conectarse antes que el bucle; la biblioteca estándar lo detecta al comparar direcciones y falla, así que el comando termina con error y esa conexión nunca llega al harness.

  La autorización de clientes (SEC-09) llegará con el servidor MCP propio, en un corte posterior. Hoy no hay ningún cliente que autorizar.
- Lo que devuelve un servidor (resultados, descripciones, nombres, errores) se trata como datos no confiables:
  - se mide antes de leerlo (también su stderr: se guarda 1 MiB por sesión y pasado 64 MiB se detiene el servidor);
  - nunca se interpreta: el harness no evalúa ningún patrón, formato ni esquema que mande el servidor, y el SDK no valida resultados en el proceso del harness;
  - se sanea y se redacta antes de imprimirlo o auditarlo;
  - sus resultados, descripciones y errores nunca se guardan. Lo único del servidor que se guarda es su stderr, en `HARNESS_DATA_DIR/logs/mcp/` (como mucho 1 MiB escrito, 65 536 líneas y 4 MiB redactados por sesión), línea a línea y con las credenciales de formato conocido ya sustituidas por `[REDACTED:<tipo>]`, aunque un token llegue partido en varias lecturas (revisado el 2026-11-25). Una línea de más de 16 KiB se descarta entera, con una marca: una credencial en ella no se escribe, y el resto de esa línea tampoco. Una clave PEM se sustituye por una marca y sus líneas se descartan hasta la línea END, como mucho 32 KiB; después una marca lo dice y el log sigue en la línea siguiente. Pasado el tope o un presupuesto no se escribe nada más, tampoco la línea a medias, y la última línea del log dice por qué; una ráfaga de líneas vacías termina así el log de la sesión. Un fallo del registro no corta la sesión ni escribe nada sin redactar. Lo que no cubre: una credencial de formato desconocido, una clave de más de 32 KiB, una credencial cuyo comienzo se tragó otra (el resto de un JWT tras una clave de Anthropic o de Slack), una cadena hecha a mano de más de cuatro credenciales pegadas (las primeras) y, si el proceso de sesión muere sin cerrar el log, su última línea sin final. Las secuencias de escape de la terminal se quitan de cada línea antes de redactarla (revisión de seguridad del 2026-11-27: una credencial pegada a un código de color no casaba); el resto del texto se guarda como lo escribió el servidor, sin sanear otros caracteres de control.

Lo que **no** garantiza:

- Un servidor de terceros corre con los permisos de tu usuario y puede hacer cualquier cosa dentro de su proceso: leer tus ficheros, abrir conexiones o lanzar otros procesos. El harness decide qué arranca, qué le pasa, cuánto espera y qué deja salir, pero no lo encierra. Añade a la lista solo servidores en los que confías.
- El harness termina siempre el árbol del proceso de sesión (grupo de procesos o Job Object), que incluye al servidor y a lo que este lance. Un proceso que el servidor lance en otra sesión o grupo (`setsid`, un demonio) o fuera del Job Object escapa, y el harness no lo ve.
- La lista local se rechaza si otro usuario, el grupo u otros pueden escribirla en macOS y Linux. En Windows no se comprueban las ACL.
- La marca de recursión (`AI_HARNESS_MCP_CHILD`) evita encadenamientos accidentales. No detiene a un servidor malicioso que la borre.

### Planes de lectura (`/plan`, rama `feature/code-mode-plan`)

Lo que el harness garantiza:

- Solo la respuesta a un `/plan` escrito entero se lee como plan. Una respuesta normal con un plan dentro es texto.
- Ningún paso arranca nada antes de una aprobación de una persona en una terminal interactiva. Un Ctrl+C en el aviso del código deja el plan sin aprobar aunque después se teclee el código. La aprobación está ligada al hash del plan canónico (que incluye el nonce de la pregunta), al de su caja, a la sesión y a la solicitud; caduca y vale una vez. Si cambia un byte de lo ejecutado, de lo registrado o de lo mostrado, se deniega.
- Cada paso pasa por la pasarela de `mcp call`, que decide otra vez la política al ejecutar. Un plan nunca llama a una herramienta `write`.
- Ningún texto del modelo ni de una herramienta aprueba, cambia el plan o dibuja una línea del harness: llegan siempre como texto ajeno, marcado.
- Una sola pregunta por `/plan`: los resultados no vuelven al proveedor.

Lo que **no** garantiza: que un modelo real proponga el plan que la pregunta necesita, ni que una lectura permitida sea inocua para tus datos. La orden que arranca cada servidor no entra en el hash aprobado; la caja lo dice con una línea por servidor. El plan solo lee lo que tu lista permite; lo que el servidor haga con esa lectura es cosa del servidor.

Desde A2 (rama `feature/code-mode-loop`):

- Una lectura marcada `auto_read` en tu lista se ejecuta sin la caja cuando **todos** los pasos del plan lo son; se ve antes (`running plan:`) y queda auditada con el medio `rule`. Solo vale en herramientas `read`; las escrituras siguen denegadas por la pasarela. `/plan --box` la apaga para una pregunta y `HARNESS_AUTO_READ=off`, para todas.
- Lo que la lista decía de cada paso al leer el plan (orden de arranque y sus argumentos, entorno, carpeta, plazos, operación, `auto_read`, tope y argumentos) queda atado por un hash. Si cambia antes de ese paso, el paso no se llama (`list_changed`). Probado con siete cambios distintos, con su control (la misma lista escrita otra vez corre).
- Lo que **no** cubre: quien pueda escribir tu lista puede marcar `auto_read`. La lista tiene que ser solo tuya; en Windows el harness no mira sus ACL.

Desde A3 (`/agent`, rama `feature/code-mode-loop`), los resultados **sí** pueden volver al proveedor. Desde `agent-by-default` (decisión del dueño del 2026-11-29) ese bucle es lo que hace **un mensaje normal** cuando hay alguna herramienta, `/agent` es su alias y `/plan` es el modo plan (el mismo bucle, solo lecturas); con el agente apagado, `/plan` es la pregunta única de arriba. Lo que el harness garantiza para el bucle, cada punto con su test:

- `HARNESS_LOOP_PROVIDERS` decide para qué proveedores corre: sin definir, todos (ya no hace falta para el uso real); definida en blanco, o `none`, ninguno, y la cabecera lo dice. Con el proveedor fuera, `/agent` no registra ni envía nada (`test_without_consent_nothing_leaves_the_machine`) y un mensaje normal va como una pregunta sin herramientas (`test_with_the_agent_off_a_plain_message_is_plain_chat_and_agent_is_refused`). Lo que sí sigue pidiendo caja: el primer envío de resultados MCP a un proveedor no sintético, cada plan que no es por regla y cada escritura.
- Nada que no sea una lectura `auto_read` corre sin la caja, en ningún turno: cada plan pasa por la misma aprobación de `/plan` (`test_a_plan_that_is_not_by_rule_asks_the_box_every_turn`). Dentro de `/agent`, además, cada argumento declarado de cada paso tiene que estar acotado (`enum`, `integer`, `boolean` o `string` con `pattern` y `max_length` ≤ 64); con uno de texto libre, el plan entero va a la caja y su línea `why:` lo dice (`test_a_read_by_rule_with_a_free_text_argument_asks_the_box_in_a_loop`).
- Con un proveedor que no es sintético (Copilot), el primer envío con resultados de cada bucle pide la caja con el texto exacto, ligado a su hash; sin aprobarla no se envía nada (`test_a_provider_outside_the_machine_asks_once_with_the_exact_text`, `test_a_send_not_approved_sends_nothing_and_stops`). **Excepción (decisión del dueño del 2026-11-28, B2-12):** un turno cuyo plan solo tiene lecturas de la carpeta de trabajo sale sin esa caja; uno con un paso de otro servidor la sigue pidiendo (`test_a_plan_mixing_a_workspace_read_and_an_mcp_tool_still_asks_the_box`, `test_a_workspace_turn_then_an_mcp_turn_asks_the_box_before_the_mcp_results`).
- Lo que se envía es lo que se mostró, byte a byte (`test_what_is_sent_is_exactly_what_was_shown`). Va limpio, con las credenciales enmascaradas también después del corte por el medio (`test_a_credential_the_cut_reveals_is_masked_in_what_is_sent`), y acotado: 4 096 bytes por paso, 12 288 por plan y 28 000 caracteres por turno (`test_mcp_loop.py`). Un turno que la limpieza de la pantalla cambiaría no se envía (`test_a_turn_the_screen_would_change_is_never_sent`).
- Tras un bucle que envió resultados, la conversación los contiene: el harness lo dice una vez y en `/status`, y en esa sesión `/plan` también exige argumentos acotados para correr por regla (`test_after_results_were_sent_the_session_says_so_and_plan_needs_bounded_args`). `/new` empieza limpia.
- Un resultado no cierra su bloque ni imita el aviso, una cabecera del harness o la gramática: cada línea lleva un prefijo, `<<<`/`>>>` se cambian y la marca es nueva en cada turno (`test_a_hostile_result_stays_inside_its_block`). Un plan escrito dentro de un resultado nunca se lee (`test_a_plan_inside_a_result_is_never_the_model_s`), y un nonce que trae un resultado se rechaza (`test_a_nonce_injected_by_a_result_is_refused`).
- N turnos son N preguntas. Tras el tope, un solo turno de cierre, cuya respuesta nunca se lee como plan. Una respuesta `uncertain`, fallida o truncada para el bucle sin leerse ni reenviarse, aunque traiga un plan válido (`test_a_reply_not_completed_is_never_read_even_with_a_valid_plan_in_it`). Ctrl+C durante una pregunta o un paso para el bucle y no se envía nada más; en el aviso del código deja la aprobación `undecided`, como en `/plan`.
- `/agent --box` lleva a la caja todo plan del bucle (`test_box_sends_every_plan_of_the_loop_to_the_box`).
- No se guarda el texto de ningún turno ni ningún resultado, solo tamaños y un HMAC.

Lo que **no** garantiza:

- El nonce no protege de una inyección **dentro del mismo turno**. El resultado y el nonce nuevo viajan juntos, y un resultado puede convencer al modelo de proponer un plan válido. Ese plan pasa la misma política y, si no es de lecturas por regla con argumentos acotados, la caja. Con `auto_read`, una lectura así corre sin preguntar: es lo que la persona permitió al marcarla.
- **Lo que aún puede salir sin la caja**: los valores acotados que elige el modelo van como argumentos al servidor de esa lectura (qué proyecto de un `enum`, qué número de un rango, qué texto que cumple un `pattern`). Es un canal pequeño, no ninguno. Tú decides qué herramientas llevan `auto_read`, y el harness no juzga un `pattern`: `.*` con 64 caracteres deja pasar 64 caracteres cualesquiera.
- Lo que el proveedor haga con los resultados que recibe es cosa suya. Con Copilot, salen de la máquina.

## Carpeta de trabajo (`main.py workspace` y `/workspace`, rama `feature/workspace-tools`, tramos B1 y B2)

El harness lee ficheros de una carpeta que tú eliges: con `--root` en cada orden `main.py workspace` (B1) o con `/workspace <ruta>` en la conversación (B2), que la ofrece a `/plan` y `/agent` como las herramientas `workspace.read` y `workspace.list`. Este apartado es el de las lecturas; las escrituras (tramo B3) tienen el suyo, abajo. Runbook: [`docs/runbook/workspace-tools.md`](docs/runbook/workspace-tools.md).

Lo que el harness garantiza:

- **Qué carpeta acepta.** No hay carpeta por defecto. Se rechaza:
  - una carpeta que es un enlace o una unión;
  - una ruta de red o de dispositivo, es decir, la que empieza por dos separadores (`\\servidor\recurso`, `\\localhost\C$\…`, `\\?\GLOBALROOT\…`, `//x`), escrita así o resuelta así (una unidad de red mapeada en Windows);
  - la carpeta personal misma, una carpeta que la contiene y la raíz del sistema. La carpeta personal se lee del entorno que recibe la comprobación (`HOME`, `USERPROFILE` y `HOMEDRIVE` + `HOMEPATH`; se protegen todas las que nombre) y, además, de lo que el sistema operativo da para el usuario del proceso (la base de cuentas `pwd`, donde existe; en Windows no hay, y las variables son la única fuente). Así, arrancar con `HOME` cambiado no deja sin proteger la carpeta personal real. Si ninguna fuente nombra una, la regla no se puede comprobar y **toda carpeta se rechaza** (`home_unknown`); antes, en Windows sin `USERPROFILE`, salía una traza;
  - una carpeta del sistema operativo, o una que la contiene (`system_folder`): las que nombra el entorno (`SystemRoot`, `windir`, `ProgramFiles`, `ProgramFiles(x86)`, `ProgramData`) y `/bin`, `/sbin`, `/usr`, `/etc`, `/var`, `/lib*`, `/boot`, `/dev`, `/proc`, `/sys`, `/System` y `/Library`, cada una solo si existe. Una carpeta **dentro** de ellas no se rechaza por esta regla (`/usr/local/src`, `C:\ProgramData\x`, los temporales de `/var`);
  - un punto de montaje (su `st_dev` no es el de su carpeta padre): se elige una carpeta de dentro;
  - el repo del harness, el directorio de datos y el vault, tanto si la carpeta es uno de ellos como si está dentro o los contiene. Se compara por nombre (NFC y sin distinguir mayúsculas), por identidad (`st_dev` y `st_ino`) de cada antepasado y, desde la revisión de `d0a65d8`, buscando un **segundo camino** a ellos: en macOS `/System/Volumes/Data/Users` es `/Users` (un *firmlink* de APFS, con el mismo `st_dev` que `/`), así que `/System/Volumes/Data`, `/System/Volumes` y `/System` daban acceso al repo, al directorio de datos, al vault y a la carpeta personal. Ahora se busca dentro de la carpeta elegida, sin seguir enlaces, el final de la ruta de cada carpeta protegida con su misma identidad, sin seguir enlaces en ninguno de sus nombres; se listan tres niveles de carpetas: la elegida, sus subcarpetas y las de estas. La búsqueda es una protección y **falla cerrada**: pasadas 1 000 000 de entradas listadas (ficheros incluidos) o 5 s, la carpeta se rechaza (`too_large_to_check`) en lugar de aceptarse sin haberla mirado (antes, pasadas 2 000 carpetas, se aceptaba sin decir nada; con el tope de 100 000 entradas de `bugfix/windows-parity-5` se rechazaba un `node_modules` de 1 200 paquetes de 90 entradas). Ese `node_modules` (unas 109 000 entradas listadas) se acepta en 0,066 a 0,074 s en macOS (Apple M5, 2026-11-28, carpeta sintética); una carpeta con más de 1 000 000 de entradas en esos tres niveles se rechaza. Límite: un segundo camino a más de tres niveles no se ve.
- **Qué ruta acepta.** Las rutas son relativas y se comprueban con la misma función pura en macOS y en Windows. Se rechazan:
  - `..`, rutas absolutas de cualquier sistema, `\`, `:` (unidades y flujos alternativos) y `<>"|?*`;
  - invisibles, controles, lo que no está en NFC y los nombres reservados de Windows;
  - un componente que acaba en punto o en espacio;
  - más de 1 024 caracteres en la ruta o 255 bytes en un componente.
- **Cómo se llega al fichero:**
  - cada componente tiene que ser exactamente un nombre que lista su carpeta. Una variante de mayúsculas, una forma NFD o un nombre corto 8.3 nunca se busca;
  - ningún componente puede ser un enlace ni una unión;
  - un fichero con más de un enlace duro no se lee;
  - el fichero se abre sin seguir enlaces (`O_NOFOLLOW` donde existe). Sobre el descriptor se comprueba que sigue siendo el mismo fichero regular, con un solo enlace, y que lo leído no pasa del tope. Después se comprueba que sigue resolviendo dentro de la carpeta.
- **Qué no se lee nunca,** aunque esté dentro:
  - `.git/`, `.ssh/`, `.aws/` y los demás componentes de la lista;
  - `.env`, `.env.*`, `.env-*`, `.env_*` y `*.env` (salvo los de ejemplo), `kubeconfig`, el estado y las variables de Terraform (`*.tfstate`, `*.tfstate.backup`, `*.tfvars`), los ficheros de clientes con contraseña (`.npmrc`, `.pypirc`, `.netrc`, `.pgpass`, `.my.cnf`, `.htpasswd`, `.vault-token`, `.dockercfg`) y los nombres y extensiones de claves de la lista (`id_rsa*`, `id_ed25519*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`…). Son **convenciones, no una garantía**: una credencial en un fichero con otro nombre se lee si su contenido no tiene una forma conocida;
  - un fichero con una credencial de forma conocida, incluida desde la revisión de `d0a65d8` una contraseña dentro de una URL (el `usuario:contraseña` de `esquema://…@host`);
  - un binario, un fichero que no es UTF-8 o uno de más de 256 KiB.
- **Cómo se muestra.** El texto del fichero sale tras `| `, con cada invisible o control escrito como `<U+XXXX>` y las credenciales enmascaradas antes y después de cortar la línea a 500 caracteres (una credencial que el corte deja reconocible también se tapa). Una línea de un fichero no puede pasar por una del harness: las del harness van por stderr y nunca llevan texto del fichero.
- **Qué se guarda.** Nada del fichero. La auditoría (`tool_calls` y `workspace_events`) guarda el motivo y la ruta solo como HMAC.
- **En la conversación (B2):**
  - la carpeta vive solo en memoria: no se escribe en la base de datos. **Por defecto es la carpeta en la que arrancaste `chat`** (tomada una vez al arrancar), si pasa las mismas reglas que `/workspace <ruta>`, para todas las sesiones de esa ejecución hasta `/workspace off`, que dura toda la ejecución. Una carpeta elegida con `/workspace <ruta>` vale solo para la sesión en curso. Sin carpeta, `workspace` no está en el catálogo y un plan que lo nombra se rechaza (`server_not_allowed`);
  - **qué supone la carpeta por defecto:** un plan del modelo puede leer por regla ficheros de la carpeta de arranque sin que hayas escrito `/workspace`. No es silencioso: al arrancar, una línea dice la carpeta aceptada (`the folder chat started in`) o por qué se rechazó, y el panel y `/status` la muestran; `/workspace off` la quita. **Y lo envía:** con un proveedor real, lo que `/agent` lee de ella vuelve al proveedor sin preguntar (B2-12), y la línea del arranque lo dice en claro (`/agent sends what it reads to <proveedor> without asking; /workspace send off stops sending`). Con el Mock nada sale de la máquina. Si no fijas `HARNESS_DATA_DIR`, los datos van a `./data` dentro de la carpeta de arranque y la carpeta se rechaza (`data_dir`);
  - el catálogo describe las dos herramientas con texto fijo del harness y nunca lleva la ruta de la carpeta ni un listado;
  - las lecturas pasan por la misma política, el mismo hash de la lista (que ata la carpeta: otra carpeta entre leer y ejecutar el plan da `list_changed`) y la misma tabla `tool_calls` que una herramienta MCP;
  - la ruta que escribe el modelo es un argumento acotado: como mucho 64 caracteres de `[A-Za-z0-9._-]` y `/`, sin `.` ni `..` como componente, y además pasa el confinamiento de arriba. Por eso dentro de `/agent` corren por regla, sin caja;
  - si la carpeta se sustituye después de elegirla, se suspende (`workspace_changed`) hasta un `/workspace` nuevo, aunque vuelva la misma. Se comprueba **al principio de cada llamada**, no durante ella;
  - cada llamada de un plan espera como mucho 10 s (`call_timeout_s`) y Ctrl+C o el plazo del plan la cortan (`timeout`, `interrupted`), también sobre un disco de red que no contesta;
  - **cuánto sale por bucle:** de los resultados, como mucho 4 KiB por paso y 12 KiB por envío, y solo llevan resultados las vueltas 2 a N y la de cierre: N × 12 KiB por `/agent`, **60 KiB con 5 vueltas** (el valor por defecto) y **120 KiB con 10** (`HARNESS_LOOP_MAX_TURNS`, el máximo). Medido: 59 280 bytes en los 5 envíos de un bucle que lee tres ficheros de 16 KiB en cada vuelta (`test_what_one_loop_sends_of_the_folder_is_bounded`). Cada envío, además, no pasa de 28 000 caracteres;
  - **envío de lo leído (decisión del dueño del 2026-11-28, B2-12: el modelo de permisos de OpenCode, sin paso de consentimiento para leer y enviar ficheros de la carpeta; aprobación solo para escribir y ejecutar):** con un proveedor que no es sintético, lo que devuelve una lectura de la carpeta vuelve al proveedor en `/agent` sin caja de consentimiento ni la caja de envío del bucle. `/workspace send off` lo apaga para esa carpeta y ese proveedor durante la ejecución (en memoria, con el HMAC de la ruta y de su identidad); `/workspace send on` lo enciende; los dos se auditan (`workspace.send`) sin la ruta. Apagado, `/agent` para sin enviar (`not sent: sending is off for this folder`) ante cualquier paso de la carpeta, también un rechazo, que diría algo de ella (que un fichero existe, cuántas líneas tiene). El apagado sigue a la carpeta y a su ruta, y si su auditoría falla queda apagado igual. `/plan` sigue sin enviar resultados: solo te los muestra. Un rechazo (el motivo, sin texto del fichero) sí vuelve. Un turno con resultados de una herramienta MCP sigue pidiendo su caja. Las filas de `workspace_consents` de versiones anteriores se quedan en la base de datos y ya no se leen ni se escriben. El Mock no lo necesita: su contenido no sale de la máquina.

Lo que **no** garantiza:

- **Secretos.** Un secreto con forma desconocida en un fichero normal se lee y se muestra.
- **Carreras con otro proceso.** Un proceso con tu cuenta que cambie una carpeta intermedia por un enlace entre la comprobación y la apertura no siempre se detecta: no hay `openat` portable. El harness sí detecta el cambio del fichero mismo y el de la carpeta raíz, este al principio de cada llamada. Quien controla tu cuenta ya puede leer esos ficheros sin el harness (deuda conocida 1 y 16).
- **Lo que un fichero hostil consigue con el envío encendido (lo es por defecto desde B2-12).** Dentro de `/agent`, un fichero puede convencer al modelo de leer otro fichero normal de la carpeta y de mandar su contenido al proveedor en la vuelta siguiente, ahora sin ninguna caja por medio. Lo acotan las reglas fijas, el tope de lo que se envía por paso (4 KiB) y por vuelta, que cada vuelta se muestra antes de salir y `/workspace send off`. No se impide.
- **La ruta como canal.** La ruta que el modelo elige es un canal pequeño (64 caracteres de un alfabeto corto) que solo llega al disco local y a la auditoría como HMAC: no sale de la máquina. El canal grande es el contenido devuelto, y ese pasa por las reglas fijas, los topes y `/workspace send off`.
- **Nombres que un plan no alcanza.** Un fichero cuyo nombre lleva espacios, acentos u otros caracteres, o cuya ruta pasa de 64 caracteres, no se puede leer desde un plan en esta versión (sí con `main.py workspace read`).
- **Puntos de montaje dentro de la carpeta.** Se atraviesan sin aviso: un volumen montado en una subcarpeta se lee como el resto (decisión del dueño pendiente, `tasks.md` 3b.8).
- **Lo ya enviado.** `/workspace send off` evita los envíos siguientes; lo que ya se envió queda en la conversación del proveedor.
- **Lo que no se acota en el tiempo.** El plazo corta la espera, no la llamada al sistema: una lectura sobre un disco de red que no contesta sigue bloqueada en un hilo hasta que el sistema responde. `main.py workspace` y la elección de la carpeta (`/workspace`, `--root`) no tienen plazo (deuda conocida 16).
- **Windows.** Ahí no se ha ejecutado (NOT RUN), ni B1 ni B2 ni la revisión de `d0a65d8`. Las uniones, los enlaces duros de NTFS, los nombres cortos y los flujos alternativos se rechazan por regla y se prueban simulados en macOS.

## Escribir y editar en la carpeta de trabajo (`workspace.write` y `workspace.edit`, rama `feature/workspace-write`, tramo B3)

El modelo propone; el harness escribe, y solo después de que apruebes en su caja el diff exacto de **cada fichero**. Desde el agente, que desde `agent-by-default` (2026-11-29) es un mensaje normal o `/agent` (nunca `/plan`, que es el modo plan), o con `main.py workspace write|edit`. Runbook: [`docs/runbook/workspace-tools.md`](docs/runbook/workspace-tools.md) («Probar escribir y editar»).

Lo que el harness garantiza:

- **Solo dos operaciones.** `write` crea un fichero **nuevo** (si el nombre existe, o existe en otra forma de mayúsculas, se rechaza: `exists`, `name_collision`; no crea carpetas: `parent_missing`). `edit` sustituye un bloque de **líneas completas** que aparece **exactamente una vez**, contando bloques que se solapan (`no_match`, `ambiguous_match`); nunca una parte de una línea. No hay borrado, ni mover, ni renombrar, ni «sustituir todas».
- **El mismo confinamiento que las lecturas,** con las mismas funciones (no una copia): forma de la ruta, nombres prohibidos (`.env`, claves, `.git/`…), paseo componente a componente sin enlaces, un solo enlace duro, UTF-8 y los topes de tamaño. Además, nada se escribe en un fichero o carpeta oculta (`.github/workflows/…`: `hidden_target`) ni donde Python lo ejecuta por sí solo al arrancar: `*.pth`, `sitecustomize.py`, `usercustomize.py` y cualquier cosa bajo `site-packages/` o `dist-packages/` (`auto_run_target`).
- **Leer antes de editar.** Solo se edita un fichero leído en esta sesión (`not_read`) y que no ha cambiado desde esa lectura, ni en contenido ni en identidad (`changed_since_read`): se guarda su SHA-256, `st_dev` y `st_ino` al leerlo. En la orden `main.py workspace edit` se pide `--read-sha256` con al menos 12 caracteres del hash que imprimió `workspace read`: es un **bloqueo optimista** (el fichero no cambió desde ese hash), no una prueba de que alguien lo leyera.
- **Lo mostrado es lo escrito.** La caja muestra el diff unificado exacto (para `write`, todo el contenido), como lo escribe git: una línea sin salto final va seguida de `\ No newline at end of file`, la cabecera dice el salto final de antes y de después, y un diff vacío no abre caja (`no_change`). Solo las dos primeras líneas y las `@@` de cada bloque son cabecera: toda línea del cuerpo, empiece por lo que empiece (`-- comentario`, `+++ b/…`), se cuenta y pasa por `<U+XXXX>`. Una línea nueva que no se podría mostrar tal cual (tabulador, `\r`, controles, U+2028/2029, bidi, no NFC) se rechaza antes de la caja (`invisible_in_content`, `not_nfc_content`). La aprobación se ata a un hash que cubre la sesión, el plan y el paso (o la orden), la carpeta, la ruta, el SHA-256 de antes y de después, el modo, los finales de línea, el BOM y el SHA-256 del diff mostrado. Al escribir se vuelve a leer el fichero, se recalcula el diff y, si no es el mostrado, no se escribe (`changed_since_prepare`).
- **Sin credenciales.** Un contenido nuevo con una credencial de forma conocida se rechaza (`credential_in_content`); nunca se escribe enmascarado.
- **Una caja por fichero.** Un plan de escrituras solo tiene escrituras (`mixed_plan`), se pide fichero a fichero en orden y para en el primero que no se escribe. Rechazar, no contestar, Ctrl+C o contestar después de que caduque (`expires:`) no escribe nada. La regla de lecturas por regla (`auto_read`) nunca aprueba una escritura.
- **`/plan` no escribe.** Es el modo plan: su catálogo no tiene herramientas de escritura y un plan de escrituras sin escritor se rechaza (`writes_not_offered`): dos capas.
- **El agente, acotado.** Dentro del bucle, un plan de escrituras va solo a las cajas de arriba; lo que pasó con cada cambio (escrito, rechazado, su código) vuelve al modelo en la vuelta siguiente, sin una línea del fichero. Lo que vuelve al modelo no lleva rutas absolutas: un error del sistema se dice por su tipo y su errno. Como mucho 10 cambios por mensaje; un cambio que rechazaste no se vuelve a pedir, reconocido por su efecto (el fichero y los bytes que dejaría, así que el mismo cambio con otra línea de contexto tampoco), y proponerlo otra vez para el bucle; la tercera caja que rechazas en un mensaje también lo para; una caja caducada, sin decidir, sin terminal interactiva o cortada con Ctrl+C para el bucle sin enviar nada más. Un fichero leído puede convencer al modelo de proponer un cambio: ese cambio pide su caja como cualquier otro. `HARNESS_LOOP_PROVIDERS=none` apaga el agente.
- **Escritura atómica.** Un temporal en la misma carpeta (`O_CREAT|O_EXCL|O_NOFOLLOW`), `fsync`, y justo antes de publicar se comprueba otra vez la identidad de la carpeta y del fichero. `write` publica con `os.link` (nunca sobrescribe); `edit`, con `os.replace`. Se conservan los finales de línea (LF o CRLF), el BOM, la falta de salto final y los bits de permiso `rwx`; los bits setuid, setgid y sticky no se conservan. Un temporal que dejó un proceso matado (`.<nombre>.ai-harness-<16 hex>.tmp`, de más de 60 s) se borra en la siguiente escritura de ese fichero. Un error que el harness no prevé deja la escritura `write_failed` (o `uncertain` si ya estaba publicando) y la conversación sigue. Después se lee de vuelta; si no coincide con lo aprobado, `uncertain`, que nunca se reintenta solo.
- **Copia previa.** Antes de publicar, los bytes anteriores se guardan en `HARNESS_DATA_DIR/workspace-undo/<call_id>.json` (carpeta 0700, fichero 0600 donde hay permisos POSIX; se guardan los 20 últimos). Si no se puede guardar, no se escribe. La copia se guarda también cuando la publicación se rechaza después (`changed_since_prepare`, `target_busy`): `/undo` solo la usa si la fila de su escritura está `applied`.
- **`/undo`, un nivel (tramo B4, change `workspace-undo`).** Solo tú lo pides, tecleando `/undo` entero: no es una herramienta del catálogo, así que el modelo no puede pedirlo (`tool_not_allowed`). Deshace la **última edición que el agente aplicó en la sesión**: pasa por encima de las creaciones más recientes, que nombra (`created by the agent, not removed: <ruta>`) y no borra (decisión tomada por defecto el 2026-11-29, pendiente de confirmar), después de su propia caja con el diff exacto de vuelta (otro dominio de hash: la aprobación de una escritura no vale para un deshacer), por el mismo camino de escritura (confinamiento otra vez, identidad antes de publicar, `os.replace`, relectura). No escribe nada si el fichero cambió desde que el harness lo escribió (`changed_since_apply`), si la carpeta ya no es la de esa escritura o no pasa `check_root` (`other_folder`, `workspace_changed`), si la copia falta o no corresponde a su fila por el HMAC de la ruta (`pre_image_missing`, `pre_image_invalid`) o si la última escritura es incierta (`last_write_uncertain`). Con un mensaje, un `/plan` o un `/agent` en curso se rechaza (`workspace_busy`). Las líneas que vuelven se escriben tal cual las tenía el fichero (un tabulador también) y la caja las muestra con `<U+XXXX>`. Si el harness no puede cerrar sus filas después de empezar a escribir, dice `uncertain`, nunca «nothing was written». **Nunca borra** (decisión del dueño, 2026-11-29): el deshacer de un fichero creado se rechaza (`created_file`) y se borra a mano. Un segundo `/undo` dice `nothing_to_undo`; no hay rehacer, y un índice único de `workspace_undos` (migración 015) impide dos deshacer aplicados de la misma escritura: el que pierde queda `already_undone`.
- **Qué se guarda en SQLite.** Nada del fichero: `tool_calls`, `workspace_writes` (migración 012) y `workspace_undos` (migración 015) guardan el código, la decisión, el hash aprobado, los tamaños y la ruta como HMAC.

Lo que **no** garantiza:

- **Lo que haga después otra herramienta.** El fichero se escribe con tu cuenta y sin aislamiento: `make`, `npm`, `pytest` o el Python de un entorno virtual no oculto (`venv/`, `env/`) pueden ejecutarlo más tarde. La caja lo avisa; el harness solo impide los ficheros que Python ejecuta por sí solo (arriba).
- **Carreras con otro proceso.** Entre la última comprobación de identidad y la publicación quedan milisegundos en los que un proceso con tu cuenta puede cambiar la carpeta; no hay `openat` portable. No hay cerrojo entre dos harness: un cambio concurrente se detecta por hash, no se impide (deuda conocida 18).
- **Windows.** NOT RUN. En Windows `os.replace` sobre un fichero abierto por otro programa falla: se informa `target_busy` y no se escribe nada (simulado en macOS).

## Buscar en la carpeta de trabajo (`workspace.glob` y `workspace.grep`, rama `feature/workspace-search`, tramo B5)

Dos lecturas más del servidor `workspace`, por regla y sin caja como `read` y `list`, en `/plan` y en `/agent`; no hay orden de la CLI. Runbook: [`docs/runbook/workspace-tools.md`](docs/runbook/workspace-tools.md) («Buscar»).

Lo que garantiza:

- **El mismo confinamiento que `read`, con el mismo código.** `path` pasa la forma, el camino real y las reglas de nombre de `read`. El recorrido no sigue enlaces ni uniones, no entra en un componente prohibido (`.git`, `.ssh`, …) y no lista ni abre un nombre prohibido (`.env`, `*.pem`, …); los cuenta por su código.
- **Lo que `read` no lee, `grep` no lo busca.** Cada fichero pasa por `read_located` y `decode_checked`: con una credencial de forma conocida, binario, de más de 256 KiB, con un segundo enlace duro o cambiado al abrirlo, se salta y se cuenta, nunca se cita. Así el patrón no sirve de oráculo sobre una credencial conocida. Cada línea citada pasa por la misma conversión a visible, redacción y corte que una de `read`.
- **Topes.** 5 000 entradas recorridas, 200 ficheros, 2 000 ficheros y 8 MiB leídos, 100 coincidencias, líneas de 300 caracteres, 16 KiB de salida y 5 s; la respuesta dice cuál se alcanzó y cuántos resultados más se vieron.
- **Un patrón no puede colgar la sesión.** La expresión regular se busca en un proceso de Python aparte (`-I -S`, sin shell), que solo recibe las líneas ya leídas y devuelve números de línea. Si tarda más de 1 s con un fichero, se mata y la llamada se rechaza (`pattern_too_slow`). `re` no suelta el GIL ni tiene plazo: un hilo no habría bastado. El proceso arranca sin las variables del harness (solo `SYSTEMROOT`). Además se limita a sí mismo: sale a los 3 s de una búsqueda o a los 15 s de espera, con un temporizador que no necesita el GIL, y donde existe `resource` el sistema lo mata pasados 15 s de procesador. Al salir el harness, `atexit` mata los que sigan vivos.
- **Un nombre con credencial no se adivina.** Un fichero o carpeta cuyo nombre tiene una credencial de forma conocida se salta y se cuenta (`credential_in_name`) antes de compararlo con el patrón; si no, `glob` revelaría el nombre carácter a carácter aunque lo mostrara redactado.
- **Envío y auditoría como `read`.** Con `/workspace send off` no sale nada de una búsqueda, tampoco un rechazo. La auditoría (`tool_calls` y `workspace_events`, migración 016 con los tres códigos nuevos) guarda el código y la ruta como HMAC; el patrón va solo dentro del HMAC de los argumentos.

Lo que **no** garantiza:

- **`.gitignore`.** No se interpreta: una carpeta con `node_modules` gasta el tope de entradas; se busca en una subcarpeta con `path`.
- **Carreras con otro proceso, en Windows.** Cada carpeta se lista solo si sigue siendo la que se comprobó. En macOS y Linux se lista por un descriptor abierto sin seguir enlaces; en Windows, un enlace puesto y quitado dentro del propio listado puede hacer que se listen nombres de fuera, nunca su texto (deuda conocida 19).
- **Un harness muerto de golpe.** Sin `atexit`, el proceso que busca vive hasta su propio tope: hasta 3 s de un núcleo (deuda conocida 19).
- **Windows.** NOT RUN: el arranque del proceso que busca, su muerte y sus topes propios.

## Ejecutar órdenes en la carpeta de trabajo (`/run`, rama `feature/code-run`, corte 13)

**Una orden aprobada corre con tu cuenta y SIN sandbox.** Puede leer, cambiar y borrar tus ficheros, usar la red y lanzar procesos. **Tus credenciales en disco no están protegidas:** con `HOME` en el entorno, la orden lee `~/.ssh`, `~/.aws`, `~/.npmrc`, `~/.netrc`, `~/.gitconfig` y, en macOS, el llavero con `security`. Que el entorno no lleve tokens no quiere decir que tus credenciales estén a salvo. `pytest`, `npm test` o `make` ejecutan el código de la carpeta, que el modelo puede haber escrito en esta sesión: aprobar la orden aprueba ese código también. La caja lo dice en cada ejecución. Runbook: [`docs/runbook/workspace-tools.md`](docs/runbook/workspace-tools.md) («Ejecutar una orden (code-run)»).

Lo que el harness garantiza:

- **Solo tú la apruebas.** `/run [--cwd DIR] [--timeout S] PROGRAMA [ARG ...]`, tecleada entera (`/ru` y `/r` no la ejecutan), o un paso `workspace.run` que el agente (un mensaje normal o `/agent`) propone: la **misma caja**, que dice «the model's plan X, step 1 (a proposal: you decide)». Una respuesta que no es un plan, la salida de otra orden, el contenido de un fichero o un plan de `/plan` no ejecutan nada (en plan mode `run` no está en el catálogo: `tool_not_allowed`).
- **El agente, una orden por turno.** Un plan con una orden solo tiene esa orden (`mixed_plan`): ni lecturas ni cambios en el mismo turno, ni dos órdenes. Como mucho 5 órdenes por mensaje (`run_limit`). Una orden que rechazaste (el mismo programa real, palabras y carpeta) no se vuelve a pedir: el bucle para sin caja. Tus rechazos de cambios y de órdenes cuentan juntos; tras 2, el siguiente para el bucle. Una caja sin respuesta para el bucle.
- **Adónde va la salida.** Con `/run`, a ningún sitio. Con el agente, la caja dice «its output is sent to <proveedor> as data in the next turn of this loop; a command can read any file your account can, including ones the harness itself never reads»: vuelve en el turno siguiente como datos (código de salida, duración, motivo de parada y la salida acotada y redactada, con las rutas absolutas como `<path>`; una URL o una orden con barra como `/run` no son rutas). Con `/workspace send off` la caja dice que se retiene, tú la ves y el bucle para sin enviar nada, y la línea del plan no promete la vuelta siguiente.
- **Lo que el harness nunca lee y una orden (de mejor esfuerzo, no un control).** Una orden aprobada puede leer `.env`, las claves y `~/.ssh` como cualquier programa tuyo: las reglas de lectura son del harness, no de la orden. Dos defensas: (1) una orden **del modelo** cuya palabra (también tras `=`, `:`, `,` o `@`) o carpeta nombra un fichero que el harness nunca lee, o es un patrón con `*`, `?` o `[` o una expresión regular (`find -regex '.+/.+nv'`) que **puede** nombrar uno (`.e*`, `*.pem`, `*`), se rechaza antes de la caja (`denied_name_in_argv`), y el modelo lo recibe como dato; tecleada por ti con `/run`, corre y la caja lo dice (`names:`). (2) **Cada línea** de una salida que parece llevar una credencial **no se envía**: se cambia por `[withheld: looked like a credential]` y el resto vuelve. Los colores y enlaces de terminal (`grep --color`, `pytest --color`) se quitan antes de mirarla. Cuenta como credencial una forma conocida, un nombre que lo parece (`password`, `secret`, `token`, `credential`, `apikey` dentro del nombre, como en `PGPASSWORD`; las palabras `pw`, `pwd`, `pin`, `dsn`, `creds` y las que acaban en `pass`, como `DBPASS`; `KEY` o `…_KEY`) con un valor que lo parece (no vacío, no `<…>`, `***`, `None`, un número pequeño ni un nombre de constante como `PASSWORD`), una URL con usuario y contraseña o con un token como usuario, una línea de `.netrc`, el token de `Authorization: <esquema> <token>`/`Bearer`, una cookie (`Set-Cookie: sid=…`), `--password valor` con espacio, `mysql -pvalor`, un valor de solo letras tras un nombre de contraseña (`password: correcthorse`, pero no `Password: incorrect`), un hexadecimal suelto de 32 caracteres o más (no un id de git de 40) y un bloque base64 o hexadecimal largo en una línea con asignación (no un `sha512-…`). Con una clave privada o más de 5 líneas así, **toda** la salida se retiene: el modelo recibe el código de salida, la duración y «output withheld: it looked like it contains credentials (N lines)». En los dos casos tú ves la salida entera aquí y una línea `withheld from <proveedor>: …` te dice qué no se envió y por qué. **Lo que no ven, de más a menos probable:** una lectura recursiva o con comodín que hace el propio programa (`grep -r password .`, `find . -exec cat {} ;` sin nombrar el fichero, `tar czf - .`, `cp -r . /tmp/x`, `rg`, `git grep`), un nombre armado al correr (`python -c "open('.e'+'nv')"`, una variable de entorno), un script de la carpeta que lee el fichero, un homoglifo (una letra cirílica en `.env`), un secreto corto sin nombre delante, una clave sin marcas de forma desconocida o partida entre stdout y stderr, el valor en la línea siguiente a su nombre (YAML, JSON partido), XML (`<password>…</password>`) y las líneas de `.pgpass`. Y al revés: una salida normal puede quedar retenida en parte (una línea con algo que parece un secreto); el resto de la salida vuelve igual.
- **Lo que la caja enseña es todo lo aprobado.** En la pantalla completa la caja entera (cabecera, orden y detalles) es una región que se desplaza entre el título y los botones; Approve y el código tecleado solo valen cuando cada fila ha estado en la pantalla, a cualquier tamaño, y en una ventana demasiado pequeña Approve no se habilita. Vale para todas las cajas (orden, cambio, edición, deshacer, plan, envío y `/remember`).
- **Sin shell.** Las palabras llegan al programa tal cual; `$HOME`, `*.py` o `a;b` dentro de una palabra son texto. Un operador de shell como palabra suelta (`|`, `&&`, `>`, `;`…) se rechaza (`shell_syntax`), salvo el `;` que cierra una acción `-exec`/`-execdir`/`-ok`/`-okdir` de `find`, que es una palabra que lee `find`. Un espacio que no es U+0020 (U+00A0, U+2009, U+3000, el blanco braille U+2800…) se rechaza: parecería separar dos palabras.
- **Nombres rechazados: una comodidad, no un control.** Los shells (`sh`, `bash`, `zsh`, `dash`, `ksh`, `fish`, `csh`, `tcsh`, `cmd`, `powershell`, `pwsh`), las elevaciones (`sudo`, `doas`, `su`, `runas`), también tras un enlace con otro nombre, y un `.bat`/`.cmd` (Windows los ejecuta con `cmd.exe`) se rechazan por nombre (`program_refused`). Cualquier programa puede lanzar un shell o salir del grupo (`python -c …`, `perl -e`, `xargs`, `script`, `cscript`, `mshta`…) y una copia de `sh` con otro nombre no se ve: la caja lo dice.
- **El programa que se ve es el que corre.** Un nombre se busca a mano en las entradas absolutas del PATH que tenía la conversación al empezar, con el `PATHEXT` de entonces (nunca `shutil.which`, que en Windows prueba antes la carpeta actual y lee el `PATHEXT` vivo); lo encontrado está siempre en una de esas carpetas. Las filas de la caja muestran la ruta absoluta y, si es un enlace, el fichero real; se arranca esa ruta. Si el **fichero del programa** cambió desde la caja (dispositivo, inodo, tamaño, `mtime` y `ctime`), no corre (`executable_changed`). **Lo que no se liga:** los ficheros que el programa lee al correr. `/run python t.py` ejecuta `t.py` tal como esté al arrancar, aunque haya cambiado con la caja abierta; la caja lo avisa con una línea `files:` cuando una palabra nombra un fichero de la carpeta. Si el programa es de la carpeta, o lo escribió el harness en la sesión, o una palabra nombra una ruta fuera de la carpeta (también tras `=` o `@`; es un aviso aproximado), la caja añade una línea que lo dice.
- **Carpeta confinada.** La raíz de `/workspace` o una subcarpeta en relativo, con las reglas de las lecturas y sin enlaces (`cwd_outside`, `cwd_not_found`).
- **Entorno por lista blanca.** Solo las variables básicas (las de la lista MCP) y el locale, más `TERM=dumb`, `NO_COLOR=1`, `GIT_TERMINAL_PROMPT=0` y `PYTHONDONTWRITEBYTECODE=1`. Ni tokens, ni proxies, ni `HARNESS_*`, ni `VIRTUAL_ENV`, ni `PYTHONPATH`. La caja muestra los nombres, nunca los valores. `HOME` sí pasa, y con él los ficheros de credenciales de tu cuenta (arriba).
- **Una caja por ejecución,** ligada a un hash de lo que muestra (orden, programa y su identidad, carpeta, entorno, plazo, sesión y origen) y de un valor aleatorio de esa caja: el código de una caja no aprueba otra igual. Rechazar, no contestar, Ctrl+C, contestar tarde o un terminal no interactivo no ejecutan nada. No hay «permitir siempre». En la pantalla completa la cabecera va dentro de la región que se desplaza (arriba): una ruta larga o una ventana estrecha no esconden ninguna línea. Una orden rechazada se reconoce por el programa real, sus palabras y la carpeta resuelta.
- **Límites.** Plazo de 120 s por defecto (máximo 600 s). Al vencer, con Ctrl+C y también tras una salida limpia se termina **su grupo de procesos** (grupo en POSIX, Job Object en Windows). Un programa que salió del grupo (`setsid`, una doble bifurcación, un demonio) no se sigue y puede seguir vivo; la línea del resultado lo dice. stdin cerrado. Una orden a la vez (`workspace_busy`). Salida acotada por flujo: 2 KiB de cabeza y 6 KiB de cola, 120 líneas de 400 caracteres, con una marca de lo que no se muestra.
- **Salida como texto ajeno.** Se redacta la cabeza y la cola guardadas (una clave privada partida en líneas también). Una clave que cruza el corte entre las dos se enmascara hasta su línea END, y si la cabeza deja una clave abierta (también cuando el tope de 2 KiB corta la propia línea `-----BEGIN`), las líneas base64 con que empieza la cola también. Los invisibles y bidi se ven como `<U+XXXX>`, va con el prefijo `| ` y nunca se interpreta. Con `/run` se muestra y **no se envía** a ningún proveedor.
- **Qué se guarda en SQLite.** `tool_calls` y `workspace_runs` (migración 018): el nombre del programa solo si es un nombre simple, argv y carpeta como HMAC con la clave local, tamaños, código de salida, motivo de parada y duración. Nunca una palabra, una ruta ni la salida. Una ejecución que deja `running` un harness muerto pasa a `uncertain` y no se repite.

Lo que **no** garantiza (deuda conocida 20):

- **Aislamiento.** No hay sandbox, ni red bloqueada, ni límite de memoria o CPU.
- **Procesos que se escapan.** Un proceso que llama a `setsid` o se demoniza sale del grupo y sobrevive. Si el propio harness muere, en POSIX nadie termina el grupo de la orden.
- **Windows.** NOT RUN: el Job Object, la búsqueda con `PATHEXT` (simulada en macOS), la decodificación con CRLF y la identidad del programa (allí `st_ctime` es la hora de creación: una reescritura en el sitio que conserva tamaño y `mtime` no se ve) no se han ejecutado allí.

## Copiar lo que se muestra (`/copy` y la selección con el ratón, `shell-tui` D7)

Es el único proceso que la conversación arranca fuera de `/run`, y sin caja, porque lo pide la persona y solo lleva texto que ya está en su pantalla (saneado y enmascarado). `tests/security/test_workspace_run_structure.py` lo fija.

- **Qué programa.** Solo uno de cuatro, cada uno desde su sitio:
  - `pbcopy`, solo como `/usr/bin/pbcopy`;
  - `clip`, solo como `<SYSTEMROOT>\System32\clip.exe`, con el `SYSTEMROOT` absoluto que había al arrancar;
  - `wl-copy` y `xclip`, por su nombre exacto en las entradas absolutas del PATH que había al arrancar.

  Nunca `shutil.which` ni la carpeta actual, nunca un `.bat` o `.cmd`, y nunca un programa dentro de la carpeta donde se arrancó `chat` ni de la carpeta de trabajo (también por su ruta real). Una herramienta ajena al sistema no puede ganar: en Windows `/usr/bin/pbcopy` no es una ruta absoluta, y macOS no tiene `SYSTEMROOT`.
- **Cómo corre.** Sin shell. Solo el programa y los argumentos fijos de la tabla, con el texto por la entrada estándar. La salida estándar y la de error se descartan, y el plazo es de 3 s.
- **Qué entorno.** Una lista blanca tomada al arrancar: `HOME`, `LANG`, `LC_*`, `DISPLAY`, `XAUTHORITY`, `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR`, `SYSTEMROOT`, `WINDIR` y el PATH reducido a sus entradas absolutas. Ningún token ni `HARNESS_*`.
- **Si no hay herramienta.** El texto va a un fichero 0600 en `HARNESS_DATA_DIR/copies/<sesión>/`, de hasta 8 Mi caracteres; si se corta, la línea lo dice. Si `copies/` o la carpeta de la sesión es un enlace, no se escribe. Por OSC 52 a la terminal solo salen hasta 100 000 caracteres, y nunca con `/copy file`.
- **Lo que no garantiza.** Lo que hace la herramienta con el portapapeles, y que otro programa de tu sesión lo lea después. `clip` en Windows: NOT RUN.

## Matriz SEC y deuda conocida

Qué propiedad de seguridad (SEC-01..SEC-17) prueba qué test, con su control negativo y sus límites, está en [`docs/security/sec-matrix.md`](docs/security/sec-matrix.md); `scripts/verify.sh` comprueba que lo que cita existe. Lo que no se hace o no se prueba, con su decisión, está en [`docs/security/known-debt.md`](docs/security/known-debt.md).

## Perfil dedicado de Edge (Copilot Web)

Estado (2026-11-27): el proveedor de Copilot Web está en `develop` (no en `main` ni en la versión 0.2.1), probado contra la página real solo en macOS. En Windows, los tests que lanzan Edge no se han ejecutado (NOT RUN).

El harness lanza Edge con su sandbox activado y sin las opciones de Playwright que solo apagan protecciones de fondo (bloqueo de ventanas emergentes, actualización de componentes y de listas de protección). Coste medido (macOS, Edge 158): con la red en segundo plano activa, Edge tarda unos 10 s en cerrarse en cada pregunta con `ask` (en una conversación de `main.py chat`, una vez al salir), frente a 0,1 s con `--disable-background-networking`. Volver a poner esa opción ahorra ese tiempo, pero Edge deja de actualizar en segundo plano sus listas de protección. Lo decide Wilson. Dos opciones predeterminadas de Playwright se mantienen por decisión de Wilson (2026-11-25), para conservar la sesión iniciada: `--password-store=basic` y `--use-mock-keychain`. En macOS hacen que las cookies del perfil dedicado, y con ellas la sesión de Copilot, se cifren con una clave fija en vez de con el llavero del sistema. Consecuencia: **quien pueda leer el directorio del perfil puede descifrar las cookies de sesión y usar la sesión**. Por eso:

- Mantén `HARNESS_DATA_DIR` (el perfil está en `HARNESS_DATA_DIR/edge-profile`) en un disco local, legible solo por tu usuario, y fuera de copias de seguridad compartidas y de carpetas sincronizadas.
- En macOS y Linux, el harness crea el directorio de datos, la base de datos (con sus `-wal` y `-shm`), los bloqueos y `copilot/login.json` solo para su dueño (0700/0600; revisión de seguridad del 2026-11-27). Un directorio o fichero que ya existía conserva sus permisos: si el tuyo se creó antes, estréchalo tú (`chmod -R go-rwx` sobre `HARNESS_DATA_DIR`). En Windows esos modos no se usan y el harness no fija ACL: lo creado hereda los permisos de la carpeta padre.
- El harness crea el directorio del perfil con permisos solo para su dueño (0700) y estrecha a 0700 uno suyo que ya existiera. Eso no protege de otro proceso que corra con tu mismo usuario.
- En Windows no aplica la clave fija: el cifrado usa DPAPI, y el directorio hereda las ACL de su carpeta padre.

**Qué queda en disco (precisión del 2026-11-26).** La base de datos del harness no guarda preguntas ni respuestas de Copilot, y sus logs tampoco. **El perfil dedicado es un perfil de navegador**: Edge guarda en él su caché, IndexedDB, almacenamiento local, historial y cookies, y la página de Copilot puede dejar ahí el texto de las conversaciones. El harness no lo lee ni lo borra. Protege la carpeta del perfil como protegerías el perfil de tu navegador, y bórrala entera (con Edge cerrado) si quieres quitar lo que contiene; después hará falta `copilot login` otra vez.

La decisión se puede revisar cuando la sesión caduque y haya que iniciar sesión de nuevo de todas formas.

## Si algo se filtra

Un secreto publicado se da por comprometido aunque se borre el commit: primero se **revoca o rota**, después se limpia el historial. Para avisar de un problema de seguridad, usa los *security advisories* privados de GitHub en este repositorio, no un issue público.

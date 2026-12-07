# Runbook: Copilot Web, perfil dedicado y sonda

Este runbook es para ti, Wilson, en tu equipo y con tu login. Nada de lo que hagas aquí entra en el repo: las mediciones se quedan en `HARNESS_DATA_DIR` y lo único que copias de vuelta son los resúmenes que imprime la sonda.

**Para usar Copilot no hace falta medir nada.** La primera vez, `ai-harness` (la conversación) y `ai-harness login` solo abren Edge para iniciar sesión; pulsas Enter y se abre la conversación. No se envía ningún prompt de prueba. Si no termina con la sesión iniciada, la conversación no se abre ni usa el Mock. `copilot_web` es el proveedor por defecto (el Mock solo con `HARNESS_PROVIDER=mock`).

**Sin `ui.json`** el proveedor usa valores incorporados (`harness/providers/copilot_defaults.py`) y busca los controles en la página en cada pregunta, sin enviar nada: el cuadro de mensaje es el editor visible más grande (la regla de la sonda); envía con el botón que aparece o se activa al escribir, y si no hay, con Enter; tu primera pregunta muestra qué elemento es tu mensaje y cuál la respuesta, y la dirección tras la respuesta, dónde va el identificador. Lo aprendido (selectores y la forma de la dirección, nunca un valor) queda en `copilot/learned.json`. Una respuesta termina tras **10 s** sin cambiar el texto (más lento que con medición, pero nunca cortada). Una conversación nueva se abre en `HARNESS_COPILOT_URL`, sin botón de «nuevo chat»; funciona aunque la página caiga en `/home`. Si hay `ui.json` y la página que se ve es otra variante (otra cuenta), esa pregunta y las siguientes de la conversación buscan los controles en la página, sin avisos. Si no encuentra el cuadro de mensaje, el error lo dice en palabras simples y propone `ai-harness copilot structure` para adjuntar al aviso.

**Medir es una calibración de desarrollo** (más rápida al terminar cada respuesta, y necesaria para el modo de respuesta y la velocidad): `ai-harness copilot measure`, o desde un clon un solo camino: **`login` → `measure` → `login-state`**. La sonda encuentra sola los controles de Copilot (el de «nueva conversación» ya no es obligatorio: sin él abre la dirección configurada); codegen solo hace falta si ella te pide un control concreto (anexo). La sonda vive en `harness/probe/`; `scripts/copilot_probe.py` solo la llama, para los pasos sueltos de abajo.

## Qué hace la sonda y qué no

- Abre **Microsoft Edge instalado** con un **perfil dedicado** al harness, nunca con tu perfil personal ni con el de trabajo habitual.
- Envía **solo prompts sintéticos fijos** que lleva en el código (pedir «OK», contar hasta 60 o 300, una lista con código, cada uno con un marcador `ZQX-END-n`, y rellenos sin sentido de 2 000 a 32 000 caracteres que piden `LEN-OK`). No acepta un prompt tuyo por ningún sitio.
- **Deja conversaciones sintéticas en tu historial** (unas cinco). Puedes borrarlas a mano.
- Guarda en `HARNESS_DATA_DIR/copilot/` localizadores de controles, la *forma* de la URL de una conversación (dónde va el identificador, nunca el identificador), hosts del login, recuentos, tiempos y sí/no. **No** guarda la URL, tu cuenta, títulos ni respuestas, y no hace capturas, trazas, HAR ni vídeo.
- **Nunca escribe tu usuario ni tu contraseña**: el login lo haces tú en la ventana de Edge.

## 0. Preparación (una vez por terminal)

Edge instalado con el instalador normal. **No ejecutes `playwright install`**: sobrescribe el Edge del sistema. En la raíz del repo, `uv sync`. Todos los comandos se ejecutan desde la raíz del repo.

Elige una carpeta de datos **fuera del repo** y la URL del chat de Copilot. `https://copilot.cloud.microsoft/chat` es la dirección pública del chat de Microsoft 365 Copilot y sirve de ejemplo; si en tu empresa entras por otra, usa esa. **Pon la ruta del chat, no la raíz del host**: la raíz (`https://copilot.cloud.microsoft/`) enseña la portada de invitado, con su propio cuadro de preguntas y un botón de iniciar sesión, aunque la sesión sea válida (comprobado en macOS el 2026-11-24). Sin `HARNESS_COPILOT_URL`, la sonda y `ai-harness` usan esa dirección pública del chat; la variable sigue mandando.

PowerShell (Windows):

```powershell
$env:HARNESS_DATA_DIR = "$HOME\ai-harness-data"
$env:HARNESS_COPILOT_URL = 'https://copilot.cloud.microsoft/chat'
```

POSIX (macOS):

```sh
export HARNESS_DATA_DIR="$HOME/ai-harness-data"
export HARNESS_COPILOT_URL='https://copilot.cloud.microsoft/chat'
```

No actives `DEBUG=pw:api`: Playwright escribiría en la terminal textos de la página.

## 1. Login a mano

```powershell
uv run python scripts/copilot_probe.py login
```

(Igual en macOS.) Se abre Edge con el perfil dedicado (`HARNESS_DATA_DIR/edge-profile`). Inicia sesión: cuenta, contraseña, MFA. **Si pregunta «¿Mantener la sesión iniciada?», responde Sí**: si no, la sesión se pierde al cerrar Edge y el paso 2 verá la página de invitado. Cuando veas Copilot listo para escribir, vuelve a la terminal y pulsa **Enter**.

El resumen trae una línea `ready page:` sobre la página donde pulsaste Enter, con `ready path`: la primera parte de la ruta (`/chat`), nunca un identificador. Si dice `on configured host no`, Copilot quedó listo en otro host: pon en `HARNESS_COPILOT_URL` esa dirección (esquema, host y ruta, **sin** identificadores ni lo que va tras `?`) y repite este paso. Si `signed-out hints` no es 0, esa página aún ofrece iniciar sesión.

**Si un paso dice «opens Copilot's guest page»**: la URL configurada lleva a la portada de invitado. Si ya iniciaste sesión, el mensaje propone la dirección del chat (`set HARNESS_COPILOT_URL=…/chat`), tomada de la ruta donde Copilot quedó listo en el último `login`; ponla y repite el paso. Si no iniciaste sesión, repite el paso 1. El comando del producto `copilot login` hace la misma comprobación: si Copilot quedó listo en otra ruta, vuelve a abrir la URL configurada y, si es la portada de invitado, termina con ese mensaje (la sesión queda guardada).

Si el resumen dice `P1 controllable: no`, Edge no se deja controlar en tu equipo: para ahí y pégame el resumen. `not measured` significa que lo interrumpiste antes de medirlo: repite el paso.

## 2. Medir

```powershell
uv run python scripts/copilot_probe.py measure
```

Sin que toques nada:

1. **Encuentra los controles** (la primera vez): abre Copilot, escribe el prompt fijo 1 en el editor y lo envía con Enter; mira qué elemento repite tu mensaje, cuál contiene la respuesta, qué controles aparecen y desaparecen mientras responde, y comprueba con el prompt fijo 2 que cuenta bien los turnos. Después prueba el botón de nueva conversación y solo lo acepta si deja el hilo vacío y cambia la URL. Son **2 envíos**; lo guarda en `discovered.json` y no lo repite en siguientes `measure`.
2. **Mide**: tres conversaciones nuevas con 4 prompts fijos cada una (**12 envíos**), comparando cada señal de fin de respuesta con el momento real en que la respuesta deja de cambiar; vuelve a abrir cada conversación tras cerrar Edge; y prueba tamaños de prompt (hasta 4 envíos).

Calcula **entre 10 y 20 minutos**. Puedes mirar, pero no escribas ni pulses en esa ventana. Para abortar, `Ctrl+C`: Edge se cierra y el resultado queda marcado `INTERRUPTED`.

Si la sonda dice que **no encontró** algo, nombra cada control que falta con una línea de qué hacer. Haz solo eso (anexo) y repite `measure`: no vuelve a descubrir lo demás. Si dice que la página **parece sin sesión** (ofrece iniciar sesión), no ha escrito nada: repite el paso 1.

## 3. Cómo se ve un login vencido

```powershell
uv run python scripts/copilot_probe.py login-state
```

Abre Edge con un **perfil temporal vacío**. **No inicies sesión**: solo mira por qué hosts pasa la navegación. Luego cierra Edge y borra ese perfil. Con `measure` y `login-state` completos, la sonda escribe `ui.json`, que usará el proveedor.

Después, `uv run python main.py copilot login` es el login del día a día: abre Edge y se cierra solo cuando Copilot está listo.

## 4. Qué me pegas de vuelta

Solo los bloques entre `---- copilot probe summary (paste only this) ----` y `---- end of summary ----` de los pasos 1, 2 y 3. Llevan recuentos, tiempos, sí/no y tipos de localizador; ningún selector, URL ni texto. Léelos antes de pegarlos.

**No** pegues: `candidates.json`, `discovered.json`, `ui.json`, los `probe-*.json`, los `structure-*.txt`, la URL ni capturas.

## Problemas frecuentes

| Mensaje | Qué hacer |
|---|---|
| `the page looks signed out` | Repite el paso 1 y elige mantener la sesión iniciada. Si además dice `opens Copilot's guest page`, pon la dirección que propone. |
| `measure` termina con `missing: max_prompt_chars` | `uv run python scripts/copilot_probe.py sizes` mide solo los tamaños (hasta 4 envíos), sin repetir los 12 envíos. |
| `discovery could not find: …` | Anexo, solo para lo que nombra. |
| `the harness browser is in use by another command` | Otro comando del harness tiene el navegador abierto. Espera. |
| `the dedicated Edge profile is already open in another Edge window` | Cierra la ventana de Edge que usa el perfil dedicado (codegen u otra) y repite. El harness no cierra ventanas que no abrió. |
| `... is not an ai-harness Edge profile` | `HARNESS_EDGE_PROFILE` apunta a una carpeta que no es del harness. |
| `... could be committed` | `HARNESS_DATA_DIR` está dentro de un repo Git y no ignorado. Cámbialo. |
| `the Copilot page was not ready in time` | Sesión caducada: paso 1. |
| Edge se abre pero cada pestaña muestra un error de página («Vaya…», código de error del proceso), o `could not be started` al lanzar | El harness lanza Edge **con su sandbox activado** (antes Playwright lo desactivaba y Edge avisaba de una opción no admitida). Comprobado solo en macOS: en Windows una política de la empresa o un antivirus podrían impedir el sandbox. No lo desactives tú: para ahí y pégame el resumen o el mensaje. |
| ¿Quién puede usar la sesión guardada? | En macOS, cualquiera que pueda leer la carpeta del perfil dedicado: Playwright guarda las cookies con una clave fija, no con el llavero (`--password-store=basic`, `--use-mock-keychain`; se mantienen por tu decisión del 2026-11-25 para no perder la sesión, ver `SECURITY.md`). Quien lea esa carpeta puede descifrar las cookies y usar tu sesión. Mantén `HARNESS_DATA_DIR` en un disco local, legible solo por tu usuario y fuera de carpetas sincronizadas. El harness deja la carpeta del perfil en permisos 0700 (solo tu usuario). En Windows la clave fija no aplica (DPAPI). |
| La interfaz de Copilot cambió y `measure` falla | `uv run python scripts/copilot_probe.py discover` vuelve a encontrar los controles (2 envíos). |

Para diagnosticar sin enviar nada, `uv run python scripts/copilot_probe.py structure` guarda en `HARNESS_DATA_DIR/copilot/structure-*.txt` la estructura de la página **sin ningún texto** (etiquetas, roles, atributos con valores sustituidos por su longitud) y en el resumen cuenta editores, botones, diálogos y marcas de página sin sesión.

## Anexo: si la detección automática falla

Solo para el control que la sonda nombró. Cierra antes cualquier Edge con el perfil dedicado.

PowerShell:

```powershell
uv run playwright codegen --channel msedge --target python `
  --user-data-dir "$env:HARNESS_DATA_DIR\edge-profile" --output "$env:HARNESS_DATA_DIR\copilot\codegen.py" $env:HARNESS_COPILOT_URL
```

POSIX:

```sh
uv run playwright codegen --channel msedge --target python \
  --user-data-dir "$HARNESS_DATA_DIR/edge-profile" --output "$HARNESS_DATA_DIR/copilot/codegen.py" "$HARNESS_COPILOT_URL"
```

No añadas `--save-har` ni `--save-storage`. Con **Pick locator** del Inspector pasa el ratón por el control y copia el localizador. No pulses en la barra lateral ni en tu cuenta. Cierra Edge y el Inspector.

Escribe **solo esa entrada** en `HARNESS_DATA_DIR/copilot/candidates.json`; lo demás sigue saliendo de `discovered.json`. Ejemplo con valores inventados:

```json
{"new_conversation": {"role": "button", "name": "Nuevo chat", "exact": true}}
```

| Codegen imprime | En `candidates.json` |
|---|---|
| `get_by_role("button", name="Enviar")` | `{"role": "button", "name": "Enviar", "exact": true}` |
| `get_by_test_id("algo")` | `{"test_id": "algo"}` |
| `get_by_label("Mensaje")` | `{"label": "Mensaje"}` |
| `get_by_placeholder("Escribe")` | `{"placeholder": "Escribe"}` |
| `locator("css")` | `{"css": "css"}` |

Nombres de entrada: `composer` (editor), `send` (botón de enviar; con `"send_with": "enter"` no hace falta), `new_conversation`, `user_turn` (debe marcar **todos** tus mensajes), `assistant_turn` (**todas** las respuestas), y opcionales `stop`, `response_done_control` (dentro de la respuesta), `busy_region`, `login_indicator`. **Nunca** pongas en un localizador texto de una respuesta, un título de conversación, tu nombre, tu correo, el nombre de la empresa ni la URL; los nombres de controles («Enviar», «Copiar») sí valen. Una entrada mal escrita hace que la sonda se niegue y diga cuál.

## 5. Preguntar a Copilot desde el harness

Requisitos: los pasos 0 a 2 hechos en esta máquina (perfil con la sesión iniciada y `ui.json` completo en `HARNESS_DATA_DIR/copilot/`). Cada `ask` abre una ventana de Edge con el perfil dedicado, escribe la pregunta, espera la respuesta, la imprime y cierra **solo esa** ventana. No toques esa ventana mientras trabaja; tu Edge personal no se toca.

POSIX (macOS), en la misma terminal del paso 0:

```sh
export HARNESS_PROVIDER=copilot_web
export HARNESS_REQUEST_TIMEOUT_S=60     # opcional; la sonda propone un valor (paso 2)
uv run python main.py session create "Prueba Copilot"
# copia el identificador que imprime:
uv run python main.py ask SESSION_ID "Responde solo con la palabra ALFA."
uv run python main.py history SESSION_ID
```

PowerShell (Windows):

```powershell
$env:HARNESS_PROVIDER = "copilot_web"
$env:HARNESS_REQUEST_TIMEOUT_S = "60"
uv run python main.py session create "Prueba Copilot"
uv run python main.py ask SESSION_ID "Responde solo con la palabra ALFA."
uv run python main.py history SESSION_ID
```

**Segundo proceso, misma conversación:** abre otra terminal, repite las variables del paso 0 y `HARNESS_PROVIDER`, y pregunta en la misma sesión:

```sh
uv run python main.py ask SESSION_ID "Responde solo con la palabra BETA."
```

La pregunta llega a la misma conversación de Copilot (lo verás en Edge). La primera pregunta de una sesión tarda unos segundos más que la respuesta: Copilot asigna el identificador de la conversación después de responder, y el harness lo espera hasta 10 s.

Qué significa cada resultado:

| Lo que ves | Qué pasó y qué hacer |
|---|---|
| La respuesta por stdout, código 0 | `completed`. |
| `ended as authentication_required` | La sesión de Copilot caducó. No se escribió nada. `uv run python main.py copilot login`, inicia sesión y repite la pregunta. |
| `ended as uncertain` | La pregunta salió y la respuesta no terminó a tiempo (o se cerró Edge). **No se reenvía nunca.** Mírala en Edge. La siguiente pregunta de esa sesión avisa si la conversación tiene más turnos de los completados. |
| `ended as failed: probably not sent: the page still holds the prompt and shows no question after two key presses. Look at the Edge window: …` | El harness pulsó enviar (dos veces como mucho), en la página no apareció la pregunta, y el editor en el que escribió sigue en la página con el prompt exacto y aceptando la pulsación: **parece que no salió**, pero una página que lo envía sin mostrar nada en 8 s se ve igual. La sesión sigue igual y lo dice en segundos, no al final del plazo. **Mira Edge antes de repetir:** si tu mensaje no está, repítelo (en un bucle `/agent`, repetir el comando vuelve a empezar el bucle entero desde el turno 1); si está, no lo repitas: su respuesta queda en Edge. La pestaña no se reutiliza: la siguiente pregunta recarga. Si se repite a menudo, mira en Edge si la página tarda en volver a estar lista tras una respuesta y avísame con la hora. |
| `warning: the key press seemed lost … it was pressed once more` | La primera pulsación parecía perdida (sin pregunta en la página y con el prompt aún en el editor) y se pulsó una vez más; la respuesta que sigue es la de esa pregunta, enviada una sola vez. |
| `ended as uncertain: no question appeared on the page within 30 s of sending, and the editor no longer holds the prompt as typed` | El editor se vació pero la pregunta no apareció: puede que haya llegado o no. **No se reenvía.** Mira en Edge: si tu último mensaje no está, no llegó y puedes repetirlo; si está, la respuesta queda en Edge. |
| `ended as failed: … not ready to send within 5 s` | Tras escribir, la página no dejó enviar a tiempo (el botón de enviar oculto o desactivado, o el editor perdió el prompt dos veces). No se envió nada. Repite. |
| `ended as timeout` … `not ready in time` | La página no estuvo lista a tiempo; no se envió nada y la sesión sigue igual. Repite; si persiste, paso 1. |
| `ended as failed` … `Create a new session` | La conversación de la sesión ya no existe en Copilot. No se envió nada y la sesión queda `closed`. Crea una sesión nueva. |
| `session … is closed` | Esa sesión ya no acepta preguntas. Crea una nueva. |
| `warning: … identifier did not reach the address in time` | Copilot respondió, pero la sesión se quedó sin conversación; la siguiente pregunta empezará otra, sin el contexto. |
| `the prompt has N characters; the most Copilot takes here is M` | Prompt demasiado largo. No se abrió Edge ni se registró nada. |
| `the harness browser is in use by another command` | Otro `ask` tiene Edge abierto: espera y repite. |
| `the response mode … could not be confirmed on the page` | El selector no mostró el modo pedido. No se escribió ni se envió nada. Repite; si persiste, vuelve a medir el selector (`response-mode`, abajo) o usa `/mode auto`. |
| `Copilot cannot set the response mode … yet` | Falta medir el selector. No se registró nada. `copilot_probe.py response-mode`. |
| `the page changed its conversation while the response mode was set` | Elegir el modo cambió de conversación. No se escribió nada y la sesión conserva la suya. |
| `the list of response modes stayed open` | La lista de modos no se cerró. No se escribió nada, en ningún modo. Ciérrala en Edge y repite; si persiste, vuelve a medir el selector. |
| `… resolves to another control of the page` | El selector medido apunta al editor o a un botón de enviar, parar o chat nuevo. No se hizo clic. En `auto` solo avisa; en `quick`/`deep` falla. Vuelve a medir el selector. |
| `did not finish … the harness stopped itself` (código 124) | Último recurso: algo bloqueó el proceso más allá del plazo y de su limpieza. El comando siguiente deja esa pregunta en `uncertain`; nada se reenvía. |

`history` de una sesión de Copilot muestra el identificador de su conversación y, por solicitud, su estado y su hora (UTC), **sin texto**: la base de datos del harness no guarda preguntas ni respuestas de Copilot. El perfil dedicado es un perfil de navegador: Edge guarda en él caché, IndexedDB, historial y cookies, y ahí puede quedar texto de las conversaciones (ver `SECURITY.md`, «Qué queda en disco»).

Desde el 2026-11-26, `ui.json` admite `locators.code_language` (`css` o `test_id`): el elemento de la cabecera de un bloque de código que lleva la etiqueta del lenguaje. Sin él, los bloques de código salen sin lenguaje y un Skill que espera un bloque `json` no lo encuentra. Lo mide la sonda sin enviar nada, sobre una sesión cuya conversación ya muestra un bloque de código (por ejemplo, la de una pregunta que pidió un bloque `json`):

```
uv run python scripts/copilot_probe.py code-language --session SESSION_ID
```

Busca por estructura el elemento con `data-testid` que lleva la etiqueta de cada bloque, comprueba que con él el bloque sale con lenguaje y sin él sin lenguaje, y lo añade a `ui.json` (el anterior queda como `ui-<fecha>.json`). Un `measure` posterior lo conserva. Sin bloque de código en esa conversación, termina con `missing: code_language` y no cambia nada.

### Modo de respuesta: medir el selector (sin enviar nada)

Desde el 2026-11-27, `ui.json` admite `response_mode`: el selector del modo de respuesta de la página (automático, rápido, profundo). Sin él, `/mode quick` y `/mode deep` se rechazan y `auto` deja la página como está. Lo mide la sonda **con la persona** y **sin enviar nada**; necesita el perfil con la sesión iniciada (pasos 0 y 1):

```sh
uv run python scripts/copilot_probe.py response-mode
```

1. Se abre Edge con el perfil dedicado en la dirección configurada (un chat nuevo).
2. La sonda pide: abre el selector del modo de respuesta **sin elegir nada** y pulsa Enter en la terminal.
3. Lista las opciones que ve (su nombre accesible y su rol) y pregunta, con un número, cuál es `auto`, cuál `quick` y cuál `deep` (Enter si no existe). Solo lee dígitos.
4. Elige cada modo, lo relee de la página de las dos formas posibles (la etiqueta del botón o la opción marcada) y se queda con la que acierta siempre. Al final deja la página en el modo en que estaba.
5. Si todo se confirmó, añade `response_mode` a `ui.json` (el anterior queda como `ui-<fecha>.json`); un `measure` posterior lo conserva.

Qué guarda (en `HARNESS_DATA_DIR/copilot/`, nunca en el repo): el localizador del botón que abre el selector (`data-testid`, o rol y nombre accesible), de cada opción su rol y su nombre accesible (cortado a 60 caracteres), qué opción es cada modo, cómo se lee el modo actual, y si elegir un modo cambió la dirección o los turnos (debe ser «no»). Ningún otro texto de la página, ninguna cuenta.

El resumen dice `response mode: confirmed auto, quick, deep` (o los que existan) y `left as found: yes`. Si dice `not confirmed with any locator of the opener`, escribe a mano en `candidates.json` una entrada `response_mode_trigger` con el localizador del botón (codegen, anexo) y repite. Si dice `choosing a mode changed the conversation`, no se escribe nada: el harness no puede usar ese selector sin cambiar de conversación. Tampoco se escribe nada si la página no quedó en el modo en que estaba (`left as found: no`), si el modo de partida no es uno de los que mapeaste (`the starting mode is not among the mapped ones`) o si aún no hay `ui.json` (`measure first`): sin los turnos medidos no se puede comprobar la conversación. Una forma de leer el modo solo vale si lee otra cosa antes de elegir cada modo.

Después, en la conversación: `/mode deep` y una pregunta. En `history`, la solicitud dice `mode deep` (o `mode quick (asked deep)` si la página cambió de modo sola).

### Velocidad de cada pregunta: medir (`speed`, 12 + 3N envíos fijos)

Desde el 2026-11-27 el proveedor puede preguntar en la pestaña ya abierta sin recargarla y terminar una respuesta por una señal medida en lugar de esperar 4 s sin cambios. **Nada de eso actúa sin medirlo**: sin las entradas `tab_reuse` y `fast_end` en `ui.json`, todo va como antes. Además, la reutilización de la pestaña está **apagada por defecto** aunque esté medida: se enciende con `HARNESS_COPILOT_REUSE_TAB=on` (ver «Lo que la pestaña reutilizada no ve»). Se miden con un solo comando, con la sesión iniciada (pasos 0 y 1) y un `ui.json` completo (paso 2). Antes de enviar nada, la sonda dice cuántos envíos hará y espera a que pulses Enter (Ctrl+C sale sin enviar):

```sh
uv run python scripts/copilot_probe.py speed                                         # 27 envíos (29 con deep medido)
uv run python scripts/copilot_probe.py speed --questions 3                           # 21 envíos (23 con deep)
uv run python scripts/copilot_probe.py speed --rounds 1 --questions 2 --skip-headless # mínimo que aún escribe las reglas: 10 envíos (12 con deep)
```

1. **Reglas de fin (6 por ronda, `--rounds` 1 o 2; +2 en `deep`):** en cada ronda, seis prompts fijos en dos chats nuevos: los cuatro de `measure` en uno y, en otro corto para ellos solos (desde el 2026-11-29), uno que pide una respuesta larga por fases (tres párrafos, una tabla y un bloque de código) y uno que suele traer búsqueda web y citas. Los envíos son los mismos (10 en el mínimo). La sonda encuentra cada respuesta como el proveedor, con su misma función: la primera respuesta después del turno de usuario nuevo, nunca por cuántos turnos hay (una página que desmonta turnos antiguos mientras responde deja la cuenta igual). Si el selector de modo está medido y tiene `deep`, dos de ellos se envían otra vez en un chat en `deep`. Cada respuesta se muestrea y se vuelve a leer 5 s después de asentarse. Por cada señal estructural y ventana corta (500 y 1000 ms), la regla es **temprana** si se dispara antes del texto completo, si su señal vuelve a «ocupado» en cualquier momento después de dispararse, o si el texto que habría devuelto no es el de la lectura 5 s después. Vale **cuando aparece** (desde el 2026-11-28, D11 de `copilot-turn-speed`) si nunca se adelantó ni se disparó en un envío sin marcador (donde no se puede juzgar), y solo para los modos en que se cumplió en al menos la mitad de sus envíos y en los prompts 5 y 6 que ese modo envió; el resumen dice `valid when present (met k/n, early 0, …) in <modos>` o `not valid (…; <motivo>)`, con motivos como `auto: prompt 5 never met` o `deep: met on fewer than half`. En una pregunta en que la señal no aparece, el proveedor termina por la ventana de estabilidad, como sin la regla. Límite: si tras el fin por señal la respuesta sigue después de una pausa más larga que la ventana corta, con la señal ya libre, el proveedor no lo ve; por eso la sonda rechaza una regla que se adelanta así. Con `--only` nunca se propone ni se escribe, y la línea dice `(--only: not judged)`. `fast_end` guarda en qué modos se midió (`modes`) y en los demás modos la respuesta termina como antes.
2. **Variantes (N envíos cada una, `--questions` 2 a 5):** N preguntas fijas en un chat nuevo con las optimizaciones **apagadas**, N **encendidas** y N **encendidas sin ventana** (esta última se omite con `--skip-headless`; nunca escribe nada en `ui.json`). Si una variante falla, las siguientes no se ejecutan. Si en la variante encendida el proveedor detecta un fin temprano (ver abajo), `fast_end` no se escribe.

Qué guarda (`probe-speed-<fecha>.json`): duraciones por fase, camino, fin, recuentos y hashes; nunca texto, URL ni nombres. El resumen imprime la tabla por fases (mediana de las preguntas 2..N) de `off`, `on` y `headless`, `sends: X used of Y planned`, `early endings in the questions: N`, cuántos envíos cambiaron en la lectura de 5 s, y `headless: usable`, `headless: not usable (…)` o `headless: skipped`, con `n/a` en la tabla si no hay tiempo. En `ui.json` escribe solo lo confirmado (`to ui.json: fast_end, tab_reuse`) y quita lo que no. Un `measure` posterior conserva las dos entradas si los localizadores no cambiaron.

**Por qué un envío de las reglas no se asentó (`speed --only`, 2026-11-28).** Cada envío de las reglas imprime una línea `end send N (prompt P, modo): <fin> at T s` con el marcador (en el turno leído, en otro turno nuevo, con otros guiones), los turnos de asistente antes y después y `reply index vs turns before: ±k` (informativo: dónde quedó la respuesta respecto a la cuenta de antes; −1 = la página quitó un turno antiguo mientras respondía; `no reply` si no se leyó ninguna). Si la página quitó la respuesta entre encontrarla y leerla, se añade `reply moved while read: N`: esas lecturas cuentan como no leídas y la siguiente muestra la vuelve a buscar, sin esperar. El fin es `settled` (como siempre), `decoration` (el texto hasta el marcador lleva 20 s sin cambiar y solo cambia lo de después), `quiet` (el turno leído no tiene el marcador y en 30 s no cambió ni creció nada ni hay nada ocupado) o `deadline` (300 s). Si no fue `settled` o alguna regla no se cumplió, debajo salen cuándo cambió por última vez el texto del turno, su parte hasta el marcador y la lectura del proveedor, dónde fue el último cambio (antes o después del marcador, cuántos caracteres por segundo, y la ruta de etiquetas y roles del elemento, nunca su texto), el estado final de cada señal y cuándo cambió, y por qué no se cumplió cada regla. Si el envío no leyó ningún turno (`no new turn was read`), sale además `no new turn: user turns U (new one found: yes|no), assistant turns A` y, por cada elemento que sigue al turno de usuario (a su nivel y hasta dos niveles más arriba), `after the user turn, level L: <etiqueta[rol]> {nombres de atributos}: E elements, C chars, assistant turns in it T`: solo etiquetas (también las propias de la página), roles de la lista de WAI-ARIA, **nombres** de atributos (nunca sus valores ni clases) y recuentos; la sonda vuelve a comprobar cada parte y pone `<unsafe>` si no lo es. Con eso se ve si la respuesta está en un elemento que el localizador `assistant_turn` no reconoce. Para repetir solo los envíos que fallaron, sin variantes y sin tocar `ui.json`:

```sh
uv run python scripts/copilot_probe.py speed --only 5,6   # 2 envíos: los prompts fijos 5 y 6, en un chat nuevo, en auto
```

`--only` admite números del 1 al 6 de la lista fija (nunca un texto), una vez cada uno por cada `--rounds` (1 por defecto con `--only`); dice el número de envíos y espera Enter igual que `speed`. Guarda `probe-speed-only-<fecha>.json`, que ningún paso lee como medida.

Variables (todas `on`/`off`):

| Variable | Por defecto | Qué hace |
|---|---|---|
| `HARNESS_COPILOT_REUSE_TAB` | `off` | Preguntar en la pestaña de confianza sin recargar (si `tab_reuse` está medido). Enciéndela tú tras la medición real. |
| `HARNESS_COPILOT_FAST_END` | `on` | Terminar por la señal medida (si `fast_end` está medido y la pregunta va en uno de sus `modes`). |
| `HARNESS_COPILOT_TIMINGS` | `off` | Añadir a cada pregunta un aviso con el tiempo de cada fase. |
| `HARNESS_COPILOT_HEADLESS` | `off` | Preguntar sin ventana. `copilot login` y la sonda siguen con ventana. |

Los tiempos de cada pregunta se ven con `uv run python main.py history SESSION_ID --timings` (`timings (s): answered, path reuse, end signal, total …`; con `early endings N` si hubo fines tempranos). Si sin ventana una pregunta termina en `authentication_required` o `not ready in time`, la página no admite el modo sin ventana: quita `HARNESS_COPILOT_HEADLESS`.

**Fin temprano.** Tras un fin por señal, y tras la espera del identificador y las comprobaciones de después, el proveedor vuelve a leer la respuesta y la señal hasta que pasa la ventana corta desde que la regla se cumplió (lo que ya duraron esas fases no se espera otra vez; como mucho, la ventana corta). Si el texto creció o la señal volvió a «ocupado», no devuelve el texto corto: sigue esperando con la regla antigua (4 s sin cambios) y lo cuenta como `early endings` en los tiempos. Una pausa de la página de más del doble de la ventana corta no se ve ahí: para eso está la medición, que no escribe la regla si alguno de sus envíos la tuvo.

**Lo que la pestaña reutilizada no ve.** La pestaña solo se reutiliza si es la misma que respondió la pregunta anterior de esa sesión hace menos de 120 s y sigue mostrando exactamente esa conversación con los mismos turnos; si la tocas (otro chat, otra sesión), la pregunta recarga como antes. Pero sin recargar no se pregunta a Copilot por la conversación: si la borras en otro dispositivo y la pestaña la sigue mostrando, la pregunta se envía en esa pestaña (sin recarga no aparece la página de «conversación no encontrada», y la sesión no queda `closed`); y si la sesión caducó y un aviso tapa el chat sin el indicador de inicio de sesión medido, la pregunta puede acabar `uncertain` en lugar de `authentication_required`. Por eso está apagada por defecto.

**Un prompt que no salió (2026-11-29).** Con la pestaña reutilizada y el fin rápido, la pregunta siguiente puede llegar mientras la página aún vuelve del «parar» al «enviar». Justo antes de pulsar, el harness comprueba que el editor tiene el prompt exacto y, si envía con botón, que el botón está visible y activo (espera hasta 5 s; si el editor perdió el prompt, lo escribe otra vez: aún no se ha enviado nada). Después de pulsar, si en 4 s no aparece la pregunta, ningún turno cambió y el editor en el que escribió sigue en la página con el prompt exacto y aceptando la pulsación, pulsa una vez más (lo avisa); si a los 4 s siguientes sigue igual, la pregunta acaba `failed` con `probably not sent`, en unos 8 s, y te dice que mires Edge antes de repetir (decisión del 2026-11-30: una página que envía, deja el prompt en el editor y no muestra nada en 8 s se vería igual). Si el editor se vació, se sustituyó por otro o dejó de aceptar la pulsación sin que aparezca la pregunta, no hay prueba de nada (la página puede estar enviándolo): queda `uncertain` a los 30 s, sin reenviar. Los espacios al principio, al final o de una línea sangrada cuentan como lo que eran aunque el editor los guarde como espacios de no separación. Qué mirar a mano si te pasa: en Edge, si tu último mensaje está o no en la conversación, y si el botón de enviar o el editor cambiaron justo después de la respuesta anterior.

Pruebas reales (opcional, 5 envíos de prompts sintéticos fijos, con ventana): con las variables del paso 0, `uv run pytest -m copilot -p no:cacheprovider`. Sin esas variables se omiten con su motivo.

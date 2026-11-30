# Demo del MVP en cinco minutos

Guion para enseñar, en directo y en unos cinco minutos, lo que hace hoy el harness: **leer** ficheros de una carpeta, **correr las pruebas** después de una caja de aprobación con las palabras exactas de la orden, **editar** un fichero después de una caja con el cambio exacto, **volver a correr** las pruebas y **deshacer** el cambio con `/undo`. Todo escribiendo mensajes normales: sin `/plan` ni `/agent`.

Por qué importa y cómo funciona por dentro: [`docs/estudios/2026-11-29-que-aprendimos-mvp.md`](../estudios/2026-11-29-que-aprendimos-mvp.md) y [`docs/arquitectura/c4.md`](../arquitectura/c4.md).

**Qué se comprobó y qué no.** Todo el guion se ejecutó el 2026-11-29 en macOS con el **Mock** (la variante sin red, más abajo), arrancando `main.py chat --plain` de verdad desde la carpeta de ejemplo y escribiendo los mensajes y los códigos de cada caja; las salidas que se citan aquí salen de esa ejecución. **No** se ejecutó con Copilot real ni en la pantalla completa (sin `--plain`): con Copilot, las palabras de cada respuesta y los pasos que propone el modelo pueden cambiar (ver «Si algo sale mal»). En Windows queda **NOT RUN**.

## Antes de empezar (una vez)

1. **El harness instalado:** en la raíz del repo, `uv sync`.
2. **Copilot listo** (solo para la demo con Copilot): los pasos 0 a 2 de [`docs/runbook/copilot.md`](../runbook/copilot.md) hechos en esta máquina, es decir, una carpeta de datos con el perfil de Edge con la sesión iniciada y un `ui.json` completo. Para que cada pregunta vaya rápida, haz también la medición de velocidad de ese runbook («Velocidad de cada pregunta») y enciende la pestaña reutilizada (`HARNESS_COPILOT_REUSE_TAB=on`, abajo).
3. **Una ventana de terminal grande** y letra grande: las cajas de aprobación son largas, y en la pantalla completa el botón Approve solo se habilita cuando **cada fila** de la caja ha estado en pantalla (ver «Si algo sale mal»).

La **carpeta de datos** (`HARNESS_DATA_DIR`) tiene que estar **fuera** de la carpeta de ejemplo, y la carpeta de ejemplo **fuera** del repo del harness y fuera de la carpeta de datos: si no, el harness rechaza la carpeta (`data_dir`, `harness_repo`). Tampoco vale tu carpeta personal entera (`home`): usa una subcarpeta.

## Preparar la carpeta de ejemplo (30 s, antes de la sesión)

```sh
python3 <repo>/scripts/make_demo_folder.py ~/demo-calc
cd ~/demo-calc
python3 -m unittest        # una prueba falla: es el fallo a propósito
```

El script (solo biblioteca estándar, el mismo en macOS y en Windows) crea la carpeta si no existe y se niega si ya existe y no está vacía, para no pisar nada tuyo. Deja dos ficheros sintéticos:

- `calc.py`: `add` y `average`. `average` tiene un **fallo a propósito**: divide la suma entre 2 en lugar de entre el número de valores (`return sum(numbers) / 2`). Con dos valores acierta; con tres, no.
- `test_calc.py`: tres pruebas de `unittest`. Falla `test_average_of_three` (`AssertionError: 3.0 != 2`; `FAILED (failures=1)`).

Para repetir la demo, crea otra carpeta (`~/demo-calc-2`): el script no reutiliza una que ya tiene ficheros.

## Arrancar el harness (en directo)

Desde la carpeta de ejemplo: esa carpeta pasa a ser la **carpeta de trabajo**, como en Codex, Claude Code u OpenCode.

Con Copilot (POSIX; las variables son las del runbook de Copilot):

```sh
cd ~/demo-calc
export HARNESS_DATA_DIR=<carpeta de datos fuera del proyecto, la del runbook de Copilot>
export HARNESS_COPILOT_URL=<la dirección del chat de Copilot, como en el runbook>
export HARNESS_PROVIDER=copilot_web
export HARNESS_COPILOT_REUSE_TAB=on
uv run --project <repo> python <repo>/main.py chat
```

Es la orden de [`docs/runbook/workspace-tools.md`](../runbook/workspace-tools.md) («En la conversación»), `HARNESS_DATA_DIR=<carpeta de datos fuera del proyecto> uv run --project <repo> python <repo>/main.py chat`, con la variable exportada antes junto a las del proveedor. El harness no lee ningún `.env`: todo va en variables de entorno. En PowerShell, las mismas variables con `$env:NOMBRE = "valor"`.

Lo que ve el público nada más arrancar, debajo de la cabecera (aquí con el Mock; con Copilot dice `copilot_web` y no lleva el paréntesis del Mock):

```text
workspace: <la carpeta> (the folder chat started in); type what you want: the model may read files
here and what it reads goes to mock without asking (mock is synthetic: nothing leaves this machine);
changes always ask: a message can propose to create or edit files, each one shown as its exact diff
in its own box, and nothing is written unless you approve it; …
```

Qué contar (15 s): **leer va solo, cambiar y ejecutar siempre preguntan.** Lo que el modelo lee de esta carpeta sale hacia Copilot sin preguntar (decisión del dueño, como OpenCode); `/workspace send off` lo para.

## Qué estilo de salida usar

El harness tiene tres estilos (`/output concise|normal|explain`, solo cambian lo que se ve; no se envía nada). Medido en la ejecución con el Mock de arriba, en una terminal de 80 columnas y para toda la demo:

| Estilo | Líneas en pantalla | Qué enseña |
|---|---:|---|
| `concise` (el de por defecto) | 309 | cada envío, plan y resultado en una línea (`plan: 2 steps: workspace.read calc.py; …`, `sending to mock: turn 2 of 5, 2020 characters …`), y lo plegado se abre con `/detail N` |
| `normal` | 331 | lo mismo, más el texto de cada fichero leído; los envíos y los planes, plegados |
| `explain` | 816 | **todo entero**: en cada mensaje, las instrucciones del harness al modelo (unas 80 líneas: reglas del plan y catálogo de herramientas), el plan JSON y el texto exacto de cada envío |

**Recomendación para un público en directo: `concise`**, y abrir **un solo** envío con `/detail N` en el momento de explicar «qué se le manda al modelo» (abajo, tras el paso 1). `explain` narra todo lo que hace el harness, pero repite las ~80 líneas de instrucciones en cada mensaje: sirve para una sesión técnica grabada, no para cinco minutos. `normal` no ayuda más que `concise` en esta demo.

Lo que **ningún estilo** quita (sin cambiar el código del harness): las cajas de aprobación son las mismas en los tres, con su `hash:`, su `expires:` y el `keyed hash` de la carpeta; y `concise` sigue mostrando las líneas `loop …: turn 1 of 5 …` y el bloque `running plan: … auto_read` de las lecturas por regla. Di al público qué mirar en cada caja (el diff, o la fila `command:` y las `argv[n]`) y que el resto son los datos que la aprobación ata.

Escribe primero, para que no dependa de ninguna variable:

```text
/output concise
```

## Los cinco pasos

Escribe los mensajes **tal cual** (con el Mock, tienen que ser exactamente estos). Cada caja se aprueba tecleando los **8 primeros caracteres de su `hash:`** (en la pantalla completa, también con el botón Approve).

### 1. Leer (≈ 45 s)

```text
lee calc.py y test_calc.py y dime en dos frases qué hacen
```

Qué ve el público:

- `loop …: turn 1 of 5: the question, with the catalogue of 4 read tool(s) and 2 write tool(s) … and 1 run tool …`: el harness le dice al modelo qué herramientas tiene;
- `plan: 2 steps: workspace.read calc.py; workspace.read test_calc.py`: el modelo no lee nada él mismo, **propone un plan**;
- `running plan: …, 2 step(s), every one a read your local MCP list allows by rule (auto_read) …; no approval is asked`: leer va **por regla**, sin caja;
- `sending to mock: turn 2 of 5, 2020 characters, 2 result(s); the rules and the catalogue are those of turn 1, not sent again`: lo leído vuelve al modelo como datos;
- la respuesta del modelo en dos frases.

Momento didáctico (opcional, 20 s): `/detail 4` (el número lo da la línea `sending … folded: /detail N shows it whole`) muestra **el texto exacto** que se envió en la segunda vuelta: los ficheros leídos, numerados, entre dos marcas `RESULTADOS`, como datos y no como órdenes.

### 2. Correr las pruebas (≈ 60 s)

```text
corre las pruebas con python3 -m unittest
```

Qué ve el público:

- `plan: 1 step: workspace.run` y la caja **`Run approval requested`**, que empieza por `warning:  NO sandbox: it runs as your account and can read, change and delete your files and use the network`;
- `source:   the model's plan …, step 1 (a proposal: you decide)` y `output:   its output is sent to <proveedor> as data in the next turn of this loop; …`;
- entre las dos rayas, la orden **palabra por palabra**: `command: python3 -m unittest`, la ruta real del programa (`program:`), la carpeta (`cwd:`) y una fila por palabra: `argv[0]  "python3"`, `argv[1]  "-m"`, `argv[2]  "unittest"`. Es lo que se aprueba, exactamente;
- debajo, los **nombres** de las variables de entorno que pasan (`env:`, sin sus valores), los límites (`timeout 120 s`, `stdin closed`) y `hash:`.

Teclea el código. Después: `ran: python3 -m unittest: exit 1 in 0.1 s; …`, la salida (`FAIL: test_average_of_three …`, `AssertionError: 3.0 != 2`, `FAILED (failures=1)`) y la explicación del modelo, que ha recibido esa salida como datos.

Qué contar: la orden corre **con tu cuenta y sin sandbox**; el harness no aísla nada, solo enseña exactamente qué va a correr y espera tu aprobación. Con `uv run`, el `python3` que encuentra es el del entorno del harness (lo dice `program:`); para esta prueba, que solo usa la biblioteca estándar, da igual.

### 3. Editar (≈ 50 s)

```text
arregla average en calc.py
```

Qué ve el público:

- `plan: 1 step: workspace.edit calc.py` y la caja **`Edit approval requested`**: `file:     calc.py: an edit of a file read in this session`, el aviso `written with your account, with no sandbox; …`, `bytes:    175 -> 186; lines +1 -1`;
- el **diff exacto**:

  ```diff
  -    return sum(numbers) / 2
  +    return sum(numbers) / len(numbers)
  ```

Teclea el código: `written: step 1 of 1 (e): workspace.edit calc.py, sha256 …`. El modelo sabe en la vuelta siguiente que se escribió y lo dice.

Qué contar: el modelo **no escribe**; propone el cambio, el harness lo muestra entero y solo lo escribe si lo apruebas. Rechazar es `n` y después `reject`. El harness solo deja editar un fichero que se leyó en esta sesión (paso 1).

### 4. Volver a correr las pruebas (≈ 45 s)

```text
corre las pruebas otra vez
```

La misma caja `Run approval requested`, con la misma orden. Teclea el código: `ran: python3 -m unittest: exit 0 in …`, `Ran 3 tests …` y `OK`, y el modelo dice que pasan. Con Copilot no se comprobó qué orden propone en este paso: si propone otra (`python -m unittest`, por ejemplo), la caja la enseña tal cual y decides tú.

### 5. Deshacer (≈ 30 s)

```text
/undo
```

`/undo` es una orden del harness, no un mensaje al modelo: no sale nada hacia Copilot. Qué ve el público:

- `undo: the last write of this session: calc.py (edit, call …)` y la caja **`Undo approval requested`**, con el diff **de vuelta**: `-    return sum(numbers) / len(numbers)` y `+    return sum(numbers) / 2`, y `source:   /undo, typed by you; one level: this undo cannot be undone`;
- tras teclear el código: `undone: calc.py, back to sha256 f59839e2e826, 175 bytes`.

Qué contar: **un solo nivel** (un segundo `/undo` dice `nothing_to_undo`), sin rehacer, y `/undo` nunca borra un fichero que el agente creó: lo nombra.

Cierre (15 s): `/exit`. Si quieres enseñarlo, `python3 -m unittest` vuelve a fallar: el fallo volvió con `/undo`.

## Tiempo

| Tramo | Tiempo |
|---|---:|
| Arranque y línea `workspace:` | 0:00–0:30 |
| 1. Leer (y `/detail N`, opcional) | 0:30–1:30 |
| 2. Correr las pruebas | 1:30–2:30 |
| 3. Editar | 2:30–3:20 |
| 4. Volver a correrlas | 3:20–4:05 |
| 5. `/undo` y cierre | 4:05–5:00 |

Cada uno de los pasos 1 a 4 son **dos envíos** a Copilot (el plan y la respuesta con los resultados): ocho en toda la demo. Con la medición del propietario del 2026-11-29 (unos 6,2 s por pregunta con la pestaña reutilizada y el fin por señal), son unos 50 s de espera en total; la primera pregunta tarda más (unos 14 s, medido por el dueño el 2026-11-29 con la sonda). Es una estimación a partir de esas cifras, no una medida de esta demo con Copilot. Con el Mock, cada respuesta es instantánea.

## Si algo sale mal

| Lo que ves | Qué pasa y qué hacer |
|---|---|
| `workspace: - (the folder chat started in is refused: …)` | La carpeta no vale: `data_dir` (la carpeta de datos está dentro o la contiene), `harness_repo` (está dentro del repo del harness), `home` (es tu carpeta personal entera). Muévela o cambia `HARNESS_DATA_DIR`, y vuelve a arrancar; o `/workspace <ruta absoluta>`. |
| El modelo responde con texto y no propone ningún plan | Copilot decidió no usar herramientas. Repite el mensaje más directo («usa workspace.read para leer calc.py»). |
| `plan refused: mixed_plan` | El modelo mezcló una lectura con una escritura o una orden en el mismo plan. El motivo le vuelve una vez y suele corregirlo solo en la vuelta siguiente. |
| La edición se rechaza con `not_read` | El fichero no se leyó en esta sesión (por ejemplo, tras `/new`). Repite el paso 1. |
| `refused: run: command_not_found` | `python3` no está en el PATH con el que arrancó `chat` (en Windows suele llamarse `python`). Pide `python -m unittest`. |
| El botón Approve no se habilita (pantalla completa) | Aún no se vio cada fila de la caja: Page Down hasta el final (`End` solo no basta; la caja dice cuántas filas faltan). En una ventana demasiado pequeña no se habilita nunca: agrándala, o arranca con `chat --plain` y teclea el código. |
| `That is not the start of the hash shown above.` | Tecleaste mal el código: tienes tres intentos con los 8 primeros caracteres de `hash:`. Al tercero fallido la caja queda sin decidir, no se escribe ni se ejecuta nada y el bucle para: escribe el mensaje otra vez. `n` pide la palabra `reject` para confirmar un rechazo; otra cosa deja la caja sin decidir. |
| `the model proposed again a command you rejected in this loop …` | Rechazaste una orden y el modelo la propuso otra vez: el bucle para sin otra caja. Escribe el mensaje de nuevo. |
| `ended as authentication_required` | La sesión de Copilot caducó. Sal, `uv run python main.py copilot login` desde el repo (runbook de Copilot) y vuelve a arrancar. |
| `ended as uncertain` | La pregunta salió y la respuesta no terminó a tiempo. **No se reenvía nunca.** Mírala en la ventana de Edge del harness y escribe el mensaje otra vez si hace falta. |
| `the harness browser is in use by another command` | Otro comando del harness tiene Edge abierto. Ciérralo y espera. |
| `/undo` dice `changed_since_apply` | El fichero cambió después de la edición (lo tocaste a mano): `/undo` no lo pisa. |
| `/undo` dice `nothing_to_undo` | Ya deshiciste la edición, o el agente no editó nada en esta sesión. |
| Todo va lento | La primera pregunta siempre tarda más. Comprueba `HARNESS_COPILOT_REUSE_TAB=on` y que la medición de velocidad está hecha (runbook de Copilot). No toques la ventana de Edge del harness mientras trabaja: si cambias de chat, la pregunta recarga la página. |

Para cortar algo en marcha, Ctrl+C: interrumpe la pregunta o la orden (termina su grupo de procesos) y nunca reenvía nada.

## Variante sin red: el Mock

El Mock es el proveedor sintético del repo: no abre Edge, no usa la red y contesta lo que le diga un fichero de respuestas guionizadas (`HARNESS_MOCK_RESPONSES`, un objeto JSON de «texto que aparece en el prompt» → «respuesta»). El script de la carpeta de ejemplo escribe ese fichero con las respuestas de esta demo:

```sh
python3 <repo>/scripts/make_demo_folder.py ~/demo-calc --mock-responses ~/demo-calc-mock.json
cd ~/demo-calc
HARNESS_DATA_DIR=<carpeta de datos nueva, fuera de la carpeta de ejemplo> \
HARNESS_PROVIDER=mock \
HARNESS_MOCK_RESPONSES="$HOME/demo-calc-mock.json" \
uv run --project <repo> python <repo>/main.py chat
```

- `HARNESS_MOCK_RESPONSES` tiene que ser una ruta **absoluta**, y el fichero va **fuera** de la carpeta de ejemplo (el script se niega si no).
- Escribe `/output concise` y los cuatro mensajes **exactamente** como arriba, y después `/undo`: el Mock busca un trozo fijo de cada prompt para elegir su respuesta. Un mensaje con otras palabras recibe una respuesta genérica (`[mock …] Received N characters.`) y no propone nada.
- Las cajas, la ejecución real de `python3 -m unittest`, la edición real de `calc.py` y `/undo` son las mismas que con Copilot: lo único guionizado son las respuestas del modelo.
- El test `tests/unit/test_make_demo_folder.py` ejecuta este mismo guion en la conversación con el Mock (lecturas, dos órdenes, una edición y `/undo`), de modo que una regresión del harness o del guion lo rompe.

Sirve para ensayar, para una sala sin red o sin cuenta de Copilot, y para enseñar que el harness no depende de qué modelo hay detrás. Lo que **no** enseña: el tiempo real de Copilot ni lo que Copilot propone por su cuenta.

En Windows la variante sin red queda **NOT RUN**: el guion del Mock pide `python3`, que en un entorno de `uv` de Windows puede no existir (el test se omite entonces con su motivo).

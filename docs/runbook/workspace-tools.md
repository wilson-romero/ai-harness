# Runbook: herramientas de la carpeta de trabajo (tramos B1, B2, B3, B4, B5 y code-run)

El harness lee ficheros de una **carpeta de trabajo** que tú eliges: desde la CLI (B1, `main.py workspace … --root`) y desde la conversación (B2, `/workspace`), donde el agente la lee con `workspace.read` y `workspace.list`. Desde B3, el agente y `main.py workspace write|edit` crean y editan ficheros con una caja por fichero («Probar escribir y editar»). Desde agent-by-default, **basta con escribir**: un mensaje normal es el agente y `/plan` es el modo plan («El agente por defecto», abajo). Diseño: `openspec/changes/workspace-tools/design.md` y `openspec/changes/workspace-write/design.md`.

## Las órdenes

```sh
uv run python main.py workspace check --root <carpeta>
uv run python main.py workspace read <ruta-relativa> --root <carpeta> [--offset N] [--limit N]
uv run python main.py workspace list [<carpeta-relativa>] --root <carpeta> [--depth 1..3]
```

- `--root` es obligatorio en cada orden. En la CLI no hay variable de entorno ni valor por defecto (en la conversación, sí: la carpeta en la que arrancas `chat`, más abajo).
- **Salida:**
  - por stdout va el texto del fichero o el listado, cada línea tras `| `, como `mcp call`;
  - por stderr van las líneas del harness: el resumen, los rechazos y los avisos. Nunca llevan texto del fichero.
- **Códigos de salida:**
  - `0`: hecho;
  - `1`: rechazado, con la línea `error: refused: <motivo>: …`;
  - `2`: mal uso (un rango fuera de límites).

## Qué carpeta se acepta

Se rechazan, con su motivo:
- una ruta de red o de dispositivo, que empieza por dos separadores: `\\servidor\recurso`, `\\localhost\C$\…`, `\\?\GLOBALROOT\…`, `//x` (`device_path`);
- una ruta que no es absoluta (`not_absolute`);
- una que no existe (`root_not_found`);
- un fichero (`not_a_directory`);
- un enlace o una unión (`link`);
- el repo del harness, el directorio de datos o el vault: siendo ellos, estando dentro o conteniéndolos, también por un segundo camino a las mismas carpetas, como `/System/Volumes/Data` en macOS (`harness_repo`, `data_dir`, `vault`);
- la carpeta personal misma o una que la contiene (`home`), leída del entorno (`HOME`, `USERPROFILE` o `HOMEDRIVE` + `HOMEPATH`) y de la que el sistema da para el usuario (`pwd`, donde existe; en Windows solo las variables): con `HOME` cambiado, la real sigue protegida;
- cualquier carpeta si ni el entorno ni el sistema nombran ninguna carpeta personal: sin ella la regla anterior no se puede comprobar (`home_unknown`);
- una carpeta del sistema operativo o una que la contiene: `C:\Windows` y las demás que nombran `SystemRoot`, `windir`, `ProgramFiles`, `ProgramFiles(x86)` y `ProgramData`, o `/usr`, `/etc`, `/System`, `/Library`… (`system_folder`). Una carpeta de dentro, como `/usr/local/src`, sí se acepta;
- una carpeta demasiado grande para buscar en ella un segundo camino a las protegidas: más de 1 000 000 de entradas listadas en ella, sus subcarpetas y las de estas (tres niveles de carpetas, ficheros incluidos) o más de 5 s buscando (`too_large_to_check`). Un `node_modules` de 1 200 paquetes de 90 entradas se acepta en 0,066 a 0,074 s (macOS, Apple M5). Se elige la carpeta del proyecto;
- la raíz del sistema (`filesystem_root`);
- un punto de montaje: el disco o volumen mismo, no una carpeta de dentro (`mount_point`).

Una carpeta bajo un enlace del sistema (en macOS, `/tmp` → `/private/tmp`) se acepta y se muestra resuelta.

## Qué ruta se acepta

Solo rutas relativas con `/`. Se rechazan, sin abrir nada y igual en macOS y en Windows:
- `..` y `.`;
- `/x`, `C:\x`, `C:x` y `\\servidor\x`;
- `\` y `:` (unidades y flujos alternativos);
- `<>"|?*`;
- invisibles y controles;
- lo que no está en NFC;
- un componente que acaba en punto o en espacio;
- los nombres reservados de Windows (`CON`, `NUL`, `COM1`, `con.txt`…);
- más de 1 024 caracteres, o más de 255 bytes en un componente.

Cada componente tiene que llamarse **exactamente** como lo lista su carpeta, así que `src/App.py` no abre `src/app.py`. Ningún componente puede ser un enlace ni una unión. Tampoco se abre un fichero con dos enlaces duros. Si el fichero cambia entre la comprobación y la apertura, se rechaza (`changed`).

## Lo que nunca se lee

Hay dos grupos de reglas:
- **Por nombre:** `.git/`, `.ssh/`, `.aws/` y los demás componentes de la lista; `.env`, `.env.*`, `.env-*`, `.env_*` y `*.env` (salvo `.env.example`, `.env.sample` y `.env.template`); `kubeconfig` y `*.kubeconfig`; `*.tfstate`, `*.tfstate.backup`, `*.tfvars` y `*.tfvars.json`; `.npmrc`, `.netrc`, `.pypirc`, `.pgpass`, `.my.cnf`, `.htpasswd`, `.vault-token` y `.dockercfg`; `id_rsa*` e `id_ed25519*`; `*.pem`, `*.key`, `*.p12`, `*.pfx` y el resto de la lista de `harness/workspace/rules.py`. Son convenciones de nombre, no una garantía.
- **Por contenido o tamaño:** un fichero con una credencial de forma conocida, también una contraseña en una URL, el `usuario:contraseña` de `postgres://…@host` (`credential_in_file`), un binario o un fichero que no es UTF-8 (`binary`) y uno de más de 256 KiB (`too_large`).

**Lo que esto NO protege.** Un secreto con forma desconocida dentro de un fichero normal (una contraseña en `config.py`) se lee y se muestra. En B1 no sale de tu máquina: no hay bucle ni proveedor.

## Cómo se ve un fichero

`read` da 200 líneas por defecto y 400 como máximo. Cada línea va numerada, cortada a 500 caracteres, y la salida no pasa de 16 KiB. Todo carácter invisible o de control se escribe como `<U+XXXX>`, también el tabulador y ESC. Una secuencia de escape o un carácter bidi se ve, no actúa. Las credenciales se enmascaran.

`list` no sigue enlaces ni abre ficheros. Marca `[link]`, `[denied: …]` y `[unusable name: …]`, y no pasa de 500 entradas.

## Auditoría

Cada `read` o `list` deja dos filas:
- una en `tool_calls` (`server = 'workspace'`), con el HMAC de los argumentos;
- otra en `workspace_events`, con el motivo exacto y el HMAC de la ruta.

Ninguna guarda una ruta, un nombre ni texto del fichero. El texto leído no se guarda en ninguna parte.

## Probarlo con la carpeta sintética

```sh
w="$(mktemp -d)"
uv run python -c 'import importlib.util,sys; s=importlib.util.spec_from_file_location("b","tests/fixtures/workspace/build.py"); m=importlib.util.module_from_spec(s); sys.modules["b"]=m; s.loader.exec_module(m); print(m.build(__import__("pathlib").Path(sys.argv[1])/"base").root)' "$w"
export HARNESS_DATA_DIR="$w/data"
root="$w/base/demo-alpha"
uv run python main.py workspace check --root "$root"
uv run python main.py workspace list --root "$root" --depth 2
uv run python main.py workspace read src/app.py --root "$root" --offset 4 --limit 2
uv run python main.py workspace read hostile.txt --root "$root"
uv run python main.py workspace read .env --root "$root"; echo "código $?"
uv run python main.py workspace read ../outside/secret.txt --root "$root"; echo "código $?"
uv run python main.py workspace read src/App.py --root "$root"; echo "código $?"
uv run python main.py workspace read README.md --root "$PWD"; echo "código $?"
```

La demo completa, con todos los casos negativos, es `uv run python scripts/demo_workspace.py` y termina en `demo: PASS`.

## En la conversación (tramo B2)

**Abre el harness dentro de la carpeta de tu proyecto**, como Codex, Claude Code u OpenCode: esa carpeta es la carpeta de trabajo, si pasa las mismas reglas que `--root`. Fija `HARNESS_DATA_DIR` fuera del proyecto: si no, los datos van a `./data` dentro de él y la carpeta se rechaza (`data_dir`).

```sh
cd <tu proyecto>
HARNESS_DATA_DIR=<carpeta de datos fuera del proyecto> uv run --project <repo del harness> python <repo del harness>/main.py chat
```

Al arrancar, debajo de la cabecera, una línea dice qué pasó:

```text
workspace: <ruta> (the folder chat started in); type what you want: the model may read files here and what it reads goes to <proveedor> without asking; changes always ask: a message can propose to create or edit files, each one shown as its exact diff in its own box, and nothing is written unless you approve it; /plan only plans; /workspace send off stops sending; /workspace off removes it
workspace: <ruta> (the folder chat started in); type what you want: the model may read files here, but nothing of it is sent to <proveedor> (send is off for this run; /workspace send on turns it back on); changes always ask: …; /workspace off removes it
workspace: <ruta> (the folder chat started in); type what you want: the model may read files here and what it reads goes to mock without asking (mock is synthetic: nothing leaves this machine); changes always ask: …; /workspace off removes it
workspace: <ruta> (the folder chat started in); the agent is off for <proveedor> (HARNESS_LOOP_PROVIDERS): plain messages go as plain chat, nothing of the folder is sent and nothing is written; /plan reads and only shows; /workspace off removes it
workspace: - (the folder chat started in is refused: harness_repo: …; /workspace PATH sets one)
workspace: - (the folder chat started in is refused: root_not_found: the current directory no longer exists or cannot be read; /workspace PATH sets one)
workspace: - (the folder chat started in could not be recorded in the audit; /workspace PATH sets one)
```

La segunda, tras `/workspace send off` en esa ejecución (en un `/new`); la tercera, con el Mock; la cuarta, con `HARNESS_LOOP_PROVIDERS=none`. Con `/new` y `/resume`, la línea sale **después** de `new session …` o `resumed session …`.

Rechazada (el repo del harness, tu carpeta personal, una carpeta del sistema, una demasiado grande para comprobarla…), la conversación arranca igual, sin carpeta.

```text
/workspace                 muestra la carpeta, de dónde viene (arranque o /workspace) y si el agente envía lo que lee
/workspace <ruta>          elige otra para esta sesión (absoluta; ~/ vale); las mismas reglas que --root
/workspace off             la quita, y la de arranque no vuelve en esta ejecución (ni con /new ni con /resume)
/workspace send off|on     deja de enviar (o vuelve a enviar) lo leído a este proveedor, para esta ejecución; sin caja
```

- La carpeta vive solo mientras dura el `chat`: no se guarda en la base de datos. `/new` y `/resume` vuelven a la carpeta de arranque (comprobada otra vez), salvo tras `/workspace off`; la elegida con `/workspace <ruta>` no pasa a otra sesión. La carpeta de arranque se toma una vez al arrancar: un `cd` después no la cambia. No se puede cambiar con un mensaje, un `/plan` o un `/agent` en marcha (`workspace_busy`).
- **Como OpenCode, sin paso de consentimiento (decisión del dueño del 2026-11-28, B2-12).** Una carpeta aceptada, la de arranque o la de `/workspace <ruta>`, ya deja que el modelo la lea y que el agente (un mensaje normal, `/agent`, `/plan`) **envíe lo que lee al proveedor sin preguntar**: ni caja de consentimiento ni la caja de envío del bucle para esas lecturas. La línea del arranque lo dice. `/workspace send off` lo apaga para esa carpeta y ese proveedor hasta que cierres `chat`; `/workspace send on` lo vuelve a encender. Lo que no cambia: el harness no lee ni envía lo que nunca se lee (`.env`, ficheros de claves, `.git`, ficheros con una credencial conocida, lo de fuera de la carpeta). **Ojo con las órdenes (code-run):** esto vale para lo que lee el harness. Una orden aprobada corre con tu cuenta y puede leer esos ficheros, y su salida vuelve al proveedor dentro del agente. Dos defensas, de mejor esfuerzo y no garantía: el agente no puede proponer una orden cuyas palabras o carpeta nombren uno (`denied_name_in_argv`), y una salida que parece llevar credenciales no se envía (solo su código de salida, su duración y «output withheld»). Cada vuelta se muestra antes de salir; un turno con resultados de una herramienta MCP sigue pidiendo su caja; cada escritura o edición pide su caja con el diff.
- Se ve en el panel lateral (`Workspace`, y debajo `send: on for <proveedor>, without asking` u `off for <proveedor> for this run`) y en `/status` (`workspace: …, send: …`).
- Con carpeta, el catálogo del agente y de `/plan` gana dos líneas fijas: `workspace.list(depth, path)` y `workspace.read(limit, offset, path)` (el del agente, además, `workspace.write` y `workspace.edit`). La ruta va relativa a la carpeta, con `/`, como mucho 64 caracteres de `A-Z a-z 0-9 . _ -`. Las dos son lecturas por regla: corren sin caja (salvo `/plan --box` o `HARNESS_AUTO_READ=off`).
- **Enviar o no.** Con el Mock no hace falta (`send: not needed`). Con un proveedor que no es sintético, el agente envía lo leído salvo tras `/workspace send off`; entonces para con `not sent: sending is off for this folder (/workspace send on turns it back on)` ante cualquier paso de la carpeta, también un rechazo (que diría, por ejemplo, cuántas líneas tiene un fichero). El apagado sigue a la carpeta y a su ruta: otra carpeta puesta en la misma ruta sigue apagada. Sin definir, `HARNESS_LOOP_PROVIDERS` permite a todos los proveedores; con `none` (u otra lista que no lo nombre) el agente no corre, los mensajes van como conversación sin herramientas, `/agent` se rechaza y la línea lo dice. Las filas de `workspace_consents` de versiones anteriores ya no se leen ni se escriben: no dan ni quitan nada.
- Si la carpeta se sustituye por otra después de elegirla, queda suspendida (`workspace_changed`) hasta otro `/workspace`. Se comprueba al principio de cada llamada.
- Cada lectura de un plan espera como mucho 10 s; Ctrl+C la corta (`timeout`, `interrupted`). `list` dice cuántas entradas no mostró pasado su tope.
- **Cuánto sale por mensaje:** como mucho 12 KiB de resultados por envío y N envíos con resultados (las vueltas 2 a N y la de cierre): 60 KiB con 5 vueltas, 120 KiB con 10 (`HARNESS_LOOP_MAX_TURNS`).

Probarlo a mano con el Mock (zsh), sin red y en una carpeta temporal:

```sh
d="$(mktemp -d)"
uv run python scripts/demo_workspace.py --prepare "$d"
# copia y ejecuta la línea `HARNESS_DATA_DIR=… uv run python main.py chat` que imprime, y escribe:
#   /workspace <la ruta que imprime>
#   dime ¿qué hace el módulo de demo?
#   /plan ¿qué hace el módulo de demo?
#   /status
```

## Probar escribir y editar (tramo B3)

`write` crea un fichero **nuevo**; `edit` cambia un bloque de líneas que aparece **una sola vez** en un fichero que leíste antes. Cada cambio de fichero se ve como su diff exacto en una caja y se aprueba escribiendo el código (o con el botón en la pantalla completa). Lo propone el agente (un mensaje normal o `/agent`); nunca `/plan`; nunca por regla; no se borra ni se mueve nada.

Con la orden (zsh, carpeta sintética, sin red):

```sh
w="$(mktemp -d)"
uv run python -c 'import importlib.util,sys; s=importlib.util.spec_from_file_location("b","tests/fixtures/workspace/build.py"); m=importlib.util.module_from_spec(s); sys.modules["b"]=m; s.loader.exec_module(m); print(m.build(__import__("pathlib").Path(sys.argv[1])/"base").root)' "$w"
export HARNESS_DATA_DIR="$w/data"
root="$w/base/demo-alpha"
printf '# Pendiente\n- probar\n' > "$w/nota.txt"
uv run python main.py workspace write docs/todo.md --root "$root" --from "$w/nota.txt"
#   la caja sale por stderr con todo el contenido; escribe el código para escribirlo
uv run python main.py workspace read src/app.py --root "$root"
#   copia los 12 primeros caracteres de «sha256 …» de la última línea
printf '    return f"hello, {name}"\n' > "$w/old.txt"
printf '    return f"hola, {name}"\n' > "$w/new.txt"
uv run python main.py workspace edit src/app.py --root "$root" --old "$w/old.txt" --new "$w/new.txt" --read-sha256 <los 12 caracteres>
uv run python main.py workspace write README.md --root "$root" --from "$w/nota.txt"; echo "código $?"   # exists
uv run python main.py workspace write ../fuera.txt --root "$root" --from "$w/nota.txt"; echo "código $?" # dot_component
```

Sin un terminal interactivo (una tubería, un script) la caja se muestra y no se escribe nada (`undecided`). Códigos de salida: 0 escrito, 1 rechazado o no aprobado, 2 orden mal escrita.

En la conversación, con el Mock:

```sh
d="$(mktemp -d)"
uv run python scripts/demo_workspace_write.py --prepare "$d"
# copia y ejecuta la línea `HARNESS_DATA_DIR=… uv run python main.py chat` que imprime, y escribe:
#   /workspace <la ruta que imprime>
#   lee el modulo de demo
#   cambia el saludo          (la caja muestra el diff; escribe el código)
#   crea una nota
```

Qué mirar:
- el orden de la caja (`loop-prompt-economy` D5): encima del diff, `file:` (ruta y clase de cambio), `warning:` (el aviso de una línea: se escribe con tu cuenta y sin sandbox; make, npm, pytest o el Python de un entorno virtual pueden ejecutarlo) y `bytes:` (antes y después, líneas `+`/`-`); en una ventana pequeña la cabecera se desplaza dentro de la caja y el diff conserva sus filas; después el diff; debajo, `details:` (carpeta y formato: newline, BOM, modo), `source:` (plan y paso, o la orden), `hash:` y `expires:`. Con `/output explain`, los detalles van uno por línea. El diff, el aviso y el hash son los mismos en los tres estilos;
- `n` y después `reject` rechaza; no contestar o Ctrl+C deja la caja sin decidir; en los dos casos no se escribe nada;
- un plan con lecturas y escrituras a la vez se rechaza (`mixed_plan`): primero una vuelta que lea, luego otra que edite (el modelo lo sabe y el motivo le vuelve una vez);
- `/plan` (modo plan) nunca ofrece ni ejecuta escrituras;
- la copia previa de cada cambio queda en `$HARNESS_DATA_DIR/workspace-undo/` (las 20 últimas); `/undo` la usa (abajo, tramo B4).

La demo completa, con los casos negativos, es `uv run python scripts/demo_workspace_write.py` y termina en `demo: PASS`.

## Probar deshacer (tramo B4)

`/undo`, en la conversación, deshace la **última edición que el agente aplicó en esta sesión** y solo esa (las creaciones más recientes las nombra y no las borra) (change `workspace-undo`). Se teclea entero (`/u` no lo ejecuta) y no lleva argumentos. Con la misma sesión preparada que arriba:

```sh
#   /workspace <la ruta que imprime>
#   lee el modulo de demo
#   cambia el saludo          (escribe el código de la caja)
#   /undo                           (la caja muestra el diff de vuelta; escribe su código)
#   /undo                           (nothing_to_undo: un solo nivel)
```

Qué mirar:
- la caja dice `Undo approval requested`, qué escritura deshace (los 8 primeros caracteres de su llamada), y el diff va de lo que hay ahora a lo de antes: las líneas `-` son las que escribió el harness y las `+` las que vuelven; la cabecera dice `mode … kept`;
- tras aprobarla, `undone: src/app.py, back to sha256 …` con el SHA-256 de antes de la edición;
- un segundo `/undo` dice `nothing_to_undo` hasta que el agente escriba algo nuevo; no hay rehacer;
- si el fichero cambió después de la escritura (edítalo a mano y prueba), `changed_since_apply` y no se toca;
- si la sesión solo creó ficheros (`crea una nota`), `created_file`: `/undo` nunca borra, nombra cada uno y se borran a mano; si antes hubo una edición, `/undo` la deshace y nombra las creaciones posteriores sin borrarlas;
- con otra carpeta de trabajo, `other_folder`; con `/workspace off`, `no_workspace`; si la copia ya no está (las 20 últimas), `pre_image_missing`;
- un plan que pida `workspace.undo` se rechaza con `tool_not_allowed`: solo tú lo pides;
- `/undo` mientras un plan o un bucle está en curso: `workspace_busy`, con su fila;
- si la línea que vuelve tenía un tabulador, se escribe con él y la caja lo muestra como `<U+0009>`;
- la auditoría: `sqlite3 "$HARNESS_DATA_DIR/harness.sqlite3" "SELECT code, approval, state FROM workspace_undos"`; ninguna columna guarda la ruta ni el texto.

La demo completa, con los casos negativos, es `uv run python scripts/demo_workspace_undo.py` y termina en `demo: PASS`.

## Buscar: `workspace.glob` y `workspace.grep` (tramo B5)

Dos lecturas más, solo en la conversación (no hay orden de la CLI), por regla y sin caja como `read` y `list`, en el agente (un mensaje normal, `/agent`) y en `/plan`. Diseño: `openspec/changes/workspace-search/design.md`.

- `glob {pattern, path?}`: los ficheros cuyo camino, relativo a `path` (o a la carpeta), casa con el patrón. `*` y `?` dentro de un nombre, `**` como componente entero para cualquier número de carpetas; **sin `/`, el patrón casa con el nombre a cualquier profundidad** (`*.py`). Sin `[]` ni `{a,b}`; distingue mayúsculas.
- `grep {pattern, path?, glob?}`: las líneas que casan con una expresión regular de Python, como `ruta:línea: texto` (el número es el de `read`). `glob` filtra los ficheros; `path` puede ser una carpeta o un fichero. Para no distinguir mayúsculas, `(?i)` dentro del patrón.
- Los patrones tienen como mucho 64 caracteres: el de `glob`, letras, cifras y `_ . - * ? /`; el de `grep`, cualquier carácter ASCII imprimible. Fuera de eso el plan se rechaza (`argument_invalid`).

Lo que no hacen:
- no siguen enlaces ni uniones, no entran en `.git`, `.ssh`, … y no listan ni abren `.env`, `*.pem`, …: los cuentan, por su código, en la primera línea (`skipped: 2 link, 1 denied_component, …`);
- `grep` salta, sin citarlo, cada fichero que `read` rechazaría (`credential_in_file`, `binary`, `too_large`, `hard_link`, …) y también lo cuenta;
- un fichero o carpeta cuyo **nombre** lleva una credencial de forma conocida se salta antes de compararlo con el patrón (`credential_in_name`), y una carpeta que cambió entre su comprobación y su listado, con `changed`;
- bajan hasta 32 carpetas anidadas bajo el inicio; la 33.ª se cuenta como `too_deep`;
- no interpretan `.gitignore`: en una carpeta con `node_modules` o `.venv`, busca en una subcarpeta con `path`.

Topes: 5 000 entradas recorridas, 200 ficheros de `glob`, 2 000 ficheros y 8 MiB leídos por `grep`, 100 coincidencias, líneas cortadas a 300 caracteres, 16 KiB de salida y 5 s. Al llegar a uno, la respuesta lo dice al final: `[truncated: N more not shown; …]` o `[stopped: …; there may be more; …]`.

El patrón de `grep` se busca en un proceso de Python aparte (`python -I -S`), que solo recibe las líneas ya leídas y devuelve números de línea. Si un fichero tarda más de 1 s, ese proceso se mata y la llamada se rechaza con `pattern_too_slow`; si no arranca o muere, `search_failed`; si el patrón no compila, `pattern_invalid`.

Con el Mock, en la conversación (zsh, carpeta sintética, sin red):

```sh
d="$(mktemp -d)"
uv run python scripts/demo_workspace.py --prepare "$d"
# copia y ejecuta la línea `HARNESS_DATA_DIR=… uv run python main.py chat` que imprime, escribe
#   /workspace <la ruta que imprime>
# y pide al Mock (o escribe a mano en HARNESS_MOCK_RESPONSES) un plan con
#   {"id": "g", "server": "workspace", "tool": "grep", "args": {"pattern": "def greet"}}
#   {"id": "f", "server": "workspace", "tool": "glob", "args": {"pattern": "*.py"}}
# el fichero del patrón lento, en la carpeta que imprime:
printf '%s!\n' "$(printf 'a%.0s' {1..40})" > <la ruta que imprime>/evil.txt
```

Qué mirar:
- la primera línea es del harness (`grep: 2 matches in 1 file of … searched in .; skipped: …`) y cada resultado va tras `| `;
- `/workspace send off` y después un mensaje: no sale nada de una búsqueda, tampoco un rechazo;
- `(a+)+$` con `path` `evil.txt` (una línea de 40 «a» y un «!»): `refused: pattern_too_slow` en un segundo y la conversación sigue.

La demo completa, con los casos negativos, es `uv run python scripts/demo_workspace_search.py` y termina en `demo: PASS`.

## El agente por defecto (agent-by-default)

Decisión del dueño del 2026-11-29: como Claude Code, Codex y OpenCode, **escribes sin comando**. Diseño: `openspec/changes/agent-by-default/design.md`.

| Situación | Mensaje normal | `/plan PREGUNTA` | `/agent PREGUNTA` |
|---|---|---|---|
| Con carpeta (o lectura MCP) y el proveedor permitido (sin variable: todos) | el agente: lee por regla, propone cambios y órdenes (code-run), cada uno con su caja, y responde | modo plan: lee y responde con lo que haría; no se escribe ni se ejecuta nada | igual que el mensaje; `--box` pide caja también para las lecturas |
| Sin ninguna herramienta (sin carpeta ni lista MCP, o tras `/workspace off`) | la conversación de siempre: una pregunta | se rechaza: no hay herramienta; no se envía nada | se rechaza; no se envía nada |
| `HARNESS_LOOP_PROVIDERS=none`, en blanco, o una lista sin el proveedor | la conversación de siempre; la cabecera lo dice | la pregunta única de code-mode: lee y lo muestra solo aquí, sin escribir | se rechaza; no se envía nada |
| La lista MCP no se puede leer | la conversación de siempre, con un aviso | se rechaza con el motivo | se rechaza con el motivo |

Probarlo con el Mock (zsh, carpeta sintética, sin red):

```sh
d="$(mktemp -d)"
uv run python scripts/demo_workspace_write.py --prepare "$d"
# ejecuta la línea `HARNESS_DATA_DIR=… uv run python main.py chat` que imprime, y escribe:
#   /workspace <la ruta que imprime>
#   lee el modulo de demo
#   cambia el saludo          (la caja muestra el diff; escribe el código)
#   /undo                     (la caja de vuelta; escribe su código)
```

Qué mirar:
- la cabecera: `Type what you want and press Enter; every file change asks you first, and /plan only plans.`; con el agente apagado, una línea más: `the agent is off for <proveedor> (HARNESS_LOOP_PROVIDERS); plain messages go as plain chat and /agent is refused`;
- cada mensaje con herramientas es un bucle: `agent: turn 1 of 5: the question, with the catalogue of 2 read tool(s) and 2 write tool(s) of the work folder (each change asks you in its own box)…`;
- un cambio abre su caja con el diff exacto; **aprobado**, se escribe y el modelo lo sabe en la vuelta siguiente; **rechazado** (`n` y `reject`), no se escribe, el modelo lo sabe y puede responder u ofrecer otra cosa;
- si el modelo propone **otra vez el mismo cambio** que rechazaste (el mismo fichero con el mismo resultado, aunque lo escriba con otras líneas de contexto): `the model proposed again a change you rejected in this loop (the same file with the same result); it is not asked again, nothing was written, and the loop stops`;
- la **tercera** caja que rechazas en un mismo mensaje para el bucle: `you rejected 3 changes in this loop; after 2 the next rejection ends it: nothing more is asked or sent, and the loop stops`;
- lo que vuelve al modelo tras un cambio nunca lleva rutas absolutas: un error del sistema se dice por su tipo y su errno;
- una caja **sin respuesta** (caducada, sin decidir, Ctrl+C, una terminal no interactiva): no se escribe nada y el bucle para (`not_approved`, o `interrupted` con Ctrl+C); no se envía nada más;
- como mucho **10 cambios** por mensaje: pasado el tope, `a loop asks at most 10; nothing was asked or written, and the loop stops`;
- las vueltas siguen acotadas por `HARNESS_LOOP_MAX_TURNS` (5 por defecto, 10 como mucho) y una vuelta de cierre sin catálogo;
- `/plan`: la primera vuelta dice `modo plan`, el catálogo no tiene escrituras y un plan de escritura se rechaza con `tool_not_allowed`;
- `/undo` deshace la última **edición** del agente, venga de un mensaje o de `/agent`; si después creó ficheros, los nombra (`created by the agent, not removed: <ruta>; delete it by hand if unwanted`) y no los borra (decisión tomada por defecto el 2026-11-29, pendiente de confirmar);
- `/plan` no escribe, pero lo que lee va al proveedor como en un mensaje (`/workspace send off` lo para);
- lo que no cambia: el harness no lee ni envía lo que nunca se lee, pero una orden aprobada puede leerlo y su salida vuelve al proveedor; el agente no puede proponer una orden que lo nombre (`denied_name_in_argv`) y una salida que parece llevar credenciales se retiene, las dos de mejor esfuerzo (sección «Ejecutar una orden»); `/workspace send off` para el envío (y el bucle ante un desenlace de escritura); `/workspace off` quita las herramientas de la carpeta; un turno con resultados MCP pide su caja con un proveedor no sintético.
- la auditoría: `sqlite3 "$HARNESS_DATA_DIR/harness.sqlite3" "SELECT status, stop_reason, turns FROM loop_runs"` y `"SELECT kind, approval, state FROM workspace_writes"`; ninguna columna guarda la ruta ni el texto.

La demo completa, con el camino rechazado y el modo plan, es `uv run python scripts/demo_agent_default.py` y termina en `demo: PASS`.

## Ejecutar una orden (code-run)

`/run`, en la conversación, ejecuta **un programa** en la carpeta de trabajo después de su caja (change `code-run`). Se teclea entero (`/ru` no lo ejecuta). **Corre con tu cuenta y sin sandbox.**

```sh
#   /workspace <la ruta que imprime>
#   /run python -m pytest -q                 (la caja muestra cada palabra; escribe su código)
#   /run --cwd src --timeout 30 python -m pytest tests/test_app.py
#   /run python -m pytest | tail             (shell_syntax: no hay shell)
```

Qué mirar:
- la caja dice `Run approval requested`, la ruta absoluta del programa (`program:`), la carpeta (`cwd:`), los **nombres** del entorno (`env:`), los límites, `source:   /run, typed by you`, `output:   its output is shown here only, sent nowhere` y el aviso `NO sandbox` en la primera línea;
- la caja entera (cabecera, orden y detalles) es **una sola región** que se desplaza entre el título y los botones: Approve, y el código tecleado, solo valen cuando **cada fila** de ella ha estado en la pantalla (Page Down; `End` solo no basta: dice cuántas filas faltan). En una ventana demasiado pequeña la caja lo dice y Approve no se habilita;
- debajo, `command:` y una fila `argv[n]` por palabra, cada una como cadena JSON (`argv[1]  "t.py"`): un espacio, unas comillas o un invisible dentro de una palabra se ven, y una palabra no puede parecer otra fila;
- si una palabra nombra un fichero que el harness nunca lee (`.env`, `id_rsa`, `.git/config`…), una línea `names:` lo dice: tecleada por ti, corre;
- debajo, las primeras filas son `program:` (la ruta absoluta y el fichero real) y `cwd:` (la carpeta entera); la cabecera no lleva rutas, así que una ruta larga no la alarga;
- si una palabra nombra un fichero de la carpeta (`t.py`), una línea `files:` avisa de que se lee al correr: su contenido no forma parte de la aprobación;
- tras aprobar, `run: approved; starting …` (se dice antes de arrancar: todavía puede no arrancar), después la salida de cada flujo (`stdout: N bytes, L lines`) con el prefijo `| ` y, **al final**, lo que pasó: `ran: …: exit N in X s; its process group was ended; a program that left the group is not tracked; its output is above (foreign text)`. Ninguna salida, por larga que sea, va detrás de esa línea;
- con un plazo vencido, `stopped at its timeout of N s`; con Ctrl+C, `interrupted (Ctrl+C)`; en los dos casos se termina su grupo de procesos (no lo que salió de él), y la línea añade `it may have done only part of its work: check the folder`;
- lo que pasó se ve **siempre** sin desplegar nada (ver «El resultado de cada aprobación», abajo): `not run: …: rejected; nothing was run`, `refused: run: start_failed: …; nothing was run` o `uncertain: …; check the folder`;
- los rechazos sin caja: `shell_syntax` (salvo el `;` de `find -exec`), `program_refused` (`bash`, `sudo`…: una comodidad, no un control), `command_not_found`, `cwd_outside` (`--cwd ..`), `argv_invalid_character` (un espacio que no es U+0020), `no_workspace`, `workspace_busy`;
- la auditoría: `sqlite3 "$HARNESS_DATA_DIR/harness.sqlite3" "SELECT source, state, code, program, exit_code, stop_reason FROM workspace_runs"`; ninguna columna guarda una palabra, una ruta ni la salida.

`HOME` pasa: la orden puede leer `~/.ssh`, `~/.aws`, `~/.npmrc`, `~/.netrc`, `~/.gitconfig` y el llavero de macOS. Lo que necesitan las herramientas habituales con la lista blanca del entorno: `uv` y `npm` usan `HOME` y `PATH`; `pytest`, solo `PATH`. Un `.venv` activado no se hereda (`VIRTUAL_ENV` no pasa): usa `uv run pytest` o `.venv/bin/python -m pytest`. Un `uv sync` o `npm install` detrás de un proxy falla: los proxies no pasan.

El agente también propone órdenes (un mensaje normal o `/agent`; nunca `/plan`):

```sh
#   /workspace <la ruta>
#   arregla la suma y corre las pruebas      (lee, propone el cambio con su caja, propone la orden con su caja)
```

Qué mirar:
- la primera vuelta dice `… and 1 run tool (each command asks you in its own box)`;
- la caja de la orden es la de `/run`, con `source:   the model's plan <id>, step 1 (a proposal: you decide)` y `output:   its output is sent to <proveedor> as data in the next turn of this loop; a command can read any file your account can, including ones the harness itself never reads`;
- una orden del modelo que nombra un fichero que el harness nunca lee (en una palabra, tras `=`, `:` o `@`, o como carpeta), o con un patrón que puede nombrarlo (`find . -name .e*`, `cat *.pem`, `*`): `refused: denied_name_in_argv`, **sin caja**, y el modelo lo recibe como dato. Es de mejor esfuerzo: `python -c "open('.e'+'nv')"`, `grep -r password .` o `tar czf - .` no lo nombran;
- una línea de la salida que parece llevar una credencial (`PGPASSWORD=…`, `KEY=…`, `"password": "…"`, una URL con contraseña, `.netrc`, `Authorization:`, un token hexadecimal suelto): esa línea va como `[withheld: looked like a credential]` y el resto vuelve; tú ves todo y una línea `withheld from <proveedor>: N lines of it, because it looked like a credential …`, y la del plan dice `without the withheld lines (above)`. Con una clave privada o más de 5 líneas así, el modelo recibe solo `run: exit N in X s` y `output withheld: …`. Una salida normal de pruebas (`tests/test_auth.py::test_password_reset PASSED`, `assert token == expected`, `--password=PASSWORD`) vuelve entera, aunque a veces una línea puede retenerse de más. **Lo que no ven, de más a menos probable:** una lectura recursiva o con comodín que hace el propio programa (`grep -r password .`, `find . -exec cat {} ;` sin nombrar el fichero, `tar czf - .`, `cp -r . /tmp/x`, `rg`, `git grep`), un nombre armado al correr (`python -c "open('.e'+'nv')"`, una variable de entorno), un script de la carpeta que lee el fichero, un homoglifo (una letra cirílica en `.env`), un secreto corto sin nombre delante, una clave sin marcas de forma desconocida o partida entre stdout y stderr. Y al revés: una salida normal puede quedar retenida en parte (una línea con algo que parece un secreto); el resto de la salida vuelve igual;
- una palabra que nombra un fichero que el agente escribió en esta sesión: línea `written:`;
- aprobada, la vuelta siguiente lleva `--- paso 1 de 1 (r): workspace.run …: run: exit N in X s; …` y la salida tras `| `, con las rutas absolutas como `<path>`;
- rechazada (`n` y `reject`), el modelo recibe `not run: the person rejected it in its box`; si vuelve a proponer la misma orden: `the model proposed again a command you rejected in this loop …, and the loop stops`, sin caja;
- un plan con una lectura y una orden, o con dos órdenes: `plan refused: mixed_plan`;
- la sexta orden de un mensaje: `refused: run_limit: this loop already ran 5 commands`, sin caja;
- `/plan` con una orden: `tool_not_allowed`, sin caja;
- la auditoría enlaza la orden con su plan: `SELECT r.source, r.approval, c.plan_id IS NOT NULL, c.plan_step FROM workspace_runs r JOIN tool_calls c USING (call_id)`.

La demo completa, con los casos negativos, el plazo y el agente, es `uv run python scripts/demo_code_run.py` y termina en `demo: PASS`.

## El resultado de cada aprobación (outcome-always-visible)

Después de decidir una caja, el harness dice en una línea qué pasó. Vale para **todas** las aprobaciones: una orden (`/run` o del modelo), un fichero nuevo o una edición, `/undo`, una nota (`/remember`), un plan (`/plan`), el envío de los resultados de `/agent` y el paso de una Skill. Hay tres estados:

| Estado | Qué significa | Ejemplos |
|---|---|---|
| `done` | se hizo | `ran: …: exit 0 …`, `written: …`, `undone: …`, `remembered: …`, `plan: … completed: …`, `applied: …` y `skill: run … is completed` |
| `not done` | no se hizo: lo rechazaste, no contestaste o el harness lo rechazó, con su motivo | `not run: …: rejected; nothing was run`, `refused: run: start_failed: …; nothing was run`, `not written: …`, `refused: undo: created_file: …`, `plan: … was rejected; nothing was run`, `… the results were not approved to be sent …`, `skill: run … is cancelled` |
| `uncertain` | puede haberse hecho o no: dice qué mirar | `uncertain: …; check the folder`, `… check the file`, `… check the vault`, `ran: …: stopped at its timeout …; it may have done only part of its work: check the folder`, `skill: run … is uncertain` |

Qué mirar en la pantalla completa (`main.py chat`), a 80x24, 100x30 y 120x40:
- la línea es **un bloque propio**, debajo del bloque de la caja: empieza con su estado en palabras sobre un fondo de color (`done` verde, `not done` amarillo, `uncertain` rojo) y lleva una barra del mismo color a la izquierda. **Nunca se pliega**: no hace falta pulsar Enter ni hacer clic para leerla, y no se puede seleccionar ni cerrar sola;
- la pantalla baja hasta ella al llegar. Con una orden, la salida va **antes** y llega plegada si es larga (`… N more lines · enter/click to expand`): el resultado queda debajo, a la vista;
- `run: approved; starting …` (antes `running`) se dice antes de arrancar y queda dentro del bloque de la caja; lo que pasó es la línea de después;
- un turno con un resultado `not done` o `uncertain` no se pliega solo, y su línea plegada dice `not done` o `uncertain`;
- si en un turno llegan varios resultados (un plan de varios ficheros, las vueltas de un bucle), la pantalla se queda en el **primero `uncertain`** o, si no hay, en el primero `not done`, aunque lleguen más bloques detrás; el pie cuenta lo que hay debajo. Los pasos de un plan que no se pidieron porque uno anterior lo paró son **una sola línea** (`plan: …: steps 2-8 of 8 not run (7 file change(s)): an earlier change was not written`);
- una respuesta del modelo, un fichero o la salida de una orden que escriban `done  ran: …` o `not done  refused: …` se ven dentro de su marco de texto ajeno, sin fondo de color: el fondo de un estado solo lo pone el harness;
- `/copy` y `/copy all` copian la línea sin la etiqueta del estado (los mismos caracteres que en el modo plano).

En el modo plano (`chat --plain`) y en los subcomandos (`workspace write`, `memory remember`, `plan`, `skill run`) nada se pliega: la línea es la misma y es la última que se dice de esa aprobación.

## Windows

Es el mismo código, sin ramas por plataforma. En Windows queda **NOT RUN** hasta ejecutarlo en el PC de pruebas (`openspec/changes/workspace-tools/tasks.md` 8.1 y 8.2). Las órdenes, en PowerShell:

```powershell
uv run pytest tests/unit/test_workspace_paths.py tests/unit/test_workspace_root.py tests/unit/test_workspace_rules.py tests/unit/test_workspace_output.py tests/unit/test_workspace_audit.py tests/security/test_workspace_confinement.py tests/integration/test_workspace_cli.py tests/unit/test_workspace_shell.py -rs
uv run python scripts/demo_workspace.py
uv run pytest tests/unit/test_workspace_write.py tests/security/test_workspace_write_confinement.py tests/unit/test_workspace_write_shell.py tests/unit/test_workspace_write_audit.py tests/integration/test_workspace_write_cli.py -rs
uv run python scripts/demo_workspace_write.py
uv run pytest tests/unit/test_workspace_undo.py tests/unit/test_workspace_undo_shell.py tests/unit/test_workspace_undo_audit.py -rs
uv run python scripts/demo_workspace_undo.py
uv run pytest tests/unit/test_agent_default.py -rs
uv run python scripts/demo_agent_default.py
uv run pytest tests/unit/test_workspace_run.py tests/unit/test_workspace_run_flow.py tests/unit/test_workspace_run_shell.py tests/unit/test_workspace_run_step.py tests/unit/test_workspace_run_review.py tests/security/test_workspace_run_structure.py -rs
uv run python scripts/demo_code_run.py
```

Qué hay que mirar allí:
- las uniones de directorio reales: `mklink /J` en `cmd` y después `workspace read` a través de ella;
- `st_nlink` de un enlace duro de NTFS (`mklink /H`);
- un `a.txt:x` y un `NUL` reales: se rechazan por la forma antes de tocar el disco;
- un nombre corto 8.3: `dir /x` lo muestra, y tiene que dar `not_found`;
- una raíz de más de 240 caracteres.

- (code-run) `/run --timeout 2 python tree.py` de la demo: el hijo deja de escribir `beat.txt` (Job Object); `/run cmd /c dir` y `/run x.bat` dan `program_refused`; un `python.exe` en la carpeta **no** gana al del PATH, ni con `PATHEXT` cambiado después de arrancar; un `git` reescrito en el sitio con su tamaño y su `mtime` (allí `st_ctime` es la creación) — anotar si corre;
- (B3) editar un fichero abierto en otro programa (el Bloc de notas): tiene que dar `target_busy` y dejarlo como estaba;
- (B3) `workspace write` en una unidad FAT o exFAT (sin enlaces duros): tiene que dar `write_failed` sin dejar temporales.
- (B4) `/undo` de un fichero abierto en otro programa: tiene que dar `target_busy` y dejarlo como estaba.
- (B5) `uv run pytest tests/unit/test_workspace_search.py tests/security/test_workspace_search_confinement.py tests/unit/test_workspace_search_shell.py -rs` y `uv run python scripts/demo_workspace_search.py`: que el proceso que busca arranca desde el entorno de `uv` con solo `SYSTEMROOT`, que `(a+)+$` lo deja muerto (`pattern_too_slow`) en menos de 3 s, que el temporizador de `faulthandler` lo cierra solo (`test_a_matcher_left_searching_ends_itself`) y que el listado sin descriptor ve una carpeta cambiada (`test_a_folder_replaced_by_another_after_its_check_is_not_listed[identity-after]`). Con `-rs` se ven los dos que se omiten allí: el tope de procesador y el harness que sale en mitad de una búsqueda.

Los tests de enlaces simbólicos se omiten si la cuenta no puede crearlos.

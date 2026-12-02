# Proposal

## Why

Hoy el harness puede leer la carpeta de trabajo, pero no puede cambiar **ningún** fichero de ella. Medido el 2026-11-28 en macOS sobre `origin/develop` = `1f8b275`:

- la tabla del servidor interno `workspace` tiene **2** herramientas, `list` y `read` (`harness/workspace/server.py`, `TOOLS`), las dos de lectura;
- un plan que pide `workspace.edit` se rechaza con `tool_not_allowed` al leerlo (design B2-8 de `workspace-tools`);
- la política de la pasarela deniega toda herramienta de escritura con `write_requires_approval` (`harness/mcp/policy.py`, `decide_before_start`).

Es el paso **2.2** del Hito 2 del plan por hitos (`docs/plan/2026-11-27-plan-por-hitos.md`): «crear y editar con el diff exacto y aprobación; leer antes de editar; sin borrar ni mover». Es el tramo **B3** del diseño de `workspace-tools` (D8–D11, D13), que este change implementa en su versión fina y cuyas decisiones corrige donde el dueño decidió otra cosa.

Tres cifras del mismo día condicionan el diseño:

- `string_refusal("a\tb")`, `("x y")` y `("x‮y")` dan `invisible_character`; `"ok = 1"` pasa. Es la regla de las cadenas del plan, y se aplica igual a cada línea que se escribe.
- `MAX_CONTENT_BYTES` = **32 768** (tope de lo que muestra una caja) y `FILE_MAX_BYTES` = **262 144** (tope de un fichero de la carpeta).
- Un plan cabe en **16 384** bytes (`MAX_PLAN_BYTES`).

## What Changes

- **Dos herramientas nuevas en el servidor interno `workspace`:**
  - `write {path, lines}` crea un fichero **nuevo**. Si el nombre existe, o existe con otras mayúsculas, se rechaza (`exists`, `name_collision`). La carpeta que lo contiene tiene que existir (`parent_missing`).
  - `edit {path, old_lines, new_lines}` sustituye un texto exacto que aparece **una sola vez** (`no_match` si no aparece, `ambiguous_match` si aparece más de una vez). Solo vale para un fichero **leído en esta sesión y que no ha cambiado desde esa lectura** (`not_read`, `changed_since_read`), por identidad y por SHA-256.
- **El mismo confinamiento que las lecturas, reutilizado:** forma de la ruta, camino real sin enlaces, enlaces duros fuera, nombres prohibidos, solo UTF-8, topes de tamaño. Además, nunca se escribe en un componente oculto (`hidden_target`). Cada línea nueva cumple la regla de las cadenas del plan: sin tabuladores, `\r`, controles, U+2028/2029 ni caracteres bidi, y sin credenciales.
- **Escritura atómica:** un temporal en la misma carpeta, comprobación de identidad de la carpeta y del destino justo antes de publicar, `os.link` para crear (nunca pisa) y `os.replace` para editar, y una relectura del resultado. Se conservan el fin de línea (LF o CRLF), el BOM, el salto final y los permisos.
- **Una aprobación por fichero.** La caja muestra el diff unificado exacto (para `write`, el fichero entero como líneas añadidas). La aprobación va ligada a un hash propio que ata los bytes nuevos, el SHA-256 anterior y el SHA-256 de lo mostrado; al aplicar se recalcula todo y, si algo difiere, no se escribe (`changed_since_prepare`). Rechazar, dejar caducar o pulsar Ctrl+C no escribe nada.
- **Una credencial en el contenido nuevo se rechaza**, nunca se enmascara: enmascararla haría que lo escrito no fuera lo mostrado.
- **Dos superficies:**
  - la CLI, para la demo: `main.py workspace write|edit --root <carpeta> …`, con la caja en el terminal y el código tecleado;
  - la conversación: pasos `workspace.write` y `workspace.edit` en `/plan`, nunca aprobados por regla. En `/agent` una escritura se rechaza en esta versión.
- **La copia previa para el `/undo` de B4** se guarda antes de publicar en el directorio de datos (`workspace-undo/`, fichero privado, las 20 últimas), nunca en SQLite.
- **Auditoría:** fila en `tool_calls` (`operation = 'write'`) y fila en una tabla nueva `workspace_writes` (migración **012**) con HMAC de la ruta, tamaños, la decisión y el hash de la aprobación; ninguna ruta ni texto.
- **Fila nueva de la matriz SEC:** SEC-16 · Escritura en la carpeta de trabajo (D17 de `workspace-tools`).

## Qué NO entra en el alcance

- **No hay sandbox ni aislamiento.** Lo que se escribe con aprobación puede ser código que otra herramienta de la persona ejecute después (`Makefile`, `package.json`, un test). La caja lo dice; el harness no lo impide.
- No hay `delete`, `move`, `rename`, `chmod`, `patch` multifichero, `replace_all` ni ediciones aproximadas.
- No se crean carpetas: `write` necesita que la carpeta de destino ya exista.
- No hay `/undo` (B4): solo se guarda la copia previa que lo hará posible.
- No hay escrituras en `/agent`: el bucle se para y no escribe nada.
- No hay `grep` ni `glob` (B5), ni reconciliación de una escritura interrumpida más allá de marcarla `uncertain` al volver a arrancar.
- No se puede escribir un tabulador ni editar las líneas que lo necesitan (decisión 8 de `workspace-tools`, confirmada aquí).
- No hay bloqueo entre procesos: si la CLI y la conversación escriben a la vez el mismo fichero, la comprobación del hash lo detecta y queda la ventana de milisegundos que D9 de `workspace-tools` ya documenta.
- No se modifica ninguna capacidad vigente. Grep del 2026-11-28 sobre `openspec/specs/` (`grep -rln -i "workspace\|carpeta de trabajo\|editar un fichero" openspec/specs/`): **0** ficheros. `workspace-files` y `tool-policy` viven en changes sin archivar (`workspace-tools`, `mcp-gateway`, `code-mode`); este change añade su propia capacidad y no edita sus deltas.

## Corte, riesgo, SEC y plataformas

- **Corte:** Corte 12 · Herramientas de la carpeta de trabajo (`docs/plan/2026-11-24-ai-harness-cortes.md`), tramo B3. Hito 2, paso 2.2 del plan por hitos.
- **Riesgo:** **N2**: escribe en ficheros de la persona.
- **SEC que cubre:** 01 (credencial en el contenido nuevo, rechazada; ruta en HMAC), 03 (el texto del modelo nunca aprueba ni elige sin la caja), 04 (traversal, enlaces, enlaces duros, TOCTOU al publicar), 05 (herramienta o argumento fuera de la tabla; el tipo `lines` solo en la tabla interna), 07 (escritura interrumpida, `uncertain`, nunca se reaplica), 12 (diff y hash exactos, uso único, caducidad), 15 (topes de fichero y de diff) y la fila nueva **SEC-16**.
- **Plataformas:** la puerta es macOS. El mismo código corre en Windows, sin `sys.platform` ni `os.name` en `harness/workspace`; en Windows queda **NOT RUN**: `os.replace` con el destino abierto por otro programa (`target_busy`), `os.link` en NTFS y los permisos.

## Capabilities

### New Capabilities

- `workspace-write`: crear y editar ficheros de la carpeta de trabajo con el diff exacto, una aprobación por fichero, leer antes de editar, escritura atómica, copia previa y auditoría sin contenido.

### Modified Capabilities

Ninguna en `openspec/specs/` (grep de arriba).

## Impact

- **Código nuevo:** `harness/workspace/write.py` (preparar, mostrar, ligar y aplicar un cambio), `harness/workspace/write_flow.py` (la caja de cada fichero en `/plan` y en la CLI), `harness/workspace/undo.py` (la copia previa), la migración `012_workspace_writes.sql`.
- **Código que cambia:** `harness/workspace/server.py` (dos herramientas y el registro de lecturas), `codes.py`, `commands.py` (`write` y `edit` en la CLI); `harness/mcp/config.py` (tipo `lines`, solo en la tabla interna), `policy.py`, `plan.py` (pasos de escritura del servidor interno y `mixed_plan`), `plan_prompt.py`, `plan_flow.py` (un plan de escrituras va a su propio flujo); `harness/shell/conversation.py`.
- **Dependencias:** ninguna nueva (`difflib`, `os`, `stat`, `base64`).
- **Documentación:** `SECURITY.md`, `docs/security/sec-matrix.md` (SEC-16), `sec-states.json`, `scripts/check_sec_matrix.py`, `docs/security/known-debt.md`, `docs/runbook/workspace-tools.md` («Probar escribir y editar»), el plan por cortes y el plan por hitos.

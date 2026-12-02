# Design

## Context

El motivo y las cifras están en `proposal.md`. Este change es el tramo B3 de `workspace-tools`, cuyo diseño (D8–D13) ya describe escrituras con diff y aprobación. Aquí se mide lo que existe en `origin/develop` = `1f8b275` (2026-11-28, macOS) antes de diseñar sobre ello:

| Pieza | Dónde | Medido |
|---|---|---|
| Confinamiento de una ruta | `harness/workspace/paths.py`: `check_relative`, `locate`, `read_located` | Tres fases; la tercera comprueba identidad y `st_nlink` sobre el descriptor. Se reutiliza tal cual (D3). |
| Reglas fijas | `harness/workspace/rules.py`: `check_names`, `decode_checked`, `FILE_MAX_BYTES` = 262 144 | Se reutilizan; `hidden_target` es nuevo y solo para escribir (D3 de `workspace-tools`). |
| Cadenas del plan | `harness/mcp/plan.py`: `string_refusal` | Rechaza `\t`, U+2028 y U+202E (medido, `proposal.md`). Se aplica a cada línea nueva (D4). |
| Política | `harness/mcp/policy.py`: `decide_before_start` | Toda `operation: write` da `write_requires_approval` antes de cualquier servidor. No cambia: la pasarela sigue sin poder escribir (D6). |
| Auditoría de la carpeta | `011_workspace_events.sql` | El `CHECK` de `code` enumera exactamente `codes.CODES` (`tests/unit/test_workspace_audit.py`): un motivo nuevo exigiría reconstruir la tabla (D8). |
| Migraciones | `harness/storage/migrations/` | Existen 001–011 y 013; ninguna rama remota tiene una 012 (`git ls-tree` de `origin/feature/copilot-turn-speed` y de las demás, 2026-11-28). |
| Caja de aprobación | `PlanView.approval` y `approvals.decide` | `decide` solo necesita el texto mostrado y un hash; la caja de la pantalla completa no cambia (D5). |
| Escritura publicada | `harness/memory/decisions.py`: temporal exclusivo, `fsync`, `os.link` | Patrón probado para crear sin pisar; aquí se añade `os.replace` para editar (D7). |

## Goals / Non-Goals

**Goals:**
- Que ningún byte de la carpeta cambie sin que la persona haya aprobado, en su caja, exactamente ese cambio.
- Que lo mostrado, lo hasheado y lo escrito sean lo mismo, comprobado por hash al aplicar.
- Que el confinamiento sea el de las lecturas, el mismo código, sin bifurcarlo.

**Non-Goals:**
- Aislamiento: el harness no es un sandbox y no lo dice.
- Ergonomía de OpenCode: ni `replace_all`, ni ediciones aproximadas, ni crear carpetas, ni varias escrituras en una caja.
- Escrituras dentro de `/agent`.

## Decisions

### D1. Una aprobación por fichero, en vez de una por plan

- **Qué.** Cada paso `write` o `edit` de un plan abre su propia caja, en orden. El primer paso que no se aplica (rechazado, caducado, sin decidir, refusado o `uncertain`) para el plan: los siguientes no se preparan y se dicen `not run`.
- **Por qué.** Es la decisión del dueño para este tramo: «una aprobación por cambio de fichero». La caja de un solo fichero es más corta, y rechazar uno no obliga a rechazar los demás que ya se vieron.
- **Alternativas rechazadas.**
  - Una caja para todo el plan (D10 de `workspace-tools`): el dueño decidió otra cosa; además, una caja de diez diffs es la que se aprueba sin leer.
  - Seguir con los siguientes pasos tras un rechazo: el modelo pudo escribir el paso 2 contando con el 1.
- **Impacto.** D10 de `workspace-tools` queda sustituida por esta para las escrituras; requisito «Una aprobación por fichero ligada a lo mostrado»; tareas 3.x.

### D2. Contenido como lista de líneas y la regla de las cadenas del plan para cada una

- **Qué.**
  - `write {path, lines}`: el texto es `"\n".join(lines) + "\n"`, LF, sin BOM. Una lista vacía da `no_change`.
  - `edit {path, old_lines, new_lines}`: `"\n".join(old_lines)` tiene que aparecer exactamente una vez en la vista LF del fichero.
  - Cada línea nueva pasa `string_refusal`. Sus motivos se traducen a los de la escritura: `invisible_character` → `invisible_in_content`, `not_nfc` → `not_nfc_content`, `credential_in_plan` → `credential_in_content`. Se comprueba **en el módulo de escritura**, venga el contenido de un plan o de un fichero de la CLI: el plan ya lo comprobó, y esta es la segunda capa.
  - El texto resultante entero pasa `secret_kinds` (también sin invisibles): una credencial partida entre dos líneas también se rechaza.
- **Por qué.** El formato del plan no cambia (`ai-harness/plan/1`): solo un tipo de argumento nuevo. Rechazar en vez de escapar hace que lo mostrado sea lo escrito sin traducción.
- **Alternativas rechazadas.**
  - Un campo `content` con `\n` escapados: exige una excepción a la regla de las cadenas en el campo de más riesgo.
  - Enmascarar la credencial y escribir: lo escrito dejaría de ser lo mostrado, o se escribiría el texto enmascarado y se rompería el fichero.
  - Permitir tabuladores en la CLI: dos reglas para el mismo módulo; un `Makefile` sigue sin poder editarse (límite aceptado).
- **Impacto.** Requisitos «Contenido que se puede mostrar tal cual», «Crear solo un fichero nuevo» y «Editar por texto exacto y único»; tipo `lines` (D6).

### D3. El confinamiento de las lecturas, reutilizado, y lo que se añade para escribir

- **Qué.** `write` y `edit` llaman a las mismas funciones que `read`: `check_relative`, `check_names`, `locate` y, para `edit`, `read_located` y `decode_checked`. Para escribir se añade:
  - `hidden_target`: un componente que empieza por punto;
  - `write`: la carpeta de destino se localiza con `locate`; si falta, `parent_missing` (no se crean carpetas); el nombre no puede estar en `os.listdir` (`exists`) ni coincidir con una entrada tras NFC y `casefold()` (`name_collision`);
  - `edit`: un fichero sin el bit de escritura del dueño da `read_only` (no se le quita el bit).
- **Por qué.** Bifurcar el confinamiento sería tener dos reglas que mantener y que probar; las lecturas ya tienen 55 mutaciones muertas (`workspace-tools` 2.12).
- **Alternativas rechazadas.**
  - Crear las carpetas que falten (D9 de `workspace-tools`, hasta 4 niveles): más superficie (carpetas nuevas en el hash, en la copia previa y en el futuro `/undo`) para la primera versión. Queda como decisión del dueño (tasks 6.1).
- **Impacto.** Requisito «Mismo confinamiento que las lecturas»; `harness/workspace/write.py`.

### D4. Leer antes de editar: un registro en memoria por carpeta

- **Qué.** El `Folder` de la conversación lleva un registro `ruta relativa → (sha256, st_dev, st_ino)` que llena cada `read` terminado con éxito del servidor interno (aunque sea de un rango). `edit` da `not_read` si la ruta no está y `changed_since_read` si el fichero actual no tiene ese SHA-256 o esa identidad. Una escritura aplicada guarda en el registro el fichero nuevo. Elegir otra carpeta crea otro `Folder` y, con él, un registro vacío.
  - **En la CLI** cada orden es un proceso, así que no hay sesión que recuerde: `main.py workspace edit` exige `--read-sha256 <hex>`, al menos los 12 primeros caracteres del SHA-256 que imprimió `main.py workspace read`. La identidad no se comprueba en la CLI.
- **Por qué.** Decisión 4 del dueño en `workspace-tools`: obligatorio y por identidad y hash. En la CLI la persona prueba que leyó citando el hash; un registro en disco necesitaría una sesión de CLI que no existe.
- **Alternativas rechazadas.**
  - Guardar el registro en SQLite: el SHA-256 de un fichero sin clave permite confirmar una suposición sobre su contenido.
  - Que la CLI lea el fichero por su cuenta antes de editar: la regla dejaría de decir nada.
- **Impacto.** Requisito «Leer antes de editar»; `server.WorkspaceServer.call`, `Folder.reads`, `commands.py`.

### D5. La caja: el diff exacto y un hash que ata lo mostrado

- **Qué.**
  - **El diff.** `difflib.unified_diff` sobre las líneas de la vista LF de antes y de después, tres líneas de contexto, rutas `a/<ruta>` y `b/<ruta>` (`/dev/null` para un `write`). Cada línea del diff pasa por `render.visible`: un tabulador, un control o un carácter bidi del fichero anterior se ve como `<U+XXXX>`. Las líneas añadidas no pueden tenerlos (D2).
  - **La cabecera** la escribe el harness: tipo, ruta, carpeta (su HMAC corto), bytes antes y después, `+a −b`, fin de línea, BOM, salto final, modo, el aviso fijo «este fichero se escribe con tu cuenta; otra herramienta puede ejecutarlo después», el hash y la caducidad.
  - **El hash.** SHA-256 de `ai-harness/workspace-change/v1\n` más el JSON canónico de: formato `ai-harness/workspace-change/1`, sesión, origen (plan y paso, o `cli`), HMAC de la carpeta (ruta e identidad), ruta relativa, tipo, SHA-256 anterior o `absent`, SHA-256 y longitud de los bytes nuevos, modo, fin de línea, BOM y **SHA-256 del diff mostrado**.
  - **La decisión** se toma con `approvals.decide` (botones en la pantalla completa, código de 8 caracteres en el modo plano y en la CLI). Una respuesta después de `approval_ttl_s` es `expired`; lo que se escribe tras un Ctrl+C (`withdraw_pending_interrupt`) es `undecided`; una terminal que no es interactiva es `undecided`.
  - **Al aplicar**, el diff se vuelve a calcular desde los bytes releídos y los nuevos; si su SHA-256 no es el aprobado, `changed_since_prepare`.
- **Por qué.** La `Proposal` de los Skills normaliza el contenido (cambia tabuladores y CRLF) y no sirve para bytes de código (`workspace-tools` D10, medido). Un formato con su dominio impide que la aprobación de un plan de lecturas o de un Skill valga aquí.
- **Alternativas rechazadas.**
  - Ligar solo los bytes nuevos: la caja podría mostrar otra cosa sin que el hash cambie.
  - Mostrar el fichero nuevo entero también en `edit`: no se ve qué cambia y no cabe en 32 KiB.
- **Impacto.** Requisitos «Una aprobación por fichero ligada a lo mostrado» y «Fichero cambiado mientras la caja está abierta»; SEC-12 y SEC-16.

### D6. El plan: escrituras solo del servidor interno, nunca por regla, nunca en `/agent`

> **Sustituida en parte (2026-11-29, decisión del dueño; change `agent-by-default`, D1 a D3):** «`/agent` no escribe» y «solo `/plan` escribe» ya no valen: escribe el agente (un mensaje normal o `/agent`), con la misma caja por fichero, y `/plan` es el modo plan, que no escribe. «Un plan que mezcla lecturas y escrituras se rechaza (`mixed_plan`)» deja de ser decisión del dueño; `agent-by-default` D3 la vuelve a decidir y la mantiene. Lo demás de esta decisión sigue igual.

- **Qué.**
  - **Tipo `lines`** en `harness/mcp/config.py`: lista de cadenas con `max_items` y `max_length`. La lista MCP local lo rechaza al cargar (`lines` es del harness); `free_argument` lo cuenta como texto libre.
  - **`decide_before_start` no cambia**: sigue denegando toda escritura. El lector del plan acepta un paso denegado con `write_requires_approval` solo si el servidor es interno y declara que sus escrituras van por diff (`InternalServer.writes_by_diff`). Un paso de escritura de un servidor MCP sigue siendo `write_not_allowed`.
  - **`mixed_plan`**, motivo nuevo de la lista cerrada: un plan con escrituras no puede tener lecturas.
  - **`approve_and_run`**: un plan con escrituras nunca llega a la regla `auto_read` ni a `execute_plan`. Va a `PlanSetting.run_writes`, que da la conversación; sin él, o con `loop_to` puesto (`/agent`), no se escribe nada (`writes_only_in_plan`).
  - **El catálogo** de `/plan` lista `workspace.write` y `workspace.edit` cuando hay carpeta, con una regla más en las instrucciones; el de `/agent`, no.
  - **Dos capas en `/agent`** (añadido al implementar): la vista de la política del bucle (`with_workspace(..., writes=False)`) no tiene las herramientas de escritura, así que un plan del bucle que las nombra se rechaza como `tool_not_allowed` antes de `approve_and_run`; y `approve_and_run` las rechaza igualmente con `loop_to` puesto. Cada capa tiene su test y su mutación (`tasks.md` 7.1).
- **Por qué.** La pasarela sigue sin poder escribir: un error en el lector del plan no basta para escribir, porque solo `run_writes` escribe y solo tras su caja. `/agent` con escrituras necesitaría decidir qué vuelve al modelo y cómo se para el bucle en cada caja; para la primera versión basta con que no escriba.
- **Alternativas rechazadas.**
  - Que `decide_before_start` permita las escrituras del servidor interno: `mcp call` y `execute_plan` pasan por ella, y bastaría un fallo en otro sitio para escribir sin caja.
  - Escrituras en `/agent` ya: más superficie (resultado de una escritura como dato, consentimiento, caja por vuelta) sin demo que lo pida.
- **Impacto.** Requisito «Escrituras solo desde /plan y nunca mezcladas»; `config.py`, `policy.py`, `plan.py`, `plan_prompt.py`, `plan_flow.py`.

### D7. Aplicar: temporal, comprobación de identidad, publicación, relectura

- **Qué.** Con la aprobación concedida y sin caducar:
  1. se vuelve a confinar y a leer (`edit`) o a listar (`write`): otra identidad, otro SHA-256, otro diff o un nombre que apareció dan `changed_since_prepare`;
  2. se guarda la copia previa (D9);
  3. se crea `.<nombre>.ai-harness-<16 hex>.tmp` en la misma carpeta con `O_CREAT | O_EXCL | O_NOFOLLOW | O_BINARY`, se escriben los bytes, `fsync`, y para `edit` `chmod` con los bits del fichero anterior; un fichero nuevo toma `0o666` menos la `umask`;
  4. justo antes de publicar, `lstat` de la carpeta (misma identidad que al localizarla) y del destino (misma identidad en `edit`, ausente en `write`);
  5. se publica: `write` con `os.link(temporal, destino)`, que falla si el nombre existe y por eso nunca pisa; `edit` con `os.replace`. Un `PermissionError` u otro fallo de `os.replace` da `target_busy`; en todos los fallos antes de publicar se borra el temporal;
  6. se relee el destino por el camino de las lecturas: su SHA-256 tiene que ser el aprobado y tiene que resolver dentro de la carpeta. Si no, o si algo falla después de publicar, el resultado es `uncertain` y no se reintenta.
- **Por qué.** El patrón de `decisions.py` (temporal exclusivo, `fsync`, `os.link`) más `os.replace` para un fichero que existe. La comprobación del paso 4 cierra la carrera hasta donde la cierran las lecturas: sin `openat` portable, la carpeta intermedia se comprueba por identidad pero no se abre por descriptor.
- **Alternativas rechazadas.**
  - Escribir en el sitio: una caída deja medio fichero.
  - `os.replace` también para crear: pisaría un fichero creado con la caja abierta.
  - Un temporal en el directorio de datos: `replace` entre volúmenes no es atómico.
- **Límites que no se arreglan.** Entre el paso 4 y el 5 otro programa puede escribir el destino y esa escritura se pierde (milisegundos, sin comparar-e-intercambiar portable). Se pierden atributos extendidos, ACL propias y el inode. En Windows, `os.replace` falla si otro programa tiene el fichero abierto: `target_busy` (NOT RUN).
- **Impacto.** Requisitos «Escritura atómica que conserva el formato» y «Escritura interrumpida»; SEC-04, SEC-07.

### D8. Auditoría: `tool_calls` y una tabla nueva `workspace_writes` (migración 012)

- **Qué.**
  - **`tool_calls`**: `server = 'workspace'`, `operation = 'write'`, HMAC de los argumentos canónicos, sus bytes, el plan y el paso (nulos en la CLI). Aplicado: `allowed`/`completed`. Refusado al preparar: como una lectura (forma o nombre: `denied`/`argument_invalid`; lo demás: `allowed`/`failed`/`tool_error`). No aprobado: `denied`/`write_requires_approval`. `uncertain`: `failed`/`tool_error`.
  - **`workspace_writes`** (migración **012**): `call_id`, `kind` (`create`, `edit`), `code` (lista cerrada: `ok`, los motivos de las lecturas y los de la escritura), `approval` (`not_asked`, `granted`, `rejected`, `expired`, `undecided`), `means`, `approval_hash`, `state` (`refused`, `not_approved`, `applying`, `applied`, `uncertain`), HMAC de la ruta, bytes antes, bytes después y bytes del diff.
  - **Mientras se aplica** las dos filas existen en `running`/`applying` y el proceso tiene el `call_lock` de la llamada. Si el proceso muere, la siguiente escritura (CLI o conversación) encuentra la fila `applying` sin dueño y la marca `uncertain` (y la de `tool_calls`, `failed`/`interrupted`). Nunca se reaplica.
- **Por qué.** El `CHECK` de `workspace_events` enumera `codes.CODES`: añadir motivos exigiría reconstruir esa tabla con datos. Una tabla al lado solo añade. La 012 estaba anotada en los comentarios de la 011 y la 013 como reservada para la rama de velocidad, que no la usa (medido, Context).
- **Alternativas rechazadas.**
  - Reconstruir `workspace_events` con la lista ampliada: migración con riesgo sobre filas existentes.
  - Guardar el diff o la ruta: la ruta es contenido de la persona y el repo es público (D7 de `workspace-tools`).
- **Impacto.** Requisito «Auditoría de una escritura sin contenido»; `harness/workspace/audit.py`; `test_storage.py` y los tests de migraciones se ajustan solo añadiendo.

### D9. La copia previa del `/undo` de B4: en el directorio de datos, privada

- **Qué.** Antes de publicar, `HARNESS_DATA_DIR/workspace-undo/<call_id>.json` (carpeta 0700, fichero 0600 creado con `O_EXCL`; en Windows, las ACL heredadas) guarda: formato, HMAC de la carpeta, la ruta relativa, el tipo, los bytes anteriores en base64 (o `null` si no existía), sus SHA-256 de antes y de después, el modo y la fecha. Se guardan las **20** últimas: al escribir una nueva se borran las más antiguas. Si la copia no se puede guardar, no se escribe nada (`write_failed`).
- **Por qué.** El dueño pidió que B3 deje lo que `/undo` necesita, sin texto de ficheros en SQLite. Es D12 de `workspace-tools` con su tope más simple.
- **Alternativas rechazadas.**
  - En SQLite: prohibido (texto del fichero).
  - Solo en memoria: se pierde si el harness muere, justo cuando hace falta.
  - Esperar a B4 para guardarla: los cambios hechos con B3 no se podrían deshacer.
- **Límites.** La ruta relativa y el contenido anterior están en claro en el directorio de datos, como el resto de datos privados del dueño. No caducan por antigüedad hasta B4.
- **Impacto.** Requisito «Copia previa para deshacer»; `harness/workspace/undo.py`; `SECURITY.md`.

### D10. La CLI de la demo

- **Qué.** `main.py workspace write PATH --root R --from FICHERO` y `main.py workspace edit PATH --root R --old FICHERO --new FICHERO --read-sha256 HEX`. Los ficheros de entrada se leen como UTF-8 estricto (hasta 256 KiB) y se parten en líneas por `\n`; un `\r` dentro da `invisible_in_content`. Si el único motivo es un `\r` al final de líneas (un fichero guardado con CRLF, lo normal en Windows), el código es el mismo y el detalle lo dice: `the new content cannot be shown as it would be written: CRLF (Windows) line ends; save it as UTF-8 and LF line ends…` (Windows run 14, C). La CLI mira los bytes del fichero y distingue CRLF, un CR suelto y fines mezclados (con su cuenta), y nombra también un BOM inicial, que es lo que escribe PowerShell 5.1 con su UTF8 (revisión de #80); la regla de las líneas sola no puede distinguir CRLF de un CR suelto y lo dice así. El veredicto y el código no cambian para ninguna entrada. No se convierte: el dueño decidió (revisión de #80) que un `--from` con CRLF para un fichero nuevo sigue rechazado con el mensaje claro. La caja se imprime en stderr con el mismo formato que la conversación y se pide el código en el terminal (`TtyTerminal`); sin terminal interactiva no se escribe nada. Salidas: 0 escrito, 1 rechazado, no aprobado o `uncertain`, 2 mal uso.
- **Por qué.** La demo del dueño necesita poder probarlo sin Copilot ni la pantalla completa; el patrón de `skill run` (código tecleado) ya existe.
- **Alternativas rechazadas.** Pasar el contenido en un argumento: queda en el historial del shell y en la lista de procesos.
- **Impacto.** `harness/workspace/commands.py`; runbook.

## Risks / Trade-offs

- [La persona aprueba un diff sin leerlo] → La caja es de un solo fichero, «Approve» espera a que se vea el final (regla vigente de la caja) y tiene un aviso fijo. **Límite que no se arregla:** la persona es la puerta.
- [El fichero aprobado se ejecuta después con otra herramienta] → El aviso fijo lo dice. **No se impide.**
- [Otro programa escribe entre la última comprobación y la publicación] → Ventana de milisegundos. **Límite que no se arregla** (D7).
- [Un componente intermedio cambia por un enlace entre comprobar y publicar] → Identidad de la carpeta antes de publicar y relectura después. **Límite residual:** sin `openat` portable.
- [Windows: `os.replace` con el fichero abierto] → `target_busy`, limpio. **NOT RUN.**
- [La copia previa guarda contenido de la persona en el directorio de datos] → Privada, 20 como mucho, documentada en `SECURITY.md`.
- [Un plan escribe el paso 1 y el 2 se rechaza] → El 1 queda escrito; el plan lo dice y la copia previa permite deshacerlo cuando llegue B4.

## Migration Plan

- **012_workspace_writes.sql**: solo crea la tabla `workspace_writes` y su índice. El ejecutor aplica toda versión que falte: entra igual en una base en la 011 que en una con la 013.
- **Revertir:** quitar las dos herramientas de `TOOLS` y `run_writes` de la conversación; la tabla queda vacía y `workspace-undo/` se puede borrar a mano.

## Decisiones del dueño

Las que el encargo ya fijó: el modelo propone y el harness ejecuta; nunca se escribe sin aprobar el contenido exacto; leer antes de editar por identidad y hash; sin borrar ni mover; el `/undo` de un nivel en B4 con la copia previa guardada aquí; una aprobación por fichero.

Las que no eran derivables y se tomaron aquí con la opción más segura y fina (el dueño puede revisarlas; están también en `tasks.md` 6.1):

1. `write` no crea carpetas (`parent_missing`).
2. En `/agent` un plan con escrituras no escribe nada y para el bucle (`writes_only_in_plan`).
3. Una credencial en el contenido nuevo se rechaza, nunca se enmascara.
4. En la CLI, «leído» se prueba con `--read-sha256` (12 caracteres como mínimo del SHA-256 que dio `read`), sin identidad.
5. Tras el primer paso no aplicado de un plan, los siguientes no se preparan.
6. La copia previa: JSON privado en `workspace-undo/`, las 20 últimas, sin caducidad por días hasta B4.
7. Sin tabuladores ni `\r` en lo que se escribe, también desde la CLI.
8. Sin `replace_all`.
9. La fila nueva es la **SEC-16** (`code-run`, que también la propone, no está en `develop`).
10. Sin bloqueo entre procesos: dos escrituras simultáneas al mismo fichero las separa el hash, con la ventana de D7.
11. (Revisión de `1adfc1f`, hallazgo 7.) No se escriben los ficheros que Python ejecuta por sí solo: `*.pth`, `sitecustomize.py`, `usercustomize.py` y lo que esté bajo `site-packages/` o `dist-packages/` (`auto_run_target`). El resto de ficheros que otra herramienta puede ejecutar se permite y lo avisa la caja.
12. (Revisión, hallazgo 6.) Una edición no conserva setuid, setgid ni sticky: solo los bits `rwx`, y la cabecera lo dice.

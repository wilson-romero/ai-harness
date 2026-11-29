# Design

## Context

El motivo y las cifras están en `proposal.md`. Este change es el tramo B4 de `workspace-tools` (D12) sobre lo que `workspace-write` dejó (D9). Medido sobre `origin/develop` = `96bb8b7` (2026-11-28, macOS) antes de diseñar sobre ello:

| Pieza | Dónde | Medido |
|---|---|---|
| Copia previa | `harness/workspace/undo.py`, `keep` | JSON `ai-harness/workspace-undo/1` con `call_id`, `folder` (= `server.folder_hmac`, ruta e identidad de la carpeta), `path`, `kind`, `before` (base64 o `null`), `before_sha256`, `after_sha256`, `mode`, `created_at`. Se escribe **antes** de publicar: una copia no implica una escritura aplicada (D1). Las 20 últimas, de todas las sesiones y de la CLI juntas. |
| Estado de la escritura | `workspace_writes` (012): `state` ∈ `refused`, `not_approved`, `applying`, `applied`, `uncertain`; `kind` ∈ `create`, `edit`; `path_hmac` | El `call_id` de la fila es el nombre de la copia previa. `path_hmac` permite atar la copia a su fila sin guardar la ruta (D5). |
| Sesión de una escritura | `tool_calls.plan_id` → `plan_runs.session_id` (009) | Una escritura de `/plan` tiene plan; una de la CLI, `plan_id` nulo (`write_flow`, `WriteCall.plan`). |
| Camino de escritura | `write.apply_change` | Vuelve a confinar y a leer, exige el SHA-256 y la identidad del fichero que se mostró, recalcula el diff, temporal, identidad antes de publicar, `os.replace`, relectura. Con `keep=None` no guarda copia. Se reutiliza tal cual (D6). |
| La caja | `write_flow._run_change` | Muestra, pide `approvals.decide`, trata Ctrl+C (`interrupted`) y la caducidad. Esa parte se saca a una función compartida, sin cambiar su conducta (D2). |
| Migraciones | `harness/storage/migrations/` | 001–014 en `develop`; ninguna rama remota tiene una 015 (`git ls-tree` de `origin/develop`, `origin/feature/workspace-write`, `origin/feature/workspace-default-folder`, `origin/bugfix/workspace-launch-followup`, 2026-11-28). La 015 es de este change. |
| Comandos | `harness/shell/commands.py`, `TABLE` | La ayuda, el analizador y el autocompletado salen de esa tabla: una fila nueva basta. |

## Goals / Non-Goals

**Goals:**
- Que un cambio aprobado por error se pueda deshacer con la misma garantía que se hizo: la persona ve el diff exacto y lo aprueba.
- Que deshacer nunca pise un trabajo posterior: si el fichero ya no es el que escribió el harness, no se toca.
- Que lo único que pueda pedir un deshacer sea la persona, con un comando.

**Non-Goals:**
- Historial de deshacer, rehacer, borrado de ficheros, deshacer lo que escribió la CLI.

## Decisions

### D1. Qué se deshace: la última escritura aplicada por `/plan` en esta sesión

- **Qué.** El objetivo es la fila de `workspace_writes` más reciente (por orden de inserción, `rowid`) cuyo `tool_calls.plan_id` pertenece a un `plan_runs` de la sesión actual y cuyo estado es `applied`, `uncertain` o `applying` (antes se marca como `uncertain` toda fila `applying` sin dueño, `audit.recover_writes`). Las filas `refused` y `not_approved` no cambiaron nada y no cuentan.
  - Sin ninguna, `nothing_to_undo`.
  - Si es `uncertain` (o `applying`), `last_write_uncertain`: el fichero puede o no haber cambiado, y no se deshace sobre algo que no se sabe. Nunca se salta a una escritura anterior.
- **Por qué.** «Esta sesión» es lo que la persona tiene delante; la base de datos la recuerda también tras `/resume` o tras reiniciar el harness, que es justo cuando hace falta deshacer. La copia previa sola no basta: se escribe antes de publicar, así que existe también para una escritura que acabó `refused` o `uncertain`.
- **Alternativas rechazadas.**
  - Un puntero en memoria en el `Folder`: se pierde al reiniciar o al cambiar de sesión y volver.
  - La copia previa más reciente del directorio: mezcla sesiones y la CLI, y puede ser de una escritura nunca publicada.
  - La última escritura de la carpeta actual, de cualquier sesión: deshacería el trabajo de otra conversación.
- **Impacto.** Requisito «Deshacer la última escritura aplicada de la sesión»; `undo_flow.last_write`.

### D2. La caja: la misma de las escrituras, con su propio dominio de hash

- **Qué.**
  - El diff es `write.render_diff` de la vista LF del fichero actual a la vista LF de la copia previa, con las rutas `a/<ruta>` y `b/<ruta>`, tres líneas de contexto, `\ No newline at end of file` y cada línea hecha visible. Tope: `DIFF_MAX_BYTES` (`diff_too_large`).
  - La cabecera la escribe el harness: `Undo approval requested`, la ruta, qué escritura se deshace (los 8 primeros caracteres de su `call_id`), la carpeta (HMAC corto), bytes y líneas, formato (antes → después), el modo que se conserva, el aviso fijo de `write_flow`, el hash y la caducidad.
  - El hash es SHA-256 de `ai-harness/workspace-undo/v1\n` más el JSON canónico de: formato `ai-harness/workspace-undo/1`, sesión, `call_id` deshecho, HMAC de la carpeta, ruta, SHA-256 actual y nuevo, longitud nueva, modo, fin de línea, BOM, salto final y SHA-256 del diff mostrado. Otro dominio que `ai-harness/workspace-change/v1`: la aprobación de una escritura nunca vale para un deshacer, ni al revés.
  - La decisión es la de las escrituras: `write_flow.ask` (extraída de `_run_change` sin cambiar su conducta) llama a `approvals.decide` con los botones o el código, trata un Ctrl+C como `undecided` y una respuesta tras `approval_ttl_s` como `expired`. Sin terminal interactiva, `undecided`.
  - Las líneas que vuelven son los bytes que el fichero ya tenía: se escriben tal cual, también con un tabulador, otra forma Unicode (NFD) o un carácter bidireccional, y la caja los muestra como `<U+XXXX>` (la cabecera lo dice en `shown:`). El texto entero pasa `write.check_text` (ninguna credencial vuelve). *Revisado tras la revisión independiente de #56 (hallazgo 5):* antes pasaba `write.check_lines`, la regla de las cadenas que escribe el modelo, y rechazaba con `invisible_in_content` restaurar un fichero con tabuladores; esa regla protege de texto nuevo, no de bytes que la persona ya tenía.
- **Por qué.** El dueño pidió «la misma caja y la misma guarda» que `workspace.write`/`edit`. Un dominio propio impide reutilizar una aprobación entre las dos operaciones.
- **Alternativas rechazadas.**
  - Copiar la lógica de la caja en `undo_flow`: dos guardas que mantener y que probar; la mutación «sin aprobación» tendría que hacerse dos veces.
  - Mostrar solo «se restaura la copia de las 12:03» sin diff: la persona no ve qué pierde.
- **Impacto.** Requisitos «Una caja con el diff exacto de vuelta» y «Nada se escribe sin aprobar»; `write_flow.ask`, `undo_flow.undo_hash`.

### D3. Un fichero creado no se borra: se rechaza con `created_file` (decisión del dueño, 2026-11-29)

- **Qué.** Si la escritura que toca deshacer es un `write` (fichero creado), `/undo` se rechaza con `created_file`: «the last write created this file; /undo never deletes files: delete it yourself if you do not want it». No se abre caja ni se escribe nada. Ese fichero sigue siendo la última escritura de la sesión: otro `/undo` dice lo mismo.
- **Por qué.** `workspace-write` no tiene ningún camino de borrado (su alcance: «sin borrar ni mover») y el encargo pide la opción más segura. Un borrado necesitaría su propia caja, su propia comprobación (`os.unlink` no tiene `O_EXCL`: entre la comprobación y el borrado el nombre puede cambiar de fichero) y su propia fila de SEC.
- **Alternativas rechazadas.**
  - Borrar el fichero creado: lo que `workspace-tools` (D12 y decisión 3) dejó escrito. El dueño lo descartó el 2026-11-29: esta decisión **sustituye** la decisión 3 de `workspace-tools`; el mensaje dice a la persona que lo borre a mano.
  - Dejarlo vacío: deja un fichero que la persona no pidió y dice «deshecho» cuando no lo está. No aceptable.
  - Saltar a la escritura anterior: sería deshacer varios niveles a escondidas.
- **Impacto.** Requisito «Un fichero creado no se borra»; `tasks.md` 7.1.

### D4. Un nivel, sin rehacer

- **Qué.** Tras un `/undo` aplicado de la escritura W, otro `/undo` dice `nothing_to_undo` («the last write of this session was already undone»), mientras W siga siendo la última escritura aplicada de la sesión. En cuanto `/plan` aplica una escritura nueva, esa es la que se deshace. Un deshacer `applying` o `uncertain` de W también bloquea (`nothing_to_undo`, con su detalle: «its undo is uncertain; check the file»). Un deshacer rechazado o no aprobado no bloquea. Un deshacer **no guarda copia previa** (`apply_change(..., keep=None)`): no hay rehacer.
  - Lo garantiza además la base de datos: índice único parcial sobre `workspace_undos (target_call_id)` para los estados `applying`, `applied` y `uncertain`.
- **Por qué.** Es la decisión 5 de `workspace-tools` («un nivel»). Deshacer la escritura anterior en un segundo `/undo` sería deshacer varios niveles, con copias que se escribieron sobre ficheros que ya cambiaron.
- **Alternativas rechazadas.**
  - Que el segundo `/undo` deshaga la escritura anterior: varios niveles sin decidirlo.
  - Un `/redo`: el encargo dice sin rehacer.
- **Impacto.** Requisito «Un solo nivel y sin rehacer»; migración 015.

### D5. Rechazos y orden de las comprobaciones

- **Qué.** En este orden; el primero que falla da su código, se audita y no escribe nada:
  0. un `/plan` o un `/agent` en curso: `workspace_busy` (con su fila; revisión de #56, hallazgo 6);
  1. sin carpeta de trabajo: `no_workspace`;
  2. la escritura (D1): `nothing_to_undo`, `last_write_uncertain`; ya deshecha (D4): `nothing_to_undo`; creada (D3): `created_file`;
  3. la copia previa: falta (borrada por el tope de 20, o a mano): `pre_image_missing`; no se puede leer, no es JSON, otro formato, otro `call_id`, otro tipo, `before` nulo o que no decodifica, su SHA-256 no es `before_sha256`, o su ruta no da el `path_hmac` de la fila, o sus bytes viejos no miden el `old_bytes` de la fila (o el fichero actual, el `new_bytes`; hallazgo 7): `pre_image_invalid`. El tope de tamaño de la copia sale de la misma fórmula que la escribe: base64 de un fichero en el tope, más una ruta de `MAX_PATH_CHARS` caracteres a 12 bytes cada uno (`ensure_ascii`), más un margen (hallazgo 4);
  4. la carpeta: suspendida o cambiada desde que se eligió (`paths.check_root_unchanged`): `workspace_changed`; `check_root` otra vez sobre su ruta (por si sus reglas cambiaron, o la carpeta ya es una de las protegidas): su código, o `workspace_changed` si ahora resuelve a otra carpeta; el HMAC de la carpeta de la copia no es el de la carpeta actual: `other_folder`;
  5. la ruta, con las reglas de escribir (`write.writable_parts`): `hidden_target`, `denied_name`, `auto_run_target`, los de forma…; el camino real (`paths.locate`, `read_located`): `link`, `hard_link`, `outside_root`…; el fichero ya no existe: `changed_since_apply`;
  6. el contenido actual: su SHA-256 no es `after_sha256` de la copia: `changed_since_apply`; sin el bit de escritura: `read_only`; el fichero actual o la copia no cumplen las reglas de lectura (`binary`, `credential_in_file`, `mixed_newlines`…): su código;
  7. el diff (D2): `credential_in_content`, `diff_too_large`, `no_change`;
  8. la caja: no aprobada (`rejected`, `expired`, `undecided`: estado `not_approved`);
  9. al aplicar (D6): otro `/undo` de la misma escritura ganó mientras la caja estaba abierta (el índice único de 015 rechaza la fila): `already_undone`, con la aprobación `granted` y la escritura deshecha en la fila (hallazgo 3); `changed_since_prepare`, `target_busy`, `write_failed`; sin confirmar: `uncertain`. Una vez empezada la publicación, cualquier error (también si la base de datos no puede cerrar las filas) es `uncertain`, nunca «nothing was written»; las filas `applying` las pasa a `uncertain` el siguiente `/undo` o la siguiente escritura (hallazgo 1, igual en `write_flow`).
- **Por qué.** Lo barato y lo que no toca el disco primero; la carpeta antes que la ruta; el fichero antes de pedir nada. `changed_since_apply` es el nombre que ya usaba `workspace-tools` D12.
- **Alternativas rechazadas.**
  - Confiar en la copia previa sin atarla a su fila: quien pueda escribir el directorio de datos podría apuntar el deshacer a otra ruta. Con el `path_hmac` (clave local) la copia tiene que decir la misma ruta que la fila. **Límite:** quien pueda escribir el directorio de datos puede leer la clave también; esto protege de una copia dañada o mezclada, no de ese atacante (fuera del modelo, como en `workspace-write`).
  - Comparar solo la identidad del fichero en vez del SHA-256: `os.replace` cambia el inode en cada escritura; el SHA-256 es lo que el harness escribió.
- **Impacto.** Requisitos «Rechazos sin escribir nada» y «Mismo confinamiento que las escrituras»; `codes.UNDO_CODES`.

### D6. Escribir: el camino de `apply_change`, sin copia del deshacer

- **Qué.** El deshacer es un `Change` de tipo `edit` (bytes actuales → bytes de la copia, modo actual & 0o777, fin de línea, BOM y salto final de la copia) y lo aplica `write.apply_change(root, change, keep=None)`. Tras aplicarlo, el registro de lecturas de la carpeta guarda el fichero restaurado: se puede editar otra vez sin volver a leerlo, como tras una escritura.
- **Por qué.** El mismo confinamiento, la misma escritura atómica y la misma relectura que las escrituras, el mismo código: sin bifurcarlo.
- **Alternativas rechazadas.** Escribir la copia con `os.replace` directo: perdería la comprobación de identidad, del diff mostrado y la relectura.
- **Impacto.** Requisito «Escritura atómica que restaura los bytes exactos».

### D7. Solo la persona: un comando, nunca una herramienta

- **Qué.** `/undo` es una fila de `commands.TABLE` con `full_name_only` (sin forma corta: `/u` no lo ejecuta, como `/plan`), sin argumentos. `undo` **no** está en `server.TOOLS`: un plan que nombra `workspace.undo` se rechaza al leerlo con `tool_not_allowed`, en `/plan` y en `/agent`; el catálogo no lo ofrece. Mientras un `/plan` o un `/agent` están en curso, `/undo` se rechaza (`workspace_busy`), como `/workspace`.
- **Por qué.** El texto del modelo nunca equivale a una aprobación (SEC-03); un deshacer pedido por el modelo sería una escritura más que propone el modelo.
- **Alternativas rechazadas.** Una herramienta `workspace.undo` para `/plan`: el modelo propondría deshacer, y la persona aprobaría algo que no pidió.
- **Impacto.** Requisito «Solo la persona lo pide».

### D8. Auditoría: `tool_calls` y una tabla nueva `workspace_undos` (migración 015)

- **Qué.**
  - **`tool_calls`:** `server = 'workspace'`, `tool = 'undo'`, `operation = 'write'`, HMAC de `{"undoes": <call_id>}` (o `{}` sin objetivo), sin plan. Las mismas reglas que una escritura (`audit._tool_row`): aplicado `allowed`/`completed`; no aprobado `denied`/`write_requires_approval`; un rechazo de forma de la ruta `denied`/`argument_invalid`; los demás `allowed`/`failed`/`tool_error`.
  - **`workspace_undos`:** `call_id`, `session_id`, `target_call_id` (la escritura deshecha, nulo si no la hay), `code` (lista cerrada: la de las escrituras más la de deshacer, `codes.UNDO_RESULT_CODES`), `approval`, `means`, `approval_hash`, `state` (los de las escrituras), `path_hmac`, bytes antes, después y del diff, fechas. Los mismos `CHECK` que 012 y el índice único parcial de D4.
  - **Mientras se aplica**, las dos filas están en `running`/`applying` y el proceso tiene el `call_lock` del deshacer; el siguiente `/undo` marca `uncertain` una fila `applying` sin dueño (`recover_undos`). Nunca se reaplica.
- **Por qué.** El `CHECK` de `kind` y de `code` de `workspace_writes` no admite un deshacer: cambiarlo exigiría reconstruir una tabla con datos (como la 014). Una tabla al lado solo añade, y su índice único hace la regla de un nivel comprobable en la base de datos.
- **Alternativas rechazadas.** Reconstruir `workspace_writes` con `kind = 'undo'`: migración con riesgo sobre filas existentes y una tabla con dos significados.
- **Impacto.** Requisito «Auditoría de un deshacer sin contenido»; `undo_flow`; los tests de migraciones solo añaden el 15.

### D9. La conversación: modo plano y pantalla completa, ayuda, autocompletado, líneas cortas

- **Qué.** `/undo` funciona igual en el modo plano (código tecleado) y en la pantalla completa (botones), porque la caja es la de `/plan` (`_plan_approval`). Antes de la caja dice una línea: `undo: the last write of this session: <ruta> (edit, call <8>)`. Después, una línea corta: `undone: <ruta>, back to sha256 <12>`; `not undone: <ruta>: <decisión>; nothing was written`; `refused: undo: <código>: <detalle>; nothing was written`; o `uncertain: …; check the file`. La ayuda y el autocompletado salen de la fila de la tabla. El aviso de la línea que pone una carpeta (`WRITES_SAID`) no cambia.
- **Por qué.** Lo pidió el encargo y es lo que ya hacen `/plan` y `/workspace`.
- **Impacto.** `commands.py`, `conversation.py`; tests de la conversación y de la pantalla completa.

## Risks / Trade-offs

- [La persona aprueba un deshacer sin leerlo] → La caja es la de las escrituras, con el diff exacto. **Límite que no se arregla:** la persona es la puerta.
- [Otro programa cambia el fichero entre la última comprobación y la publicación] → La ventana de milisegundos de `workspace-write` D7 (deuda conocida 18). **No se arregla aquí.**
- [La copia previa ya se borró por el tope de 20] → `pre_image_missing`, sin escribir. Con más de 20 escrituras en otras sesiones o en la CLI entre la escritura y el `/undo`, la copia ya no está. **Límite aceptado** (D9 de `workspace-write`).
- [Un plan de tres ficheros se aprobó por error] → `/undo` deshace solo el último escrito; los otros dos se deshacen a mano. **Límite aceptado** (un nivel).
- [Un fichero creado por error] → `created_file`: se borra a mano. **Decisión del dueño, 2026-11-29** (D3).
- [Las reglas de `check_root` cambian entre versiones y la carpeta ya no se acepta] → Se rechaza con su código: lo seguro es no escribir.

## Migration Plan

- **015_workspace_undos.sql** (#56 se fusiona primero y conserva el 015; `workspace-search`, #55, pasa al 016): solo crea la tabla `workspace_undos`, su índice único parcial y un índice por sesión. Nada existente cambia.
- **Dos migraciones con un número:** `migrate` ahora las rechaza sin aplicar nada (antes saltaba la segunda sin decirlo; revisión de #56, hallazgo 2).
- **Revertir:** quitar la fila `undo` de `commands.TABLE` y `_cmd_undo`; la tabla queda vacía.

## Decisiones del dueño

Las que ya estaban tomadas: un nivel (`workspace-tools`, decisión 5), aprobado como cualquier escritura, sin rehacer, el modelo nunca lo pide.

Las que no eran derivables y se tomaron aquí con la opción más segura y fina (el dueño puede revisarlas; están también en `tasks.md` 7.1):

1. **Un fichero creado no se borra:** `created_file` (D3), y el mensaje dice que se borre a mano. **Tomada por el dueño el 2026-11-29**; sustituye la decisión 3 de `workspace-tools`, que permitía borrar ese fichero.
2. **Segundo `/undo`:** `nothing_to_undo`; nunca deshace la escritura anterior (D4).
3. **Ámbito:** la sesión de la conversación (por la base de datos, también tras `/resume`); solo escrituras de `/plan`, nunca de la CLI (D1).
4. **Una escritura `uncertain` como última:** `last_write_uncertain`, sin saltar a una anterior (D1).
5. **Otra carpeta:** si la escritura fue en otra carpeta que la de trabajo actual, `other_folder`; no se cambia de carpeta para deshacer (D5).
6. **Sin forma corta:** `/undo` se teclea entero (D7).
7. **El modo:** se conservan los bits de permiso actuales del fichero, no los de la copia (D6).
8. **Auditoría:** tabla nueva `workspace_undos` (migración 015), sin abrir una fila SEC nueva: se amplía SEC-16 (D8).
9. **Sin `main.py workspace undo`:** solo la conversación.

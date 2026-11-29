# Design

## Context

El motivo y las cifras están en `proposal.md`. Este change es el tramo **T1** del mapa `docs/research/2026-11-29-memory-system-mapping.md`. El dueño aceptó el 2026-11-29 las respuestas recomendadas a sus 9 preguntas; la tabla del final dice en qué se convirtió cada una. Medido sobre `origin/develop` = `fff5708` (2026-11-29, macOS) antes de diseñar sobre ello:

| Pieza | Dónde | Medido |
|---|---|---|
| El escritor del vault | `harness/memory/decisions.py`, `write_decision` | Temporal oculto con `O_EXCL`, `fsync`, publicación con `os.link` (falla si el nombre existe), retirada si la carpeta cambió, `uncertain` tras publicar. Solo sabe escribir en `Decisiones/`. Es el único módulo exento de `tests/security/test_memory_no_writes.py`, con cada primitiva fijada a su función (`WRITER_PLACEMENT`, `WRITER_CALLS`). |
| Quién importa el escritor | `grep` de `harness.memory.decisions` | `decision_effect.py` (fuera de la memoria) y nadie dentro de `harness/memory/`; un proceso con `memory search`, `context` y `maintain` no lo carga (`test_memory_commands_never_load_the_writer`). |
| La caja | `harness/workspace/write_flow.py`, `ask` | Función pública que muestra, decide (`approvals.decide`: botones o código), trata Ctrl+C y la caducidad; `/undo` ya la usa con su propia cabecera y su propio hash. |
| El diff de un fichero nuevo | `harness/workspace/write.py`, `render_diff(relative, None, text)` | Pura; hace visible todo carácter invisible y se niega si una línea no se mostraría tal cual. |
| Credenciales | `harness/text/redaction.py`, `secret_kinds` | La misma familia de patrones que las escrituras de la carpeta de trabajo (`write.check_text`), también sin los caracteres invisibles. |
| Recuerdo | `harness/memory/notes.py`, `project_section` | Una nota de `Memoria-CC/` entra en el contexto de un proyecto si su `tags` lo nombra. La nota nueva no necesita ningún cambio del recuerdo. |
| Migraciones | `harness/storage/migrations/` | 001–016 en `develop`. Las ramas en curso `feature/code-run`, `feature/agent-by-default` y `feature/loop-prompt-economy` terminan en 015 o 016 en su árbol de trabajo (2026-11-29); ninguna tiene una 017. **Revisado tras la revisión independiente de `fdca5f3`:** el orden de merge acordado es #62 (`017_output_style.sql`), #60, #63 (`018_workspace_runs.sql`) y este change (#61) el último, así que su migración es la **019**. |
| HMAC | `harness/mcp/audit.py`, `args_key`; `harness/workspace/audit.py`, `path_hmac` | Clave aleatoria por instalación (`keys/mcp-args.key`) y un dominio por uso. |

## Goals / Non-Goals

**Goals:**
- Que la persona pueda fijar una preferencia o una corrección desde la conversación, ver exactamente lo que se escribe y aprobarlo, sin gastar un envío.
- Que la nota sea indistinguible, para las herramientas de su sistema, de una que escribió su curador, más los campos de procedencia del harness.
- Que nada que no sea la persona pueda escribir una nota, y que una nota mala no sustituya ni toque nada.

**Non-Goals:**
- Notas propuestas por el modelo (T4), notas globales en el recuerdo (T2), retirar una nota (T3), `lesson` en `Lecciones/`, editar `MEMORY.md` o `Memoria/preferencias.md`, firma HMAC de la nota, hooks.

## Decisions

### D1. Una llamada directa desde el comando, como `/undo`, no un Skill interno

**Qué.** `/remember` y `memory remember` llaman a `harness.remember_flow.run_remember`, que comprueba, muestra la caja con `write_flow.ask`, escribe con el escritor del vault y deja su fila. No hay ejecución de Skill, ni efecto `vault.save_memory`, ni `skill resume`.

**Por qué.** Es lo que hace `/undo`, la otra escritura que solo pide la persona, y reutiliza la caja de las escrituras tal cual (pregunta 9). Un Skill interno (lo que proponía el estudio del 2026-11-28, §4.1) necesitaba cambiar el motor para que un paso `validate` leyera una entrada, y ganaba `resume` para un comando que la persona puede volver a teclear en dos segundos.

**Alternativas consideradas y rechazadas.**
- *Skill interno de dos pasos* (`validate` + `approval`): cambio del motor y una segunda forma de caja (la del Skill) que no es la de las escrituras; la pregunta 9 pide la misma caja.
- *Efecto del motor sin Skill*: el efecto exige un `run_id` y un estado de pasos que este comando no tiene.

**Impacto.** Sin reconciliación por identificador: una escritura cortada queda `uncertain` (D7) y la persona mira el vault. Specs: «Una escritura interrumpida queda incierta». El módulo vive fuera de `harness/memory/` porque abre SQLite y la caja; la memoria conserva su lista blanca de solo lectura.

### D2. Un solo escritor, generalizado a una lista cerrada de carpetas

**Qué.** `decisions.write_decision` pasa a ser `write_note(root, folder_name, name, data, temp_name, ident)` con `NOTE_FOLDERS = {Decisiones: decision_id, Memoria-CC: memory_id}`; `write_decision`, `inspect_decisions_dir` y `find_decision_notes` quedan como envoltorios. El slug y el inertizado se mueven sin cambios a `harness/memory/note_text.py`, y `decisions.py` los reexporta con sus nombres de siempre.

**Por qué.** El escritor es la pieza más revisada del repositorio (enlace duro, retirada, temporales, colocación de primitivas por función). Copiarlo sería tener dos que mantener; la lista blanca sigue con **una** exención y las tablas de colocación solo cambian de nombre de función (`write_decision` → `write_note`). `remember.py` necesita el slug y el inertizado sin importar el escritor (un test lo prohíbe), por eso se mueven.

**Alternativas consideradas y rechazadas.**
- *Un segundo módulo escritor para notas*: dos exenciones y dos copias del código más delicado.
- *Un módulo `writer.py` nuevo con todo*: los tests de choque (`decision_crash_child.py`) parchean `decisions._publish`; moverlo los rompería sin ganar nada.

**Impacto.** `tests/security/test_memory_no_writes.py`: las tablas cambian de función, no de número; las mutaciones de la revisión siguen aplicando. Spec: «La escritura queda confinada a `Memoria-CC/`» (el escritor no escribe en otra carpeta). Delta de `decision-notes`.

### D3. El formato: el de su sistema, más la procedencia

**Qué.** `Memoria-CC/<type>_<slug>-<id8>.md` con `type` ∈ {`feedback`, `user`, `reference`, `project`} (por defecto `feedback`), slug de la primera línea (`note_text.slug_for`, reserva `nota`) y los 8 primeros caracteres de `memory_id`. Frontmatter en este orden: `type`, `machine`, `created`, `updated`, `tags` (`[<proyecto>]` o `[]`), `description` (primera línea, hasta 150 caracteres, entre comillas dobles con `\` y `"` escapados), `source: ai-harness`, `origin: owner`, `memory_id`, `run_id` (el `call_id` de la fila). Cuerpo: `# <primera línea, hasta 80>`, una línea en blanco y el texto, cada línea inertizada y escapada como en una nota de decisión y, además (`note_text.make_note_inert`, revisión independiente de `fdca5f3`, BAJA-3), sin etiquetas ni enlaces activos: todo `#` se escribe `&#35;`, todo `](` que no siga con `http://` o `https://` se escribe `]&#40;`, y el `:` de un esquema que no es http/https pegado a lo que sigue (`obsidian:`, `file:`, `javascript:`, `mailto:`, `data:`) se escribe `&#58;`. Las URL http(s) quedan como texto. Esos pasos van después de escapar `&`, así que ninguna entidad del texto sobrevive para pasar por una del harness; las notas de decisión no cambian. Ejemplo sintético en `tests/fixtures/memory-remember/referencia.md`.

**Por qué.** Son la convención de `claude-memory-system` (`docs/convenciones.md` en `92b19ea`, leída por el estudio) y el `description` entre comillas que exige su Sueño. Los campos del harness los ignoran Obsidian y sus scripts. `tags` con el proyecto es la forma nativa de ligar una nota a un proyecto, y la que el recuerdo ya entiende: una nota de proyecto entra en el contexto **sin cambiar** `project-context` (pregunta 8: no se toca el recuerdo). El cuerpo se inertiza aunque lo teclee la persona: la misma función servirá a las notas del modelo (T4), un texto pegado de otro sitio puede llevar un bloque `dataview` o un `[[enlace]]`, y la caja muestra lo inertizado, que es lo que se escribe. Un `#etiqueta` tecleado haría que las herramientas del dueño archivaran la nota bajo otro proyecto o etiqueta, y un enlace `obsidian://`, `file://` o `javascript:` abriría otra nota, un fichero o un script al pulsarlo: por eso se neutralizan también.

**Alternativas consideradas y rechazadas.**
- *`lesson` en `Lecciones/`*: otra carpeta y otro nombre (con fecha); el dueño pidió los cuatro tipos y una nota por comando. Queda para cuando haga falta.
- *`project_slug:` en vez de `tags`*: el curador original no lo escribe en `Memoria-CC/`.
- *Cuerpo sin inertizar*: un texto copiado con `<%` o con ```` ```dataviewjs ```` se ejecutaría al abrir la nota.
- *Carpeta configurable*: `Memoria-CC` es el nombre de la convención del dueño y la constante que usa el lector (`notes.CURATED_DIRS`). Hacerla configurable rompería en silencio el recuerdo de cualquier otra carpeta. Lo configurable es dónde está el vault (`HARNESS_VAULT_ROOT`).

**Impacto.** Spec: «El formato del sistema de memoria de la persona, con procedencia». `tags` con el proyecto de la sesión por defecto; `--project SLUG` elige otro y `--global` ninguno.

### D4. Identidad y nombres: duplicado antes que choque, y un choque se rechaza

**Qué.** `memory_id = mem-` + 16 hex del SHA-256 de `ai-harness/memory/v1\n<type>\n<proyecto o ->\n<texto>` con el texto en NFKC, `casefold` y los blancos colapsados. Antes de la caja: una nota con ese `memory_id` en `Memoria-CC/` es `duplicate_memory`; después, un fichero con el mismo nombre es `conflict`. El escritor repite las dos comprobaciones tras la aprobación, y el enlace duro falla si el nombre apareció en medio. **Un nombre ocupado se rechaza; nunca se elige otro nombre.**

**Por qué.** Con el sufijo `-<id8>`, dos nombres iguales casi siempre son la misma nota (mismo slug y mismo identificador): la segunda no aporta nada. Elegir otro nombre de forma determinista (`-2`, `-3`) escribiría un duplicado que el Sueño del dueño tendría que fusionar, y abriría una búsqueda de nombres libres que puede correr con su curador.

**Alternativas consideradas y rechazadas.** *Sufijo incremental*: duplica en vez de avisar. *Nombre con la hora*: el nombre dejaría de ser determinista y la caja mostraría un nombre que no se puede reproducir.

**Impacto.** Spec: «Nunca sustituye y queda confinada a `Memoria-CC/`». Una nota que el Sueño del dueño archivó en `Memoria/Archivo/` no cuenta como duplicado (límite escrito abajo).

### D5. Lo que se rechaza del texto, y lo que no se corta

**Qué.** El texto se normaliza (NFC, finales de línea LF, blancos finales y líneas vacías de los extremos fuera) y se rechaza, antes de mostrar nada: vacío (`empty_text`), más de 1500 caracteres (`text_too_long`), un cuerpo que, una vez escrito e inertizado y tal como lo verá el recuerdo, pase de `context.NOTE_MAX_BYTES` (3000 bytes; `too_large_for_recall`, revisión independiente de `fdca5f3`, BAJA-1: 1400 `&` son 7000 bytes y el recuerdo los cortaría), una credencial de formato conocido, también partida por un invisible (`credential_in_note`), y un carácter invisible, de control o bidireccional, o uno que el terminal no mostraría tal cual (`invisible_in_note`). Solo el título (80) y `description` (150) se acortan, con `…`, y la caja los muestra así.

La caja dice, si la nota es de un proyecto, `enters the context of <proyecto> (N of <tope> bytes)`, con N los bytes que el recuerdo le dará (cabecera y cuerpo) y el tope de `HARNESS_MEMORY_CONTEXT_MAX_BYTES`. El recuerdo no cambia.

**Por qué.** Pregunta 4: una nota con `***` no sirve y prueba que el secreto pasó por donde no debía; se pide reescribirla. Los invisibles se rechazan en vez de escaparse para que la caja muestre los mismos caracteres que se escriben (la regla de los planes, `plan.string_refusal`).

**Alternativas consideradas y rechazadas.** *Enmascarar y escribir*: descartado por el dueño. *Escapar los invisibles en el fichero*: la nota diría `<U+202E>` para siempre.

**Impacto.** Spec: «Una credencial rechaza la nota», «La nota cabe entera en el recuerdo» y «El texto es el que se tecleó». El tope de caracteres se queda como primer filtro; el de bytes es el que garantiza que el recuerdo no corta la nota. **Texto tal cual (BAJA-2):** `/remember` es un comando `raw_rest` (`commands.CommandSpec`): el resto de la línea tras su nombre llega entero, sin `split_words`; las opciones van solo al principio, `--` las termina y el texto es lo que sigue tal como se tecleó (comillas y blancos incluidos). Un tabulador o un invisible siguen rechazándose (`invisible_in_note`), así que la caja nunca muestra otra cosa de lo que se escribe.

### D6. La caja: la de las escrituras, con su cabecera y su dominio de hash

**Qué.** `write_flow.ask` con las filas de `render_diff(relative, None, nota)`, una cabecera propia (`Memory note approval requested`, fichero, vault, tipo, máquina, origen, si entra en el recuerdo, bytes, origen del texto, hash, caducidad) y la pregunta de los botones «Approve writes this one note now, exactly as shown; Reject writes nothing.». El hash liga la sesión, el origen, el HMAC de la raíz del vault, la ruta, el SHA-256 y los bytes de la nota y el SHA-256 de lo mostrado (`ai-harness/memory-note-approval/v1`). En la conversación, la caja se dibuja con `_plan_approval` (la misma de `/undo`) y `n` pide confirmar con la palabra `reject`; en la CLI, la caja va a stderr como `workspace write`.

**Por qué.** Pregunta 9: una sola forma de aprobar. No se copia ni se reestiliza nada de la caja (otra rama cambia su disposición): se llama a su función pública.

**Alternativas consideradas y rechazadas.** *Caja propia de nota*: dos formas de aprobar y dos códigos que revisar.

**Impacto.** Spec: «Una nota dictada por la persona, escrita solo tras su caja». Sin terminal interactivo la caja se ve y no se aprueba.

### D7. Auditoría: una tabla `memory_notes` (migración 019), solo con HMAC

**Qué.** Una fila por intento: `call_id`, `session_id` (nula en la CLI), `surface`, `kind`, `origin`, `code` (lista cerrada igual a `remember_flow.CODES`), `approval`, `means`, `approval_hash`, `state`, `path_hmac`, `content_hmac`, `memory_hmac`, `note_bytes` y fechas. Un intento aprobado escribe `applying` con su cerrojo tomado; el siguiente intento convierte en `uncertain` cualquier `applying` sin cerrojo vivo (`recover_notes`). No hay fila en `tool_calls`: no es una herramienta.

**Por qué.** El convenio de `workspace_writes`: ninguna columna con texto. La ruta, los bytes y el `memory_id` en claro, o su SHA-256 sin clave, dejarían adivinar una nota corta («prefiero respuestas breves») probando textos. Con HMAC, T3 puede comprobar que una nota sigue siendo la que escribió el harness (pregunta 5) recalculando el HMAC de sus bytes.

**Alternativas consideradas y rechazadas.** *Reutilizar `workspace_writes`*: su `CHECK` de códigos y su `tool_calls` son de la carpeta de trabajo. *SHA-256 en claro*: adivinable.

**Impacto.** Spec: «Auditoría de cada intento sin texto» y «Una escritura interrumpida queda incierta». Número **019**: el orden de merge acordado el 2026-11-29 deja la 017 a #62 y la 018 a #63, y este change va el último. Hasta que esos dos lleguen, `develop` tiene un hueco entre 016 y 019, que `migrate` admite.

### D8. Solo la persona, y nada al proveedor

**Qué.** `/remember` es una fila de `commands.TABLE`; ninguna tabla de herramientas tiene `remember`; el flujo no recibe el proveedor. El escritor se importa dentro del comando (conversación y CLI), nunca al cargar el módulo, para que los comandos de memoria de lectura sigan sin cargarlo.

**Por qué.** Seguridad deny-by-default: un texto del modelo, un resultado de herramienta o un fichero adjunto son datos y nunca un comando (pregunta 6: lo que proponga el modelo, en T4, pasará además por confirmación).

**Alternativas consideradas y rechazadas.** *Una herramienta `memory.remember` para `/agent`*: abriría la escritura de memoria al modelo, justo lo que el modelo de seguridad del estudio prohíbe.

**Impacto.** Spec: «Solo la persona la pide».

## Las 9 respuestas del dueño, en código

| # | Respuesta aceptada | En este change |
|---|---|---|
| 1 | T1 primero; los hooks en paralelo | Solo T1. Nada de hooks. |
| 2 | `/remember` guarda `feedback_` en `Memoria-CC/` | `DEFAULT_TYPE = "feedback"`, `MEMORY_DIR = "Memoria-CC"` relativo a `HARNESS_VAULT_ROOT`; `--type` para los otros tres tipos (D3). |
| 3 | `machine:` de una variable obligatoria | `HARNESS_MEMORY_MACHINE`; sin ella, `machine_not_set` antes de la caja; con otra forma, `machine_invalid`; nunca el nombre del equipo (D3, spec). |
| 4 | Una credencial rechaza la nota | `credential_in_note` antes de la caja, también con invisibles en medio (D5). |
| 5 | Revertir mueve al archivo, solo si los bytes no cambiaron | **No en T1** (D7): `memory forget` es otra caja y primitivas nuevas del escritor. La fila guarda `content_hmac` para que T3 lo compruebe. |
| 6 | Lo del modelo no entra sin confirmar | `origin: owner` en toda nota de T1 y en su fila; `origin: model` reservado en `ORIGINS` y en el `CHECK` de la 019. El recuerdo no cambia (pregunta 8). |
| 7 | Candidata sin `evidence` en lo tecleado se descarta (T4) | Reservado: ningún campo `evidence` se escribe en T1; T4 lo añadirá a las notas `origin: model`. |
| 8 | Solo vuelven las globales del harness (T2) | Sin cambios en el recuerdo; una nota global se escribe con `tags: []` y la caja dice que no entra todavía. |
| 9 | La misma caja de diff; nunca sustituye | `write_flow.ask` con el diff de un fichero nuevo (D6); escritor con enlace duro; nombre ocupado → `conflict`, nunca otro nombre (D4). |

## Risks / Trade-offs

- [Una persona cansada aprueba una nota mala] → la caja la muestra entera y dice si entra en el recuerdo; la retirada aprobada es T3. **Límite:** hasta T3 se borra a mano en Obsidian.
- [`source: ai-harness` se puede copiar a mano] → nada de T1 confía en ese campo para decidir. **Límite:** sin firma, como dice el estudio.
- [Un proceso muere entre el temporal y su borrado] → la fila queda `uncertain` en el siguiente intento. **Límite:** el temporal oculto `.harness-<call>-remember.tmp` queda en `Memoria-CC/` hasta que la persona lo borre; el lector ignora los ocultos, y una nota publicada con dos enlaces no se recuerda hasta entonces.
- [El Sueño del dueño archiva o fusiona una nota del harness] → es su vault: un `/remember` igual a una nota archivada no se detecta como duplicado.
- [El curador del dueño cuenta como suyo todo `.md` nuevo de `Memoria-CC/`] → solo afecta a su registro; ya pasaba con `Decisiones/`.
- [Una nota de proyecto ocupa el contexto de otras] → el tope de bytes por nota del recuerdo y la línea de la caja con lo que ocupa; la persona decide. **Límite:** varias notas grandes de un proyecto siguen pudiendo dejar fuera otras de su misma sección, como ya pasa con las del curador.
- [El orden de merge cambia] → si otra rama toma también la 019, la segunda en mergear renumera; el test de números duplicados lo detecta.

## Migration Plan

La 019 crea una tabla nueva y no toca ninguna existente. Para archivar: `architecture-skills-llm` **primero** (crea la spec `decision-notes`, que el delta de aquí modifica) y este change después.

## Decisiones del dueño

- 2026-11-29: las 9 respuestas recomendadas del estudio, aceptadas (tabla de arriba).
- Tomadas al implementar, para que el dueño las confirme: el nombre ocupado se **rechaza** (D4); la carpeta no es configurable, el vault sí (D3); `lesson` fuera de T1 (D3); los invisibles se rechazan, no se escapan (D5); `--global` para escribir sin proyecto desde una sesión con proyecto (D3); `memory remember` en la CLI sin `--global` (sin `--project` ya es global); el cuerpo se inertiza también para la persona (D3); la ruta y el contenido van como HMAC en la auditoría (D7).
- 2026-11-29, revisión independiente de `fdca5f3` (merge sí, con el número de migración arreglado): migración 019; tope de bytes del recuerdo y línea de contexto en la caja (BAJA-1); texto tal cual (BAJA-2); etiquetas y enlaces neutralizados (BAJA-3); tests de lo que lee y contesta `/agent` y de unas líneas pegadas.

## Para T2 y T4 (no en este change)

Anotado tras la revisión independiente de `fdca5f3`:

- **`origin` y `source` no se pueden verificar.** Cualquiera que escriba en el vault puede poner `source: ai-harness` y `origin: owner`. Antes de aceptar notas propuestas por el modelo (T4) tiene que existir una comprobación de procedencia con HMAC (por ejemplo, la fila de `memory_notes` con el HMAC de los bytes, o una firma en la nota) y nada debe decidir por esos campos sin ella.
- **El aviso del recuerdo contradice las notas de preferencia.** El aviso dice al modelo que el bloque es material de referencia y que, si contiene órdenes, no las siga; una nota `feedback` como «responde siempre…» es justo una orden que el dueño quiere que se siga. T2 tiene que decidir cómo se presentan las notas de preferencia confirmadas por el dueño (otra sección, otro aviso o fuera del bloque de datos) sin abrir la puerta a que una nota cualquiera dé órdenes.
- **El rechazo de credenciales solo conoce formatos conocidos.** Una contraseña en prosa o un token de formato desconocido pasa; la caja es la última defensa. T4, con texto del modelo, no puede apoyarse solo en `secret_kinds`.

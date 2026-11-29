# Design

## Context

El motivo y las cifras están en `proposal.md`. Medido sobre `origin/develop` = `82f23e8` (2026-11-29, macOS) antes de diseñar sobre ello:

| Pieza | Dónde | Medido |
|---|---|---|
| Turno de resultados | `harness/mcp/loop.py`, `results_turn` | Pone el aviso de datos, los resultados entre marcas con el nonce de la vuelta y, al final, `loop_rules` (las 9 reglas, el ejemplo) y el catálogo entero. 1 215 de los 2 341 caracteres del envío 2 de la demo son esa cola. |
| Identidad de la conversación remota | `sessions.remote_ref`, `bind_remote_ref` | Se liga una vez y no cambia; el proveedor de Copilot se niega a escribir en otra conversación (`guard`, `_lost`). `accepts_events(provider)` dice si el proveedor informa de su referencia. El Mock no la informa. |
| Turno de corrección | `loop_flow._compose`, `CORRECTIONS = 1` | Lleva el motivo del rechazo, las reglas y el catálogo. |
| Lo registrado por turno | `loop_turns` | Tamaño y HMAC del texto enviado, nunca el texto (SEC-06). |
| Lo mostrado | `loop_flow.run` | Cada envío se muestra entero en un bloque `foreign` antes de salir; el plan crudo, en otro bloque; la cabecera de la caja de escritura, 10 líneas técnicas antes del diff (`write_flow.header_lines`). |
| Hash de una escritura | `write.change_hash` | SHA-256 de `ai-harness/workspace-change/v1\n` + JSON canónico de los campos del cambio y `shown_sha256` (SHA-256 del diff mostrado). La cabecera de la caja no entra. |
| Ajustes | `harness/storage`, `sessions` | No hay almacén de ajustes global; el modo de respuesta (`/mode`) se guarda por sesión (`sessions.response_mode`, migración 008). |
| Migraciones | `harness/storage/migrations/` | 001–015 en `develop`; `feature/workspace-search` (PR #55) trae la 016. |

## Goals / Non-Goals

**Goals:**
- Menos caracteres por envío en las vueltas 2 y siguientes de un bucle, sin cambiar el contrato de la respuesta.
- Que la pantalla muestre la respuesta y una línea por acción, con todo lo demás a un comando o una tecla.
- Que la caja de una escritura muestre primero el cambio, sin aflojar ninguna de sus garantías.

**Non-Goals:**
- Deltas entre bucles o en `/plan`; acortar el aviso de datos; medir Copilot real; un almacén global de ajustes.

## Decisions

### D1. Cuándo un turno de resultados lleva solo lo nuevo

- **Qué.** Un turno de resultados de un bucle lleva el recordatorio corto (`plan_prompt.loop_reminder`: «las mismas reglas y el mismo catálogo de la vuelta N», el formato, el **nonce nuevo** y la regla de escribirlo solo en su campo) en vez de las reglas y el catálogo enteros **solo si todo esto se cumple**. La función pura `loop_flow.rules_needed` lo decide y devuelve el primer motivo que falla, en este orden:
  1. `correction`: el turno es una corrección. Lleva siempre las reglas enteras: el modelo acaba de fallarlas.
  2. `no_anchor`: en este bucle no hay aún una vuelta con las reglas enteras cuya respuesta haya llegado. El ancla es la última vuelta enviada entera y respondida.
  3. `provider_forgets`: el proveedor no declara `keeps_conversation = True`. Lo declaran el de Copilot Web (cada envío va a la misma conversación de la página, y el `guard` se niega a escribir en otra) y el Mock. Un proveedor sin el atributo, o con otro valor que `True`, recibe siempre todo.
  4. `no_conversation`: el proveedor informa de su conversación remota (`accepts_events`) y la sesión no tiene ninguna ligada.
  5. `conversation_changed`: la conversación remota de la sesión no es la del ancla (un `/new`, un reinicio del proveedor que la perdió, otra sesión).
  6. `session_not_active`: la sesión ya no está activa.
  7. `catalogue_changed`: el texto del catálogo de esta vuelta no es el del ancla (`/workspace off`, una lista local editada, una descripción nueva).
  8. `mode_changed`: el modo de respuesta (`/mode`) no es el del ancla.
  - Si alguno falla, la vuelta lleva las reglas y el catálogo enteros y pasa a ser el ancla nueva en cuanto llega su respuesta. Nada más cambia: el nonce es nuevo en cada vuelta, la lectura (`plan.read_plan`) y la validación son las mismas, y un plan con el nonce de otra vuelta se rechaza igual.
- **Por qué.** Solo se ahorra lo que la conversación tiene con certeza. Las 8 condiciones son lo que el harness puede comprobar por sí mismo: no puede saber qué recuerda el modelo, pero sí si escribe en la misma conversación y si lo que mandó entonces sigue valiendo.
- **Alternativas rechazadas.**
  - Deltas siempre desde la vuelta 2: un `/new` o un reinicio del proveedor dejarían al modelo sin reglas y su plan saldría mal sin que nadie lo viera venir.
  - Un recordatorio aún más corto, sin el formato del bloque: el nonce ya no tendría dónde ir con certeza; el recordatorio cuesta unos 330 caracteres y conserva el contrato.
  - Comparar un hash del prompt entero: cambiaría en cada vuelta (el nonce y los resultados), no diría nada.
- **Impacto.** Requisitos «Un turno de resultados lleva solo lo nuevo» y «Las reglas vuelven enteras cuando la conversación no está garantizada»; `loop_flow.Anchor`, `rules_needed`, `_compose`; `loop.results_turn(anchor=)`.

### D2. El ancla es del bucle, no de la sesión

- **Qué.** La vuelta 1 de cada `/agent` lleva siempre las reglas y el catálogo enteros; el ancla vive en el `_Loop` y muere con él.
- **Por qué.** Entre dos bucles pueden pasar preguntas normales, `/plan`, un `/compact` del proveedor o horas; y la vuelta 1 es la que más importa que salga bien.
- **Alternativas rechazadas.** Guardar el ancla en la sesión: ahorraría unos 1 200 caracteres por bucle a cambio de una regla de invalidación más que nadie comprueba (cuánto contexto conserva la página real tras horas).
- **Impacto.** Escenario «La vuelta 1 de otro bucle lleva todo».

### D3. Lo enviado y el plan crudo, a una línea, plegados o enteros; nada se pierde

- **Qué.** Cada texto del bucle y de `/plan` tiene una clase (`plan_flow`): `sent` (un envío), `plan` (la respuesta que es un plan válido), `result` (el resultado de un paso), `instructions` (las reglas y el catálogo de la vuelta 1). `PlanView.detail(header, summary, text, kind=…)` lo muestra según el estilo de salida (D6):
  - una **línea**: `sending to mock: turn 2 of 5, 1141 characters, 1 result(s); the rules and the catalogue are those of turn 1, not sent again; folded: /detail 3 shows it whole once this command ends`, o `plan: 1 step: workspace.edit src/app.py; folded: /detail 4 shows it whole once this command ends`. *Revisado tras la revisión independiente de #62 (hallazgo 3):* antes decía `sent: …` y sobre ella la cabecera «exactly this text, nothing else», aunque el texto no se mostraba; la cabecera sale ahora solo encima del texto entero, y la línea dice cuándo se puede pedir `/detail` (en modo plano, la entrada no se lee mientras corre el comando);
  - **plegado**: en la pantalla completa, un bloque `detail` cerrado con esa misma línea como título, que se abre con la tecla de siempre; en modo plano no hay pliegue y sale la línea;
  - **entero**: como antes.
  - `/detail N` muestra entero el texto N (los 32 últimos de la sesión) en los dos modos, igual en cada estilo. *Revisado (hallazgo 5):* al pasar a otra sesión (`/new`, `/resume`) se vacía; los números siguen, así que uno viejo dice que no se guarda.
  - Un plan **rechazado**, un error, un paso que falló y la respuesta final se muestran **enteros siempre**: lo que dice por qué algo no se hizo nunca va a una línea.
  - La caja de envío del bucle (A3-14) y la caja del plan muestran su contenido entero, como antes.
  - **Lo aprobado, entero; cada aviso, verdadero** (*añadido tras la revisión independiente de #62, hallazgo 3*). Regla: (a) lo que una caja pide aprobar se muestra entero antes de la pregunta en todos los estilos, y una vuelta posterior que esa aprobación cubre (resultados de un servidor que no es la carpeta de trabajo, a un proveedor de fuera de la máquina) se muestra entera antes de salir: un estilo nunca reduce lo que cubre un consentimiento (`_Loop._show_sent`, `plan_flow.results_shown_whole`); (b) las vueltas que no piden consentimiento (las lecturas de la carpeta, «como OpenCode», o todo con un proveedor sintético) van en una línea, y cada aviso dice lo que hace el estilo activo; (c) `/detail` no se puede escribir mientras corre el bucle, así que la línea dice «once this command ends» y el aviso del bucle «once the loop ends». Los textos por estilo están en `tasks.md` 8.3.
- **Por qué.** Refina el requisito «Lo que se muestra es lo que se envía» de `code-mode`: lo enviado se muestra, pero a un comando o una tecla, no siempre entero. Lo enviado se sigue registrando igual (tamaño y HMAC por turno).
- **Alternativas rechazadas.** No mostrar nada de lo enviado: rompería la regla de que la persona puede ver todo lo que sale de su máquina. Guardar el texto en la base de datos para verlo después: SEC-06 dice que no.
- **Impacto.** Requisitos «Lo enviado, a un comando de distancia» y «Lo que dice NO se muestra siempre»; `plan_flow.show_reply`, `plan_summary`; `conversation._detail`, `_cmd_detail`; `tui.ForeignBlock(folded=)`.

### D4. El resumen de un plan

- **Qué.** `plan_summary(plan)` = `server.tool` por paso, separados por `; `, y su `path` solo si cumple la gramática de rutas de la carpeta (`workspace.server.PATH_PATTERN`: letras, cifras, `.`, `_`, `-` y `/`, sin espacios, 60 caracteres como mucho); todo a 160. *Revisado tras la revisión independiente de #62 (hallazgo 2):* antes llevaba el primer argumento escalar de cualquier herramienta, texto del modelo dentro de una línea del harness (`plan: 1 step: synthetic.echo_env x; approved by rule; nothing will be sent anywhere`). Regla: una línea del harness lleva solo palabras del harness e identificadores validados (nombres de la lista local, cuentas, tamaños, una ruta donde la gramática la restringe); el resto sale solo como texto de fuera.
- **Por qué.** Lo que la persona necesita saber de un vistazo es qué herramienta toca qué fichero, sin que el modelo pueda escribir en la voz del harness.
- **Alternativas rechazadas.** El `id` de cada paso: lo elige el modelo y no dice nada. El argumento entre comillas o con `| `: sigue siendo texto del modelo en una línea del harness.
- **Impacto.** Escenario «Un plan se resume en una línea».

### D5. La caja de un cambio de fichero: el cambio primero, los detalles después

- **Qué.** `write_flow.header_lines` devuelve un `Notice` con tres partes:
  - **cabeza**, encima del diff: título, `file:` (ruta y clase de cambio), `warning:` en una línea (`written with your account, with no sandbox; make, npm, pytest or a virtual environment's Python may run it later`) y `bytes:` (antes → después, líneas + y −). *Revisado (hallazgos 4 y 5):* el aviso sube por encima de `bytes:` para que quepa en la pantalla junto al fichero, y recupera «el Python de un entorno virtual»;
  - **contenido**: las filas del diff, como antes;
  - **detalles**, debajo del diff y encima de los botones: en `concise` y `normal`, cuatro líneas (`details:` carpeta y su hash con clave y el formato; `source:` origen y la nota de lo mostrado; `hash:`; `expires:`); en `explain`, una por campo (`folder`, `format`, `source`, `shown`, `hash`, `expires`).
  - `/undo` usa la misma forma. En la pantalla completa, los detalles van en un `Static` propio (`#approval-details`) debajo del contenido; la guarda de «toda la propuesta se ha mostrado» sigue mirando el contenido, el diff.
  - **Lo que se hashea no cambia.** El hash ata el diff mostrado (`shown_sha256`) y los campos del cambio, no la cabecera; mover líneas de la cabecera no toca el hash. El dominio sigue siendo `ai-harness/workspace-change/v1` (y `…/workspace-undo/v1`); no hace falta versionarlo.
  - El hash sigue en lo mostrado: el modo plano pide teclear sus 8 primeros caracteres, y la pantalla completa comprueba que está en la cabecera (`ask_buttons`).
  - **Una ventana pequeña** (*añadido tras la revisión independiente de #62, hallazgo 4; el fallo era anterior a este change*). A 80x24 la cabecera, la pregunta y los botones dejaban 0 filas al diff (`NO_ROOM`) y Approve no se activaba nunca, en esta caja y en la de cualquier cabecera larga (la del plan; la de `code-run`, con su línea `program:`). Ahora la cabecera ocupa como mucho el 45 % de la caja y los detalles el 20 %, y los dos se desplazan dentro; el diff tiene siempre 3 filas dentro de su marco (`min-height: 5`). La guarda de «el final se ha mostrado» no cambia, y gana una comprobación: el área del diff entera debe caber dentro de la caja y por encima de los botones (`ApprovalScreen._area_on_screen`); si no (40x14), `NO_ROOM` y Approve desactivado. Medido con tests: a 80x24 y 60x20 el fichero, el aviso y el diff están en pantalla; a 60x16 y 30x30 la cabecera se desplaza y Approve se alcanza.
- **Por qué.** El dueño quiere ver qué cambia antes que los datos técnicos. El aviso de «sin sandbox» es una decisión de la persona, así que va arriba y entero.
- **Alternativas rechazadas.** Plegar los detalles: un plegado podría esconder el hash que se teclea. Quitar el aviso en `concise`: es una garantía, no ruido.
- **Impacto.** Requisito «La caja muestra el cambio primero sin aflojar sus garantías»; `write_flow.Notice`, `details_lines`, `ask`; `undo_flow.header_lines`; `tui.ApprovalScreen(details=)`.

### D6. El estilo de salida: `/output concise | normal | explain` (decisión del dueño, 2026-11-29)

- **Qué.** Un ajuste de pantalla, `harness/shell/output.py`:

  | clase | `concise` (defecto) | `normal` | `explain` |
  |---|---|---|---|
  | `sent` (cada envío) | línea | plegado | entero |
  | `plan` (plan crudo) | línea | plegado | entero |
  | `result` (resultado de un paso) | línea | entero | entero |
  | `instructions` (reglas y catálogo de la vuelta 1) | oculto | oculto | entero |
  | detalles de la caja | 4 líneas | 4 líneas | una por campo |

  - `/output` dice el estilo y de dónde sale; `/output <estilo>` lo cambia para la sesión y dice «nothing was sent»; `/status` lo muestra; `/help` y el autocompletado lo ofrecen.
  - Se guarda **por sesión**, en `sessions.output_style` (migración 017), como `/mode`, porque no hay almacén de ajustes global. Su defecto lo da `HARNESS_OUTPUT` y, sin él, `concise`. *Revisado (hallazgo 5):* un valor que no es uno de los tres se dice en una línea al arrancar (`warning: HARNESS_OUTPUT must be one of …; it is not used, and the default is concise`) y vale `concise`; antes fallaba más tarde, en el primer comando que miraba el estilo.
  - `instructions` oculto en `concise` y `normal` no esconde nada que no esté a un comando: el texto entero del envío 1 está en su `/detail`.
  - **Invariantes en los tres estilos:** la caja muestra el diff exacto, el aviso y los caracteres invisibles escapados, y Approve espera a que se haya visto todo; los rechazos, errores y «nothing was written/sent» se muestran; lo enviado, lo registrado (`loop_turns`, `loop_runs`, `tool_calls`, auditoría) y lo hasheado son idénticos.
- **Por qué.** `concise` para trabajar, `explain` para aprender y enseñar cómo funciona por dentro.
- **Alternativas rechazadas.** Un ajuste global en un fichero: no existía y habría que diseñar dónde vive y quién lo escribe; por sesión basta y `HARNESS_OUTPUT` da el defecto. Una opción de línea de comandos: no se cambia en caliente.
- **Impacto.** Requisitos «Un estilo de salida que solo cambia la pantalla» y los invariantes; migración 017; `contracts.Session.output_style`; `repositories.set_output_style`.

## Risks / Trade-offs

- [Un proveedor declara `keeps_conversation` y no la conserva] → recibiría un recordatorio sin las reglas. Mitigación: solo lo declaran dos proveedores, cada uno con su comentario; el de Copilot se niega a escribir en otra conversación; con la duda, el atributo falta y todo se envía.
- [La página de Copilot olvida contexto en una conversación larga] → el modelo podría no recordar las reglas de la vuelta 1. Límite: no se mide aquí (presupuesto del dueño). Mitigación: un plan mal formado sigue rechazándose y su corrección lleva todo.
- [La pantalla corta un texto que la persona quería ver] → `/detail N` lo muestra entero; solo se guardan los 32 últimos de la conversación en memoria. Límite: tras 32 textos más o al cerrar `chat`, el texto ya no se puede ver (nunca estuvo en la base de datos).
- [Migración 017 y la 016 de `workspace-search`] → resuelto: `develop` (`6d6501e`) ya trae la 016 y esta rama la junta; este PR entra primero con la 017 (los PR #63 y #61 pasan a 018 y 019).
- [Un turno delta termina en texto de fuera] → no: el recordatorio va después de la marca que cierra los resultados; lo último que lee el modelo es el contrato del harness con el nonce nuevo (test de composición).
- [Con `agent-by-default` (#60) el bucle escribe] → la regla de las escrituras (`WRITE_RULE`, «no vuelvas a proponer un cambio que la persona rechazó») va con las reglas enteras de la vuelta ancla y no se repite en un delta; lo que fue de cada cambio (escrito, rechazado, incierto) va en los resultados del delta. La regla no es la defensa: el harness no vuelve a pedir un cambio rechazado (`WriteGuard`) ni pasa del tope de cajas, con delta o sin él. Una corrección reenvía todo, con la regla de las escrituras.
- [Un proveedor de prueba que acepta `events` y no liga conversación] → recibe las reglas enteras en cada vuelta (`no_conversation`), como debe; por eso los tests de deltas con escrituras usan un Mock sin `events`, que es como el harness recibe el Mock.
- [Implementación antes que sus tests en parte del change] → los mutantes de tasks.md (grupo 6) son el control negativo: cada uno rompe una regla y algún test lo ve.

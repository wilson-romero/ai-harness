# Design

## Context

Decisión del dueño del 2026-11-29: «como Claude Code, Codex y OpenCode: escribo sin `/plan` ni `/agent`». Lo que había el mismo día sobre `origin/develop` = `82f23e8` (medido en `proposal.md`): un mensaje normal es una pregunta sin herramientas; el lazo (`/agent`, code-mode A3) lee y devuelve resultados pero no escribe y no arranca sin `HARNESS_LOOP_PROVIDERS`; `/plan` es una pregunta y un plan, y es lo único que escribe (una caja por fichero, workspace-write D6), sin que el modelo sepa qué pasó.

Premisas heredadas, medidas aquí antes de diseñar sobre ellas:

- **El escritor ya tiene todas las guardas fuera del lazo.** `write_flow.run_change` prepara el cambio sin escribir, muestra el diff exacto, decide con `approvals.decide` (código o botones, nunca sin terminal interactiva) y solo escribe con `granted` antes de la caducidad; `tests/unit/test_workspace_write*.py` lo prueban (66 tests sobre `82f23e8`). Este change no toca `run_change`: lo llama desde el lazo con el mismo `Asker`.
- **El lector de planes ya sabe de escrituras.** `plan.read_plan` marca `operation = "write"` solo para el servidor interno con `writes_by_diff`, nunca `auto_read`, y rechaza un plan mixto con `mixed_plan`. La pasarela rechaza toda escritura (`write_requires_approval`), así que `execute_plan` no puede escribir.
- **`/undo` ya ve los planes del lazo.** `undo_flow.last_write` une `workspace_writes` → `tool_calls.plan_id` → `plan_runs.session_id`; un plan del lazo graba su fila en `plan_runs` con la sesión (`write_flow.run_write_plan` llama a `record_plan`). Medido: `tests/unit/test_agent_default.py::test_undo_puts_back_what_a_plain_message_wrote` pasa sin tocar la consulta.
- **Los motivos de parada del lazo son una lista cerrada en la base de datos** (migración 013, `CHECK` de `stop_reason`). Este change usa solo motivos que ya existen, para no abrir una migración que choque con la 016 de `feature/workspace-search`.

## Goals / Non-Goals

**Goals:** que escribir sin comando sea el agente; que `/plan` sea el modo plan; que el modelo sepa qué pasó con cada cambio; que ninguna escritura salga sin su caja y la respuesta de la persona; que la fusión con `feature/loop-prompt-economy` y `feature/workspace-search` sea fácil.

**Non-Goals:** borrar o mover ficheros, ejecutar órdenes, deltas de prompt, medir Copilot real (A4), cambiar `main.py plan`.

## Decisions

### D1 · Cuándo un mensaje normal es el agente

**Qué.** Un mensaje sin comando corre el lazo con escrituras cuando se cumplen las dos condiciones: el proveedor está permitido (`HARNESS_LOOP_PROVIDERS`) y hay al menos una herramienta que ofrecer (la carpeta de trabajo, que por defecto es la carpeta de arranque, o una lectura de la lista MCP). Si no, el mensaje es la conversación de siempre: una pregunta, sin instrucciones ni catálogo. Una lista MCP que no se puede leer también lleva a la conversación de siempre, con un aviso de una línea. Un valor mal escrito de `HARNESS_LOOP_MAX_TURNS` o `HARNESS_AUTO_READ` se rechaza y no se envía nada, como en `/agent`.

`HARNESS_LOOP_PROVIDERS` sin definir permite **todos** los proveedores; definida en blanco, o `none`, apaga el agente para todos (R6); una lista nombra los permitidos. Con el agente apagado, la línea de arranque lo dice una vez: `the agent is off for <proveedor> (HARNESS_LOOP_PROVIDERS); plain messages go as plain chat and /agent is refused`.

El Mock sigue igual: es un proveedor más, sintético (`synthetic_content`), así que sus resultados nunca piden la caja de envío y los tests y demos corren sin variable.

**Por qué.** El dueño pidió no teclear comandos ni variables en el uso real. La variable se pensó (code-mode A3) como el consentimiento de que los resultados salgan de la máquina; desde B2-12 (decisión del dueño del 2026-11-28) lo leído de la carpeta ya sale sin preguntar y lo de MCP pide su propia caja (A3-14), así que la variable ya no protege nada que las cajas no protejan: solo estorba. Se conserva como interruptor (`none`) para quien no quiera el agente.

**Alternativas consideradas y rechazadas.**
- *Mantener la variable obligatoria:* el uso real necesitaría `HARNESS_LOOP_PROVIDERS=copilot` para cada arranque, contra lo pedido.
- *Una variable nueva `HARNESS_AGENT=on|off`:* dos variables para lo mismo, con combinaciones que habría que explicar (`on` y un proveedor no listado).
- *Cadena vacía como «ninguno»:* el resto de variables del harness tratan el vacío como el valor por defecto (`HARNESS_AUTO_READ`); hacerlo al revés aquí confundiría.
- *Un mensaje sin herramientas también como lazo:* enviaría las instrucciones y una gramática de plan sin ninguna herramienta que usar; coste sin valor.
- *Rechazar el mensaje si la lista MCP no se lee:* un error de configuración de MCP dejaría a la persona sin conversación; ir sin herramientas es seguro (no sale nada de una herramienta) y el aviso lo dice.

**Impacto.** Spec `agent-default` (requisitos «Un mensaje normal es el agente», «Cuándo es la conversación de siempre», «Sin variable para el uso real»); delta de `code-mode` («Consentimiento del bucle»); `conversation._question`, `_agent`, `loop.loop_settings`. Tests de `HARNESS_LOOP_PROVIDERS` sin definir que esperaban un rechazo pasan a esperar el lazo.

### D2 · `/plan` es el modo plan

**Qué.** Con el agente permitido, `/plan PREGUNTA` corre el mismo lazo con una vista sin herramientas de escritura (`_plan_config(writes=False)`), sin escritor (`run_writes = None`) y con otra introducción (`PLAN_MODE_INTRO`: investiga, responde con lo que harías, no hay escrituras). Las lecturas vuelven al modelo como en el agente. Un plan con una escritura se rechaza dos veces: el lector no conoce la herramienta (`tool_not_allowed`) y, si la conociera, `approve_and_run` no tiene escritor (`writes_not_offered`). Con el agente apagado para el proveedor, `/plan` es la pregunta única de code-mode tramo 2 (resultados solo en pantalla), sin escrituras.

**Por qué.** Es el modo plan de esas herramientas: investigar sin cambiar nada. Reusar el lazo da al modo plan las mismas guardas (topes, nonce por vuelta, resultados como datos, caja de envío de MCP) sin código nuevo.

**Alternativas consideradas y rechazadas.**
- *`/plan` como hasta ahora (una pregunta, resultados solo en pantalla):* el modelo no podría investigar: no ve lo que lee.
- *Una sola capa (solo quitar las herramientas del catálogo):* si un día la vista volviera a tenerlas, el modo plan escribiría; dos capas independientes cuestan dos líneas.

**Impacto.** Spec `agent-default` («El modo plan no escribe»), delta de `workspace-write`; `PlanSetting.plan_mode`, `plan_prompt.PLAN_MODE_INTRO`, `conversation._cmd_plan`.

### D3 · La forma de una vuelta con escrituras

**Qué.** Un plan es de lecturas o de escrituras, nunca las dos cosas: se mantiene `mixed_plan`. Las lecturas van por la regla (o por su caja) y sus resultados vuelven en la vuelta siguiente; un plan de escrituras va a `write_flow.run_write_plan`: una caja por fichero, en orden, y se para en el primero que no se escribe. En la vuelta siguiente el modelo recibe, por cada paso, una línea del harness con lo que pasó (`escrito (N bytes); la persona aprobó su diff`, `no escrito: la persona lo rechazó en su caja; no se escribió nada`, `no escrito (<código>): <motivo>; no se escribió nada`, `incierto: …; el harness no lo reintenta`, `no se ejecutó (el plan se detuvo antes)`), nunca una línea del fichero. El contenido del cambio salió del propio modelo, así que no sale nada nuevo de la máquina salvo el motivo de un rechazo (que ya dice, como el de una lectura, algo del fichero: que existe, que `old_lines` aparece dos veces), y eso también lo para `/workspace send off`.

La regla de escrituras va en cada vuelta que ofrece escrituras (`loop_rules`, también en las vueltas de resultados y de corrección), y dice «lee primero en un plan y escribe en el de la vuelta siguiente» y «no vuelvas a proponer un cambio que la persona rechazó».

**Por qué.** Separar lecturas y escrituras es lo más seguro que sigue funcionando con Copilot: `edit` exige que el fichero se haya leído en la sesión y que `old_lines` aparezca una vez, así que el modelo tiene que haber visto el fichero en una vuelta anterior para escribir un `old_lines` que encaje; un plan mixto «lee y edita» le haría escribir `old_lines` a ciegas. Además, un plan tiene una sola forma de aprobarse (la regla o una caja por plan, o una caja por fichero) y una vuelta lleva o resultados o desenlaces. Si Copilot mezcla, el motivo vuelve una vez (la corrección de A3) y puede partirlo.

Esta decisión **sustituye** la decisión del dueño «un plan que mezcla lecturas y escrituras se rechaza» (workspace-write D6), que el dueño dio por sustituida el 2026-11-29: la conclusión es la misma, pero ahora es una decisión de este change, con estas razones.

**Alternativas consideradas y rechazadas.**
- *Planes mixtos en orden:* dos ejecutores entrelazados (el del hilo para las lecturas, el de las cajas para las escrituras), una lectura que cumple el «leído en la sesión» sin que el modelo haya visto el fichero, y una vuelta que mezcla resultados y desenlaces. Más código, menos claro, y la caja ya enseña el diff real aunque `old_lines` venga a ciegas: el riesgo no es escribir sin ver, es pedir cajas que la persona rechazará.
- *No devolver nada al modelo tras escribir:* el modelo no sabría si seguir o terminar, y propondría lo mismo otra vez.
- *Devolver el diff o el fichero escrito:* añade texto del fichero (las líneas de contexto) que el modelo no escribió; sin necesidad.

**Impacto.** Spec `agent-default` («Lo que vuelve al modelo tras un cambio», «Primero leer, después escribir»); delta de `workspace-write`; `loop.write_state`, `results_block`, `plan_prompt.WRITE_RULE`, `plan_flow.approve_and_run`.

### D4 · Lo que dicen los textos

**Qué.** La línea de arranque: `Type what you want and press Enter; every file change asks you first. /plan only plans: what it reads goes to the provider as for a message (/workspace send off stops it), and it writes nothing.` (R2). La ayuda: `/plan` «plan mode: the model reads (what it reads goes to the provider, as for a message) and replies with what it would do; nothing is written», `/agent` «the same as typing the question (an alias); --box asks every plan». La línea de la carpeta: `type what you want: the model may read files here and what it reads goes to <proveedor> without asking; changes always ask: a message can propose to create or edit files, each one shown as its exact diff in its own box, and nothing is written unless you approve it; /plan only plans; …`. Con el agente apagado: `the agent is off for <proveedor> (HARNESS_LOOP_PROVIDERS): plain messages go as plain chat, nothing of the folder is sent and nothing is written; /plan reads and only shows; …`. La nota de resultados guardados (A3-13) sale una vez por sesión, no tras cada lazo.

**Por qué.** Lo pidió el dueño: decir en claro que los cambios siempre preguntan. Repetir la nota tras cada mensaje la volvería ruido ahora que cada mensaje es un lazo.

**Alternativas consideradas y rechazadas.** *Dejar «/agent sends…»:* nombra un comando que ya no hace falta teclear.

**Impacto.** Spec `agent-default` («Los textos dicen que cada cambio pregunta»); `conversation.STYLED_HINT`, `WRITES_SAID`, `_reach`, `_send_shown`; `commands.TABLE`; `completion`; `loop_flow.run_loop` (la nota).

### D5 · Invariantes y topes

**Qué.** Lo que tiene que valer siempre, cada uno con su test y su mutante (tasks 5):

1. **Ninguna escritura sin la caja con el diff exacto y una aprobación explícita.** El lazo no tiene otro camino que `run_write_plan` → `run_change` → `ask` → `decide`. Nunca por la regla (`auto_read` no existe para una escritura), nunca aprobada sola, ni en modo plano ni en la pantalla completa. En una terminal no interactiva la caja se muestra y nada se escribe.
2. **Solo un rechazo explícito vuelve al modelo.** Una caja caducada, sin decidir o cortada con Ctrl+C **para el lazo** sin enviar nada más (`not_approved`, o `interrupted` con Ctrl+C: el plan queda `interrupted`). Así un lazo nunca sigue preguntando a una persona que no está.
3. **Un cambio rechazado no se vuelve a pedir en el mismo lazo.** Un cambio se reconoce por su efecto, el fichero y el SHA-256 de los bytes que dejaría (R1): si el modelo propone un paso con el efecto de uno rechazado (o el mismo paso con los mismos argumentos canónicos), el lazo para (`not_approved`) sin abrir la caja. La tercera caja rechazada de un lazo también lo para (R1). El harness nunca reintenta un cambio por su cuenta; uno `uncertain` no se reaplica.
4. **Tope de cambios por lazo: `MAX_LOOP_WRITES = 10`**, contados por paso intentado (con caja o rechazado antes). Un plan que lo pasaría no se ejecuta: el lazo para (`plan_stopped`) antes de abrir ninguna caja. Diez es un plan entero (`MAX_STEPS`): una tarea de varios ficheros cabe, y una persona no recibe más de diez cajas por mensaje.
5. **Los topes de vueltas no cambian**: `HARNESS_LOOP_MAX_TURNS` (5 por defecto, 10 como mucho) y una vuelta de cierre sin catálogo.
6. **Lo que el harness nunca lee sigue sin leerse ni enviarse**, y `/workspace send off` para el lazo también ante un desenlace de escritura (es un paso de la carpeta, `workspace_steps`). La caja del primer envío de resultados MCP (A3-14) no cambia. Lo que no cubre: una orden aprobada de `code-run` corre con tu cuenta y puede leer esos ficheros; su salida vuelve al proveedor salvo que parezca llevar credenciales (de mejor esfuerzo, `code-run`).
7. **`/workspace off`**: no quedan herramientas de la carpeta; sin lista MCP, el mensaje es la conversación de siempre.
8. **Inyección.** Un fichero o un resultado no pueden aprobar (la aprobación es una respuesta de la terminal ligada al hash de la caja que la muestra; el texto ajeno se muestra tras `| ` y la terminal toma el código de la última línea `hash:` del harness) ni teclear un comando (una respuesta del modelo nunca se lee como línea de la conversación). Un fichero sí puede convencer al modelo de proponer un cambio: ese cambio pide su caja como cualquier otro.
9. **Auditoría de todo**: cada vuelta (`loop_turns`), cada plan (`plan_runs`), cada lectura (`tool_calls`, `workspace_events`), cada cambio (`tool_calls`, `workspace_writes`), cada deshacer (`workspace_undos`), sin rutas ni texto.

**Por qué.** Es la regla del plan por hitos: «escribir, nunca sin la aprobación del contenido exacto, ligada a su hash» y «nunca se reenvía». Parar ante una caja sin respuesta evita que el lazo gaste envíos sin nadie delante.

**Alternativas consideradas y rechazadas.**
- *Parar el lazo en el primer cambio rechazado:* el modelo no podría ofrecer otra cosa ni explicar; el dueño pidió por defecto decírselo y dejarle contestar.
- *Volver a preguntar un cambio repetido:* convierte un «no» en una pregunta que se repite hasta que la persona cede.
- *Un motivo de parada nuevo (`write_repeated`, `write_cap`):* exige una migración del `CHECK` de `loop_runs` que chocaría con la 016 de `feature/workspace-search`; los motivos existentes (`not_approved`, `plan_stopped`) dicen lo mismo y la línea en pantalla dice cuál fue.
- *Tope de cambios por mensaje en vez de por lazo:* es lo mismo: un mensaje es un lazo.

**Impacto.** Spec `agent-default` («Ninguna escritura sin su caja», «Una caja sin respuesta para el lazo», «Un cambio rechazado no se vuelve a pedir», «Tope de cambios por lazo», «Un fichero no aprueba ni teclea comandos»); `loop_flow._check_writes`, `_written`; `write_flow.run_write_plan` (Ctrl+C).

### D6 · `/undo` sobre lo que escribió el lazo

**Qué.** `/undo` deshace la última escritura aplicada de la sesión, venga de un mensaje normal o de `/agent`. Sigue siendo solo de la persona (no es una herramienta de la tabla: un plan que la nombra es `tool_not_allowed`), con su propia caja, un nivel, sin borrar. Cambian el texto (`nothing_to_undo: no write of the agent was applied in this session`) y la especificación; la consulta no cambia (medido, ver Context).

**Por qué.** Las escrituras ya no vienen de `/plan`; la consulta mira los planes de la sesión, que es lo correcto.

**Alternativas consideradas y rechazadas.** *Restringir `/undo` a lo escrito por un tipo de comando:* no hay razón; la sesión es el límite.

**Impacto.** Delta de `workspace-undo`; `undo_flow` (texto y docstrings).

### D7 · Coste del prompt y fusión con las ramas en curso

**Qué.** Cada mensaje con herramientas lleva en su primer envío las instrucciones, la gramática y el catálogo (2 342 caracteres con las lecturas de la carpeta, 3 169 con las escrituras; medido en `proposal.md`). No se hace nada más aquí: las deltas a partir del segundo envío, la vista plegada del prompt y la caja compacta son de `feature/loop-prompt-economy`. Los cambios en `loop_flow.py` y `plan_prompt.py` son pocos y localizados: un parámetro `command`, dos métodos nuevos (`_check_writes`, `_written`), el catálogo con `writes=`, la nota una vez, y una introducción nueva sin tocar `LOOP_INTRO`. `feature/workspace-search` (PR #55) añade `workspace.grep`/`glob` como lecturas: entran solas en el catálogo del agente y del modo plan, sin cambio aquí.

**Por qué.** Lo pidió el coordinador: fusión fácil.

**Alternativas consideradas y rechazadas.** *Un lazo nuevo para el agente con escrituras:* duplicaría la mitad de `loop_flow.py` y haría la fusión más difícil.

**Impacto.** tasks 7 (fundir `develop` cuando aterricen las otras ramas).

### D8 · `/agent` es un alias, con dos diferencias

**Qué.** `/agent PREGUNTA` hace lo mismo que escribir `PREGUNTA`, salvo: admite `--box` (todas las lecturas del lazo a la caja, A2-4) y, si el agente no puede correr (proveedor no permitido, ninguna herramienta, lista ilegible), se rechaza con el motivo y no envía nada, en vez de ir como conversación. El historial guarda `/agent PREGUNTA`; un mensaje normal se guarda como se escribió.

**Por qué.** Quien teclea `/agent` pide el agente: recibir en silencio una conversación sin herramientas sería una sorpresa.

**Alternativas consideradas y rechazadas.** *Quitar `/agent`:* rompería la costumbre y los runbooks; el dueño pidió mantenerlo como alias.

**Impacto.** Spec `agent-default` («/agent es un alias»); `conversation._cmd_agent`; `commands.TABLE`.

## Revisión independiente de #60 (2026-11-29)

La revisión independiente de `a99befc` dio el merge por bueno y pidió seis arreglos en la misma rama. Cada uno con su test que falla primero (sobre `1f645c0`, tasks 9.1) y, el 1 y el 4, con su mutante (tasks 9.2).

### R1 · Un cambio rechazado se reconoce por su efecto, y los rechazos tienen tope (ALTA-1)

**Qué.** El escritor, después de preparar un cambio y antes de abrir su caja, mira la memoria del lazo (`write_flow.WriteGuard`, en `PlanSetting.write_guard`): si el par (fichero, SHA-256 de los bytes que dejaría) es el de un cambio que la persona rechazó en este lazo, no abre la caja, deja la fila `not_asked`/`not_approved` y el lazo para (`not_approved`). Una caja rechazada guarda su par. Además, las dos primeras cajas rechazadas de un lazo vuelven al modelo y la tercera lo para (`MAX_LOOP_REJECTIONS = 2`).

**Por qué.** Comparar el paso por sus palabras (`canonical_arguments`) dejaba pasar el mismo cambio con una línea más de contexto: otra caja para algo ya rechazado. El efecto es lo que la persona rechazó. El tope de rechazos acota el cansancio: un modelo que propone variantes distintas no puede seguir pidiendo cajas sin fin.

**Alternativas consideradas y rechazadas.** *Parar ante cualquier escritura en un fichero rechazado:* impediría una corrección legítima («no así, de esta otra forma»). *Comparar el diff:* dos diffs distintos pueden dejar los mismos bytes. *Un tope más bajo (1):* el modelo no podría ofrecer una sola alternativa.

**Impacto.** Requisitos «Un cambio rechazado no se vuelve a pedir» y «Tope de rechazos por bucle»; `write_flow.WriteGuard`, `run_change(guard=…)`, `loop_flow._written`; sin migración (la fila usa `ok`/`not_asked`/`not_approved`, que el `CHECK` de 012 ya admite; el plan queda `rejected`).

### R2 · El modo plan dice que lo que lee sale (MEDIA-1)

**Qué.** La ayuda de `/plan`, la línea de arranque y la línea de la carpeta dicen que lo que lee el modo plan va al proveedor como en un mensaje y que `/workspace send off` lo para (`conversation.PLAN_SAID`).

**Por qué.** «Solo planifica» y «no se escribe nada» se leían como «no sale nada».

**Alternativas consideradas y rechazadas.** *Pedir una caja en el modo plan:* contradice B2-12 (decisión del dueño) sin razón nueva.

**Impacto.** Requisito «El modo plan envía lo que lee»; textos.

### R3 · `/undo` pasa por encima de las creaciones (MEDIA-2; decisión del dueño tomada por defecto, 2026-11-29)

**Qué.** `/undo` elige la escritura más reciente de la sesión que no es una creación aplicada (`undo_flow.pick`); cada creación más reciente que salta la nombra en una línea (`created by the agent, not removed: <ruta>; delete it by hand if unwanted`). Si solo hay creaciones, `created_file` como antes, nombrándolas. Una escritura `uncertain` no se salta. Sigue siendo un nivel, con su caja y su rechazo si el fichero cambió.

**Por qué.** Un mensaje que edita A y después crea B dejaba la edición de A imposible de deshacer: `/undo` siempre elegía la creación de B y la rechazaba. La regla del dueño (nunca borrar) se mantiene.

**Alternativas consideradas y rechazadas.** *Borrar B:* contra la regla del dueño. *Pedir a la persona que elija:* `/undo` no lleva argumentos (workspace-undo D7). *Saltar también lo incierto:* deshacer algo anterior a un fichero que quizá cambió no es seguro.

**Impacto.** Delta de `workspace-undo` («Deshacer la última escritura aplicada de la sesión», «Un fichero creado no se borra»); `undo_flow.pick`, `undo.created_path`. **Decisión tomada por defecto, para que el dueño la confirme.**

### R4 · Ninguna ruta absoluta vuelve al modelo (BAJA-1)

**Qué.** La relectura fallida de una escritura dice el tipo y el errno del error (`write._error_kind`), no su texto, que nombraba la ruta absoluta (y la cuenta). Además, `loop.write_state` borra toda ruta absoluta de un detalle antes de enviarlo (`no_absolute_paths`): dos capas.

**Por qué.** El detalle de un cambio vuelve al modelo en la vuelta siguiente.

**Alternativas consideradas y rechazadas.** *Solo la segunda capa:* deja el texto crudo en pantalla y en el detalle. *No enviar ningún detalle:* el modelo perdería «old_lines aparece dos veces».

**Impacto.** Requisito «Lo que vuelve al modelo tras un cambio».

### R5 · El modo plan no recibe escritor: test de cableado (BAJA-2)

**Qué.** Un test que mira el `PlanSetting` que la conversación da al lazo: `/plan` sin escritor y en modo plan; el mensaje y `/agent`, con escritor. Mata el mutante M4, que la vista sin escrituras dejaba vivo.

**Por qué / Alternativas / Impacto.** Solo test; sin cambio de código.

### R6 · `HARNESS_LOOP_PROVIDERS` en blanco es ninguno (BAJA-3)

**Qué.** Solo sin definir permite todos; definida en blanco (o solo espacios y comas) es `none`, y la cabecera lo dice (`HARNESS_LOOP_PROVIDERS is set but blank, which means no provider; unset it to let the agent run for every provider`).

**Por qué.** Quien escribe la variable y la deja vacía no pretende abrirla a todos; antes de este change, vacía era ninguno.

**Alternativas consideradas y rechazadas.** *Rechazar el valor en blanco:* dejaría la conversación sin arrancar por una variable vacía.

**Impacto.** Requisito «Sin variable para el uso real»; delta de `code-mode` («Consentimiento del bucle»); `loop.loop_settings`.

## Restricciones anteriores que se levantan

Para que una revisión independiente compruebe cada una:

1. `HARNESS_LOOP_PROVIDERS` sin definir ya no rechaza el lazo (`loop.loop_settings`; `tests/unit/test_mcp_loop.py::test_the_settings_default_to_five_turns_and_every_provider`).
2. `/agent` y el mensaje normal escriben, con la caja de cada fichero (`plan_flow.approve_and_run` ya no rechaza con `loop_to`; `conversation._run_agent` da el escritor; la vista del agente tiene `write` y `edit`).
3. Un mensaje normal envía por defecto lo leído de la carpeta al proveedor (antes solo con `/agent` y la variable): es B2-12 aplicado al mensaje normal.
4. `/plan` envía lo leído al modelo (antes, solo a la pantalla) cuando el agente está permitido.

Y una que se añade: `/plan` ya no escribe.

## Risks / Trade-offs

- [Copilot propone planes de escritura mal formados o mixtos] → el motivo vuelve una vez (corrección de A3); una segunda vez para el lazo. Se mide en A4 (pendiente del dueño).
- [La persona aprueba un cambio malo sin leerlo] → la caja enseña el diff exacto y avisa de que lo escrito corre con su cuenta; `/undo` deshace un nivel. El harness no puede leer por la persona.
- [Un fichero hostil convence al modelo de proponer cambios] → cada cambio pide su caja; un rechazo no se vuelve a pedir; el tope de 10 por lazo.
- [Cada mensaje cuesta más caracteres] → las deltas de `feature/loop-prompt-economy`; sin herramientas, el mensaje es la conversación de siempre.
- [Por defecto lo leído sale de la máquina sin preguntar] → es B2-12 (decisión del dueño); `/workspace send off` y `HARNESS_LOOP_PROVIDERS=none` lo paran; el harness no lee ni envía lo que nunca se lee. Una orden aprobada (`code-run`) sí puede leerlo y su salida vuelve al proveedor: el agente no puede proponer una que lo nombre (`denied_name_in_argv`) y una salida que parece llevar credenciales se retiene, las dos de mejor esfuerzo (code-run, segunda revisión independiente de #63).
- [Un rechazo de escritura dice algo del fichero al modelo (que existe, cuántas veces aparece `old_lines`)] → igual que el rechazo de una lectura; `/workspace send off` lo para.

**Límites que no se arreglan aquí:** `mixed_plan` cuesta una vuelta cuando el modelo mezcla; el tope de 10 se cuenta por paso intentado, también los rechazados antes de la caja; un cambio rechazado se reconoce por su efecto exacto (R1): uno que deja otros bytes, aunque sea un espacio, es otro cambio y pide su caja, hasta el tercer rechazo; la nota de resultados guardados sale una vez por sesión y por proceso del lazo, no por conversación.

## Migration Plan

Sin migración de datos. Quien quiera el comportamiento anterior pone `HARNESS_LOOP_PROVIDERS=none`: los mensajes son la conversación de siempre y `/plan` la pregunta única (sin escrituras). Vuelta atrás: revertir el merge.

## Open Questions

Ninguna bloqueante. Decisiones tomadas por defecto (para que el dueño las confirme): D1 (sin variable, todos los proveedores; `none` o en blanco apaga, R6; lista ilegible → conversación con aviso), D3 (sin planes mixtos), D5 (10 cambios por lazo; el mismo efecto rechazado → para; el tercer rechazo → para, R1; sin respuesta → para; los dos primeros rechazos → vuelven al modelo), D8 (`/agent` se rechaza donde el mensaje iría como conversación), R3 (`/undo` pasa por encima de las creaciones y las nombra).

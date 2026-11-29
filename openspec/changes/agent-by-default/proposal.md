# Proposal

## Why

El dueño lo decidió el 2026-11-29: «como Claude Code, Codex y OpenCode: escribo sin `/plan` ni `/agent`». Hoy no es así. Medido el 2026-11-29 en macOS sobre `origin/develop` = `82f23e8`:

- un mensaje sin comando es **una sola pregunta sin herramientas**: `Conversation._question` (`harness/shell/conversation.py`) llama a `SessionService.ask_taken` y nada más; el modelo **no puede leer** la carpeta de trabajo aunque esté puesta;
- el lazo que lee y devuelve resultados (`/agent`, code-mode A3) **no arranca sin una variable**: con `HARNESS_LOOP_PROVIDERS` sin definir, `loop_settings` devuelve un conjunto vacío y `/agent` se rechaza (`tests/unit/test_shell_agent.py::test_without_consent_nothing_leaves_the_machine`, caso `{}`);
- **`/agent` no escribe** (workspace-write D6): su vista de la carpeta no tiene `workspace.write` ni `workspace.edit`, y `plan_flow.approve_and_run` rechaza un plan de escrituras con `writes_only_in_plan` cuando `loop_to` está puesto;
- **solo `/plan` escribe**, y `/plan` es una pregunta y un plan: lo que escribe no vuelve al modelo, así que una tarea de «lee, cambia y dime» son **tres** comandos tecleados (`/plan lee…`, `/plan cambia…`, otra pregunta);
- cada lazo dice al final una nota de que la conversación guarda resultados (`loop_flow.run_loop`, `HOLDS_RESULTS`) **en cada lazo** que los envió, no una vez.

La primera vuelta de un lazo lleva el bloque de instrucciones y el catálogo: **2 342** caracteres con las dos lecturas de la carpeta y **3 169** con las cuatro herramientas (lecturas y escrituras), medido el 2026-11-29 con `loop_instructions` y `plan_instructions` sobre una carpeta sintética. Desde este change, cada mensaje con herramientas lleva ese bloque en su primer envío; las deltas a partir del segundo envío son de `feature/loop-prompt-economy`, en curso.

Es el paso **2.2** cerrado del Hito 2 del plan por hitos (`docs/plan/2026-11-27-plan-por-hitos.md`: «lee los ficheros, propone cambios, los aplica con aprobación») con la forma que el dueño pidió, y cambia el paso **3.5** («modos plan y build»): el modo build pasa a ser el mensaje normal y `/plan` el modo plan.

## What Changes

- **Un mensaje normal es el agente** cuando el agente puede correr: el proveedor lo permite (`HARNESS_LOOP_PROVIDERS`) y hay al menos una herramienta (la carpeta de trabajo o una lectura de la lista MCP). El modelo puede leer (por regla, como hoy en `/agent`) y **proponer** cambios de ficheros (`workspace.write`, `workspace.edit`); cada cambio se muestra con su diff exacto en su propia caja y solo se escribe al aprobarlo. Si el modelo no necesita herramientas, responde en una vuelta.
- **Si el agente no puede correr, el mensaje es la conversación de siempre** (una pregunta sin herramientas): sin carpeta ni lectura MCP, tras `/workspace off`, con el agente apagado para el proveedor, o con una lista MCP que no se puede leer (con un aviso).
- **`HARNESS_LOOP_PROVIDERS` sin definir (o en blanco) permite todos los proveedores**; `none` lo apaga para todos; una lista sigue nombrando los permitidos. El uso real no necesita variable.
- **`/plan` es el modo plan**: el mismo lazo, sin herramientas de escritura en su catálogo ni escritor; el modelo investiga leyendo y responde con lo que haría; no se escribe nada. Con el agente apagado para el proveedor, `/plan` sigue siendo la pregunta única de code-mode tramo 2 (resultados solo en pantalla).
- **`/agent` es un alias del mensaje normal**, con dos diferencias documentadas: admite `--box` y, si el agente no puede correr, se rechaza sin enviar nada en vez de ir como conversación.
- **Dentro del lazo, un plan de escrituras** va al escritor de siempre (`write_flow.run_write_plan`, una caja por fichero, se para en el primero que no se escribe) y **lo que pasó con cada cambio vuelve al modelo** en la vuelta siguiente (`escrito`, `no escrito: la persona lo rechazó`, el código de un rechazo), sin una línea del fichero.
- **Topes nuevos del lazo:** como mucho **10** cambios propuestos por lazo (`MAX_LOOP_WRITES`); un cambio que la persona rechazó **no se vuelve a pedir** en el mismo lazo (el lazo para); una caja **sin respuesta** (caducada, sin decidir, Ctrl+C, terminal no interactiva) para el lazo sin enviar nada más. Solo un rechazo explícito vuelve al modelo.
- **`/undo`** deshace también lo que escribió el lazo (lo hacía ya por la consulta, que mira los planes de la sesión): cambian el texto y la especificación.
- **Textos:** la línea de arranque, `/help`, el autocompletado y la línea de la carpeta dicen «escribe lo que quieras; cada cambio pregunta; `/plan` solo planifica». La nota de resultados guardados sale una vez por sesión.
- **Documentación:** runbook (`docs/runbook/workspace-tools.md`, «El agente por defecto»), matriz SEC (SEC-03 y SEC-16), `SECURITY.md`, plan por hitos y una demo `scripts/demo_agent_default.py` (Mock) que termina en `demo: PASS`.

## Decisiones anteriores que se sustituyen

Por decisión del dueño del 2026-11-29 quedan **sustituidas**, y este change lo deja escrito en su `design.md` y en una nota en el diseño de cada change:

- «`/agent` no escribe» (workspace-write D6, decisión del dueño del 2026-11-28): ahora escribe, con la caja de cada fichero.
- «un plan que mezcla lecturas y escrituras se rechaza (`mixed_plan`)» (workspace-write D6): deja de ser una decisión del dueño. Este change **la vuelve a decidir por su cuenta** y la mantiene (design D3: primero lee, después escribe en otra vuelta), con sus razones.
- «solo `/plan` escribe»: `/plan` ya no escribe.
- «sin `HARNESS_LOOP_PROVIDERS` no sale nada» (code-mode A3, «Consentimiento del bucle»): sin definir, todos los proveedores.

## Qué NO entra en el alcance

- **No se relaja ninguna caja**: ni la de cada fichero, ni la del primer envío de resultados MCP a un proveedor no sintético (A3-14), ni la del plan de lecturas que no son por regla. Ninguna escritura va por regla.
- No hay borrar ni mover ficheros, ni ejecutar órdenes (`code-run`, paso 2.4), ni `grep`/`glob` (los añade `feature/workspace-search`, PR #55).
- No hay deltas de prompt a partir del segundo envío ni caja compacta: son de `feature/loop-prompt-economy`. Este change toca lo mínimo de `loop_flow.py` y `plan_prompt.py` para que la fusión sea fácil.
- No se mide con Copilot real si escribe planes de escritura válidos: es la medición A4 del Hito 1 (paso 1.5), pendiente del dueño.
- No se reintenta nada solo: un cambio rechazado no se vuelve a pedir; uno incierto queda `uncertain`.
- No cambia `main.py plan` (CLI): sigue siendo la pregunta única de lecturas.
- No hay migración nueva: los motivos de parada del lazo y los estados del plan ya existen (`plan_stopped`, `not_approved`, `interrupted`).
- Capacidades vigentes: grep del 2026-11-29 sobre `openspec/specs/` (`grep -rln -i "agent\|/plan\|workspace\|HARNESS_LOOP" openspec/specs/`): **1** fichero, `project-context`, por la carpeta `agents/` de la segunda memoria; no trata del agente ni de la carpeta de trabajo. Las capacidades que cambian (`code-mode`, `workspace-write`, `workspace-undo`) viven en changes sin archivar; este change trae sus deltas.

## Corte, riesgo, SEC y plataformas

- **Corte:** Corte 12 · Herramientas de la carpeta de trabajo (`docs/plan/2026-11-24-ai-harness-cortes.md`), tramos B3 y B4, y code-mode A3. Hito 2, paso 2.2 (forma final) y 3.5 (modos).
- **Riesgo:** **N2**: escribe en ficheros de la persona y envía lo leído a un proveedor fuera de la máquina por defecto.
- **SEC que cubre:** 03 (inyección: un fichero o una respuesta no aprueban ni teclean comandos), 07 (Ctrl+C en una caja para el lazo; una escritura incierta no se reintenta), 12 (la caja ligada a su hash, caducidad), 16 (escritura en la carpeta de trabajo, que se amplía con los requisitos y tests de este change).
- **Plataformas:** la puerta es macOS. El mismo código corre en Windows, sin ramas por plataforma; en Windows queda **NOT RUN**.

## Capabilities

### New Capabilities

- `agent-default`: qué hace un mensaje sin comando, cuándo es el agente y cuándo la conversación de siempre, qué son `/plan` y `/agent`, los topes de escrituras del lazo, lo que vuelve al modelo tras cada cambio y lo que dicen los textos.

### Modified Capabilities

- `code-mode` (change `code-mode`, sin archivar): «Consentimiento del bucle» y «El resultado es para la persona».
- `workspace-write` (change `workspace-write`, sin archivar): «Escrituras solo desde /plan y nunca mezcladas».
- `workspace-undo` (change `workspace-undo`, sin archivar): «Deshacer la última escritura aplicada de la sesión».

## Impact

- **Código que cambia:** `harness/shell/conversation.py` (el mensaje normal, `/plan`, `/agent`, textos), `harness/mcp/loop.py` (el valor por defecto de la variable, `MAX_LOOP_WRITES`, `write_state`), `harness/mcp/loop_flow.py` (el escritor dentro del lazo, sus topes, la nota una vez), `harness/mcp/plan_flow.py` (`plan_mode`, el rechazo sin escritor), `harness/mcp/plan_prompt.py` (la introducción del modo plan y la regla de escrituras en cada vuelta), `harness/workspace/write_flow.py` (Ctrl+C en una caja, la línea final), `harness/workspace/undo_flow.py` (texto), `harness/shell/commands.py` y `completion.py` (ayuda).
- **Tests:** `tests/unit/test_agent_default.py` (nuevo); los de `/plan` con escrituras pasan al mensaje normal; los de `/plan` de una pregunta corren con `HARNESS_LOOP_PROVIDERS=none`.
- **Dependencias:** ninguna nueva. **Migraciones:** ninguna.

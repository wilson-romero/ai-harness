# Proposal

## Why

El dueño usó `/agent` y `/plan` a mano con Copilot real el 2026-11-29 y todo funcionó, pero vio cuatro cosas que cuestan tiempo y pantalla (sus palabras, resumidas por el coordinador; ninguna cifra de Copilot real se ha medido aquí):

- **(a) Cada vuelta repite las reglas y el catálogo.** El segundo envío de un bucle («Con estos datos, responde… (vuelta 2 de 5)») vuelve a llevar las 9 reglas numeradas, el ejemplo y el catálogo entero, que la misma conversación de Copilot ya recibió en la vuelta 1. Medido el 2026-11-29 en macOS sobre `origin/develop` = `82f23e8`, con la demo del bucle (`scripts/demo_code_mode_loop.py`, paso b: dos planes por regla y la respuesta, Mock y servidor sintético): **2 186, 2 341 y 2 338 caracteres** por envío, **6 865** en total; de cada envío 2 y 3, **1 215** caracteres son reglas, ejemplo y catálogo repetidos. El dueño vio unos 7 s por vuelta, parte escribiendo y enviando un prompt largo (cifra suya, de Copilot real, sin recibo aquí).
- **(b)** Ese texto enviado se muestra entero y llena la ventana; lo que importa es la respuesta.
- **(c)** `/plan` muestra el JSON crudo del plan en un bloque: sirve como detalle, pero debería ir plegado bajo un resumen de una línea (`plan: 1 step: workspace.edit src/app.py`).
- **(d)** La caja de aprobación de `workspace.write`/`edit` abre con **10** líneas técnicas (carpeta y su hash con clave, formato, origen, aviso, nota de lo mostrado, hash, caducidad) antes del diff (`harness/workspace/write_flow.py`, `header_lines`, en `82f23e8`). El dueño quiere el cambio primero y claro.

Y una **decisión del dueño del 2026-11-29**, añadida durante el change: el nivel de lo que se muestra es un ajuste, como un «estilo de salida»: `/output concise | normal | explain`.

## What Changes

- **Deltas en el bucle (D1, D2).** Desde el segundo envío de un `/agent`, un turno de resultados lleva solo lo nuevo: el aviso de datos, los resultados entre sus marcas y un recordatorio corto del contrato de la respuesta con el **nonce nuevo** y «las mismas reglas y el mismo catálogo de la vuelta N». Las reglas y el catálogo vuelven enteros siempre que la conversación del proveedor no esté garantizada: sin turno ancla en este bucle, proveedor que no declara que conserva su conversación, proveedor de conversaciones remotas sin ninguna ligada, otra conversación remota, sesión no activa, catálogo distinto (`/workspace off`, lista editada), modo de respuesta distinto, y siempre en un turno de corrección. El nonce, la lectura y la validación del plan no cambian.
- **Pantalla (D3, D4).** El texto enviado en las vueltas 2 y siguientes y el JSON crudo de un plan válido se muestran según el estilo de salida: una línea, plegados (una tecla los abre) o enteros. Nada se oculta para siempre: `/detail N` (comando nuevo) muestra entero el texto N en los dos modos, y lo enviado se sigue registrando (tamaño y HMAC por turno, como antes). Un plan rechazado, un error o un paso que falló se muestran enteros siempre, y lo que una caja pide aprobar (y cada vuelta que esa aprobación cubre) también. Una línea del harness nunca lleva texto del modelo. La caja tiene filas para el diff también a 80x24.
- **La caja de un cambio de fichero (D5)**, también la de `/undo`: primero el fichero y la clase de cambio, el aviso de una línea («written with your account, with no sandbox; make, npm, pytest or a virtual environment's Python may run it later») y bytes y líneas; después el diff; después los detalles técnicos compactos (carpeta y su hash con clave, formato, origen y nota de lo mostrado, hash, caducidad); después los botones. Lo que se hashea no cambia.
- **Estilo de salida (D6, decisión del dueño):** `/output [concise|normal|explain]`, con `concise` por defecto. Se guarda por sesión (migración **017**, `sessions.output_style`) y su defecto lo da `HARNESS_OUTPUT`. Sale en `/status`, `/help` y el autocompletado. Solo cambia la pantalla: lo enviado, registrado, auditado y hasheado es idéntico en los tres.
- **Demo** `scripts/demo_code_mode_loop.py` ampliada (paso b mide los envíos; paso j, los tres estilos) y retocadas `demo_code_mode.py` y `demo_workspace.py` (usan `/detail` o `/output`). Runbook, matriz SEC (fila SEC-16) y este change.

## Qué NO entra en el alcance

- **No hay deltas entre bucles:** la vuelta 1 de cada `/agent` lleva siempre las reglas y el catálogo enteros, aunque la sesión ya los recibiera en un bucle anterior. Tampoco en `/plan`.
- **No se acorta el aviso de datos** de cada turno (las marcas `RESULTADOS` cambian en cada vuelta y su aviso las nombra) ni el texto de la vuelta 1.
- **No se mide Copilot real.** Las cifras son de la demo con el Mock; el ahorro de segundos por vuelta en la página real queda por medir (el presupuesto de envíos es del dueño).
- **No hay un almacén de ajustes global**: no existía; el estilo se guarda por sesión, como `/mode`. Una sesión nueva vuelve al defecto (`HARNESS_OUTPUT` o `concise`).
- **No cambia la caja del plan ni la caja de envío del bucle** (A3-14): siguen mostrando su contenido entero, en todos los estilos.
- **No cambia la CLI** (`main.py plan`, `main.py workspace write|edit`): sin conversación no hay `/detail`; la CLI sigue mostrando todo entero (la caja de `workspace write|edit` sí sigue el orden nuevo, porque comparte `header_lines`).
- **Ninguna capacidad vigente se modifica.** Grep del 2026-11-29 sobre `openspec/specs/` (`grep -rln -i "plan\|bucle\|loop\|catálogo\|caja\|approval" openspec/specs/`): **5** ficheros (`llm-provider`, `request-recovery`, `secret-redaction`, `session-management`, `project-context`), ninguno con requisitos del bucle de `/agent`, de la caja de un cambio de fichero ni de los bloques plegables. Esos requisitos viven en changes sin archivar (`code-mode`, `workspace-write`, `workspace-undo`, `collapsible-blocks`); este change añade su propia capacidad y no edita sus deltas. Lo que refina de ellos se dice en `design.md` (D3: «Lo que se muestra es lo que se envía» de `code-mode` pasa de «el texto entero» a «el texto entero a una tecla o un comando»).

## Corte, riesgo, SEC y plataformas

- **Corte:** Hito 2, velocidad **V2** punto 7 («no reenviar el contexto que Copilot ya tiene en la conversación») y **V3** («que se sienta rápido»: menos texto en pantalla) de `docs/plan/2026-11-27-plan-por-hitos.md`; dentro del Corte de code mode (`docs/plan/2026-11-24-ai-harness-cortes.md`).
- **Riesgo:** **N1**. Cambia lo que se envía al proveedor (menos texto, mismo contrato) y cómo se muestra la caja de una escritura (mismo contenido, mismo hash).
- **SEC que cubre:** SEC-06 (lo enviado se sigue registrando por turno, tamaño y HMAC), SEC-12 (la caja muestra el diff exacto que se escribe y ata su hash) y **SEC-16** (escritura en la carpeta de trabajo), que gana el requisito de la caja nueva y sus tests; no se abre una fila nueva.
- **Plataformas:** la puerta es macOS (tanda rápida sin Edge). El mismo código corre en Windows, sin `sys.platform` ni `os.name`; en Windows queda **NOT RUN**.

## Capabilities

### New Capabilities

- `loop-prompt-economy`: los turnos de un bucle sin las reglas que la conversación ya tiene (con su invalidación), el estilo de salida y `/detail`, y el orden de la caja de un cambio de fichero.

### Modified Capabilities

Ninguna en `openspec/specs/` (grep de arriba).

## Impact

- **Código que cambia:** `harness/mcp/plan_prompt.py` (`loop_reminder`), `loop.py` (`results_turn(anchor=)`), `loop_flow.py` (`Anchor`, `rules_needed`, el ancla del bucle, la pantalla), `plan_flow.py` (`show_reply`, `plan_summary`, clases de texto, `PlanView.detail`), `plan_cli.py`, `harness/workspace/write_flow.py` y `undo_flow.py` (`Notice`), `workspace/commands.py`, `harness/shell/conversation.py` (`/detail`, `/output`, `_detail`), `commands.py`, `completion.py`, `terminal.py` (`FoldingTerminal`), `tui.py` (bloque plegado y detalles de la caja), `blocks.py` (`DETAIL`), `harness/providers/mock.py` y `copilot_web.py` (`keeps_conversation`), `harness/core/contracts.py`, `harness/storage/repositories.py`.
- **Código nuevo:** `harness/shell/output.py`, migración `017_output_style.sql`.
- **Migración 017:** sigue a la 016 de `workspace-search`, ya en `develop` (`6d6501e`, juntado en esta rama). Este PR entra primero con la 017; los PR #63 y #61 pasan a 018 y 019 (decisión del coordinador, revisión de #62).
- **Dependencias:** ninguna nueva.

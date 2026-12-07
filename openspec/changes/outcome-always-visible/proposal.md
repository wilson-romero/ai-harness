# Proposal

## Why

Una revisión independiente encontró que, en la pantalla completa (`main.py chat`), **lo que pasó con una aprobación no se ve**. Medido el 2026-12-02 en macOS con Pilot y el Mock, sobre `develop` = `5e3a807`, tras aprobar `/run python mark.py pantalla` a 80x24:

- con `ok`, `start_failed` (el sistema no arranca el programa) y una excepción tras pedir el arranque (`uncertain`), el bloque de la caja termina igual: `… 7 more lines · enter/click to expand`. Solo `ok` se distingue, por el bloque de su salida;
- `start_failed` e `uncertain` se ven **idénticos**: el aviso «the command may or may not have run … check the folder» queda plegado;
- dentro del pliegue, `run: approved; running …` se dice **antes** de arrancar: quien lo despliega lee «running» y debajo la negativa;
- con una salida de 400 líneas, la salida plegada llena el panel y la línea `ran: …` queda fuera de la vista.

La causa: `run_flow.outcome_line` da `ran:`, `not run:`, `uncertain:` y `refused: … nothing was run`; `blocks.category` los clasifica como `NOTICE` (no están en `_ALERT_WORDS`) y se juntan al bloque del aviso de la caja, que llega plegado cuando el panel tiene menos filas que la caja más su margen (`preview_lines` = alto del panel − 7, mínimo 8): siempre a 80x24; a 100x40 llegaba entero. Pasa con cada `/run` y cada orden del modelo (`run_step.py:249`). Por lectura del código, lo mismo con las escrituras (`written:`, `refused: … nothing was written`, `uncertain: … check the file`), `/undo`, `/remember` y el final de un plan.

Los 26 tests de pantalla de `test_outcome_screen.py` (los que había al medir), ejecutados sobre `5e3a807`, fallan los 26 (tasks 1.1). Medido con su ayudante cambiado para anotar en lugar de fallar: de 82 resultados, **44 no estaban en el panel** (80x24: 22 de 28; 100x30: 16 de 26; 120x40: 4 de 26; 60x18: 2 de 2); los otros 38, sin su estado.

Riesgo para la persona: creer que algo corrió y no dio salida cuando no corrió, o no enterarse nunca de que un resultado es incierto.

## What Changes

- **Un `Outcome` (D1):** cada línea que dice qué pasó con una aprobación (orden, fichero nuevo, edición, `/undo`, `/remember`, plan, envío no aprobado, paso de una Skill) es un `Outcome`: los mismos caracteres, y su estado `done`, `not_done` o `uncertain`. Una orden parada por su plazo o Ctrl+C es `uncertain` y su línea añade `it may have done only part of its work: check the folder`.
- **Un bloque propio en la pantalla completa (D2):** empieza con las palabras de su estado sobre su color y lleva una barra del mismo color; nunca se pliega ni se junta con la caja; la pantalla baja hasta él. Un turno con un resultado no hecho o incierto no se pliega solo.
- **La salida de una orden va antes de su resultado (D3):** `ran: …; its output is above (foreign text)` en lugar de `…; its output follows (foreign text)`, en la pantalla completa y en el modo plano.
- **`starting`, no `running` (D4):** `run: approved; starting …` y `plan: … approved; starting N step(s)`.
- **Runbook:** `docs/runbook/workspace-tools.md`, «Ejecutar una orden» y una sección nueva «El resultado de cada aprobación».

**No entra:**
- lo que se ejecuta, se escribe, se envía o se registra: ninguna fila de auditoría, ningún byte escrito y ningún texto enviado cambia (comparación antes/después en tasks 3.3);
- la caja de aprobación, su regla de «cada fila vista antes de Approve», el retardo de armado y el resto de líneas del harness;
- una línea `sent` tras un envío aprobado: su resultado es la respuesta o un `error:`/`interrupted:` que ya se veían enteros;
- el modo plano, salvo el orden de `/run` (D3) y `starting` (D4), que tenían allí la misma ambigüedad.

## Capabilities

### New Capabilities

Ninguna.

### Modified Capabilities

- `interactive-shell`: requisitos añadidos (delta `ADDED`): el resultado de cada aprobación a la vista, la salida antes del resultado, ningún texto ajeno pasa por un resultado, el turno con un resultado no hecho no se pliega solo, el modo plano dice lo mismo. `interactive-shell` no está en `openspec/specs/` (`ls openspec/specs/`: `llm-provider`, `memory-maintenance`, `memory-search`, `memory-vault`, `project-context`, `request-recovery`, `secret-redaction`, `session-management`); vive en los changes `interactive-shell`, `collapsible-blocks`, `approval-buttons`, `command-completion` y `tui-spacing`. `grep -rn "its output follows\|approved; running" openspec/specs` no encuentra nada: ningún requisito vigente cita los textos que cambian.

## Corte, riesgo, SEC y plataformas

- **Corte:** **9 · Interfaz conversacional** (`docs/plan/2026-11-24-ai-harness-cortes.md`), tras `collapsible-blocks` y `tui-spacing`; toca la salida de **13 · Ejecución de código aprobada** (`code-run`) solo en el orden y en dos palabras.
- **Riesgo:** **N1**. No cambia qué se aprueba ni qué se hace; cambia lo que la persona ve de lo que pasó.
- **SEC:** **SEC-07** (tras un timeout o un error posterior al envío o a la escritura el estado es `uncertain`: ahora se ve como tal, con qué mirar) y **SEC-03** (un texto del modelo, un resultado de herramienta o una salida no puede pasar por un resultado del harness).
- **Plataformas:** se demuestra en **macOS**. Es el mismo código en Windows (sin ramas por plataforma); una ejecución en Windows es una confirmación opcional.

## Impact

- **Código:** `harness/outcome.py` (nuevo), `harness/shell/{tui,blocks,palette,terminal,conversation}.py`, `harness/workspace/{run_flow,run_step,write_flow,undo_flow}.py`, `harness/remember_flow.py`, `harness/mcp/{plan_flow,loop_flow}.py`.
- **Tests:** `tests/outcome_support.py`, `tests/unit/test_outcome_screen.py`, `tests/unit/test_outcome_imitation.py`, `tests/unit/test_outcome_lines.py` (nuevos); tres textos imitados al día (`approved; starting`).
- **Docs:** `docs/runbook/workspace-tools.md`.

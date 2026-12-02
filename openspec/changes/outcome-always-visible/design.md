# Design

## Context

Premisas medidas el 2026-12-02 en macOS (Python 3.14.8, Textual 8.2.8), rama `bugfix/outcome-always-visible` desde `origin/develop` = `5e3a807`:

| Premisa | Medida |
|---|---|
| Las aprobaciones del código | Todos los que llaman a `approvals.decide`: `write_flow.ask` (lo usan `run_flow` para `/run` y las órdenes del modelo, `write_flow` para ficheros nuevos y ediciones, `undo_flow` para `/undo` y `remember_flow` para `/remember`), `plan_flow` (un plan de `/plan` o del bucle), `loop_flow.consent` (el envío de `/agent`) y `skills/engine.py` (el paso de una Skill). `grep -rn "decide(" harness` |
| Cómo llega una línea del harness a la pantalla completa | `Conversation._say` → `harness_rows` → `TuiTerminal.show_rows` → `HarnessApp._add_rows`: la categoría sale de las primeras palabras (`blocks.category`), y una línea de la misma categoría que el bloque anterior se junta con él (`last.add_rows`) |
| Las líneas de resultado | `run_flow.outcome_line` (`ran:`, `not run:`, `uncertain:`, `refused:`), `write_flow.outcome_line` (`written:`, `not written:`, `uncertain:`, `refused:`), `undo_flow.outcome_line` (`undone:`, `not undone:` …), `remember_flow.outcome_line` (`remembered:`, `not remembered:` …); todas son `NOTICE` porque `_ALERT_WORDS` no tiene esas palabras |
| El bloque de la caja tras decidir | `show_approval_header` pone la cabecera y los detalles de la caja como `NOTICE`; a 80x24, con `preview_lines` = alto del panel − 7, llega plegado (`… 7 more lines · enter/click to expand`) y el resultado queda dentro |
| Lo que se veía | Pantalla a 80x24 tras aprobar `/run python mark.py pantalla` (guion `probe` del scratchpad sobre `5e3a807`): con `ok`, `start_failed` y una excepción tras pedir el arranque, el bloque de la caja termina igual en `… 7 more lines · enter/click to expand`; solo `ok` muestra además el bloque de su salida. Con 400 líneas de salida, la salida plegada ocupa el panel y la línea `ran:` no se ve |
| El orden de `/run` | `ran: …; its output follows (foreign text)` y después la salida, en el modo plano y en la pantalla completa |
| Antes de arrancar | `run: approved; running …` (`run_flow.py:607`) y `plan: … approved; running N step(s)` (`plan_flow.py:418`), dichos antes del arranque |
| Cómo se distingue el texto ajeno | En un bloque con marco y título del harness (`ForeignBlock`); sus estilos (`tui.STYLES`) nunca tienen fondo; el único estilo con fondo es `CHROME`, del harness (`test_no_style_foreign_text_can_get_has_the_chrome_background`) |

## Goals / Non-Goals

**Goals:** que lo que pasó con cada aprobación se vea entero en cuanto se dice, en todos los tamaños, con su estado; que no-hecho e incierto se vean como alerta; que nada ajeno pueda imitarlo; que una salida larga no lo tape; un solo mecanismo para todas las aprobaciones.

**Non-Goals:** cambiar lo que se ejecuta, se escribe, se envía o se registra; cambiar la caja de aprobación, su regla de «cada fila vista antes de Approve» o el retardo de armado; un resultado `sent` nuevo tras cada envío (el envío aprobado lo dice la respuesta, o un `error:` / `interrupted:` que ya se veían enteros).

## Decisions

### D1. Un `Outcome`: la línea dice qué pasó y en qué estado

**Qué.** `harness/outcome.py` define `Outcome`, una subclase de `str` con `state` ∈ {`done`, `not_done`, `uncertain`}. Cada función que dice el resultado de una aprobación devuelve un `Outcome` con los mismos caracteres que antes: `run_flow.outcome_line`, `write_flow.outcome_line`, `undo_flow.outcome_line`, `remember_flow.outcome_line`, `plan_flow.report_line` (nuevo, sale de `show_report`) y las líneas de plan no aprobado, el envío no aprobado de `loop_flow`, el paso no hecho de un plan de escrituras, la fila de plan sin cerrar (`finish_plan`) y el final de una Skill (`Conversation._skill_report`). El estado sale del estado del flujo (`of_status`): `applied`/`completed` hecho, `uncertain` incierto, lo demás no hecho. Dos excepciones de `/run`: una orden parada por su plazo o por Ctrl+C, o que puede haber dejado algo corriendo, es incierta y su línea añade `it may have done only part of its work: check the folder`; un `exit N` distinto de 0 es hecho (corrió).

**Por qué.** El estado lo conoce el flujo, no las palabras de la línea. Como `str`, el `Outcome` pasa sin cambios por todos los `say` (`Asker.say`, `PlanView.say`, `print` de los subcomandos): ninguna firma cambia y el modo plano imprime lo mismo.

**Alternativas consideradas y rechazadas.** *Añadir `ran:`, `refused:`, `not run:`, `uncertain:`, `written:` … a `_ALERT_WORDS`*: una lista que hay que acordarse de ampliar con cada aprobación nueva, que no distingue hecho de no hecho (`ran:` no es una alerta) y que clasificaría cualquier línea del harness que empiece así. *Un método `outcome()` nuevo en cada vista (`Asker`, `PlanView`, `_PlanScreen`, la vista de la CLI)*: cambia cinco interfaces y sus dobles de test para decir lo mismo que una cadena. *Un estilo de fila nuevo puesto por el núcleo*: el modo de línea con estilos tendría que conocerlo, y un estilo no dice «este bloque es uno aparte».

**Impacto.** Spec `interactive-shell`: «El resultado de cada aprobación a la vista». Ningún texto de resultado cambia salvo `/run` (D3) y `starting` (D4).

### D2. La pantalla completa dibuja un `Outcome` como un bloque propio que nunca se pliega

**Qué.** `Conversation._say` manda un `Outcome` a `show_outcome(rows, state)` cuando el terminal lo tiene (`OutcomeTerminal`, protocolo `runtime_checkable` como `FoldingTerminal`); a cualquier otro, como cualquier línea. `TuiTerminal.show_outcome` lo pasa a la pantalla, que monta un `OutcomeBlock`: categoría `OUTCOME` (en `ALWAYS_WHOLE`), nunca se junta con el bloque anterior, `set_fold` no hace nada y no es seleccionable. Empieza con las palabras de su estado (`done`, `not done`, `uncertain`) sobre el color de ese estado (`$success`, `$warning`, `$error`) y lleva a la izquierda una barra del mismo color (`border-left: thick`), con el texto en `$foreground`. Al llegar, la pantalla va al final (`_follow(force=True)`). Un turno con un resultado no hecho o incierto cuenta como turno con alerta (no se pliega solo) y su línea plegada dice `not done` o `uncertain`.

**Por qué.** Un bloque propio es la única forma de que el resultado no herede el plegado del aviso de la caja. El fondo de color de las palabras del estado es, como `CHROME`, un estilo que ningún texto ajeno puede tener (`STYLES` no tiene fondos), y la barra es una forma que un bloque ajeno (marco redondo) no tiene: la forma marca y el color refuerza (tui-spacing D1).

**Alternativas consideradas y rechazadas.** *`ALERT` para no-hecho e incierto*: `ALERT` ya es entera, pero se junta por categoría y no distingue un resultado de un aviso; el hecho seguiría plegado. *Abrir el bloque de la caja al decidir*: a 80x24 la cabecera de una orden ocupa todo el panel y empuja el resultado fuera. *Poner el resultado en el título del bloque de la caja*: el título es una línea; el resultado de `/run` ocupa tres a 80 columnas.

**El primer resultado no hecho manda (revisión independiente de #87).** En un turno con varios resultados (un plan de ficheros, las vueltas de un bucle), el panel sostiene el primer resultado `uncertain` del turno o, si no hay, el primer `not done`. Mientras es el último bloque del turno, el panel sigue anclado a su final (el ancla de Textual lo mantiene a la vista en cada maquetado). En cuanto llega algo detrás y él ya está maquetado, el panel suelta el final y pone su primera línea arriba; lo que llega después no mueve el panel. Se coloca al llegar, con cada cosa del turno que llega, en su propio `Resize` y cuando crece `virtual_size` del panel: nunca con un `call_after_refresh`, que puede correr antes del maquetado. Lo suelta una línea nueva, `/new` u otra sesión, o ir al final. Los pasos de un plan de ficheros que no se pidieron, porque uno anterior lo paró, son una sola línea del harness, sin bloque de resultado por paso: siete bloques `not done` empujaban fuera de la pantalla al incierto que paró el plan.

**Impacto.** `harness/shell/tui.py`, `blocks.py`, `palette.py` (cuatro roles: `done-bar`, `not-done-bar`, `uncertain-bar`, `outcome-text`), `terminal.py`. `/copy` y `/copy all` copian las filas del bloque, sin las palabras del estado.

### D3. La salida de una orden, antes de su resultado

**Qué.** `/run` y la orden del modelo (`run_step`) muestran la salida y **después** la línea del resultado, que pasa de `…; its output follows (foreign text)` a `…; its output is above (foreign text)`.

**Por qué.** Con la línea delante, una salida de 400 líneas llega plegada y ocupa el panel, y el resultado se queda encima, fuera de la vista (medido: `long` a 80x24). Detrás, el resultado es lo último y se ve siempre. El modo plano tenía la misma ambigüedad: con 400 líneas, el `exit N` quedaba 400 líneas arriba.

**Alternativas consideradas y rechazadas.** *Dejar el orden y colocar el panel en el resultado (como una respuesta larga, reply-rendering D6)*: la línea siguiente del bucle (`plan: …`) vuelve a llevar el panel al final. *Repetir el resultado debajo de la salida*: dos líneas que dicen lo mismo, y una de ellas plegada.

**Impacto.** El texto de la línea `ran:` (runbook, «Ejecutar una orden»). Nada de lo que se registra o se envía: la vuelta siguiente del bucle se arma con el resultado, no con la pantalla.

### D4. `starting`, nunca `running`, antes de arrancar

**Qué.** `run: approved; running …` pasa a `run: approved; starting …`, y `plan: … approved; running N step(s)` a `… starting N step(s)`. Las dos siguen dentro del bloque de la caja.

**Por qué.** Se dicen antes del arranque, que puede fallar: quien despliega el bloque leía «running» y, debajo, «nothing was run». Con D2 ya no son lo último que se ve.

**Alternativas consideradas y rechazadas.** *Quitar la línea*: dice el plazo y cómo pararla mientras corre. *Moverla al bloque del resultado*: se dice antes de saber el resultado.

**Impacto.** Tres textos imitados en los tests (`test_shell_plan.py`, `test_workspace_run_loop.py`, `tests/fixtures/mcp/synthetic_server.py`), para que la imitación siga siendo la del texto real.

## Risks / Trade-offs

- [Un flujo nuevo con aprobación que olvide devolver un `Outcome`] → su resultado vuelve a juntarse con la caja. Mitigación: los tests de pantalla cubren cada llamador de `decide` de hoy; el docstring de `harness/outcome.py` dice la regla. Límite: no hay un test que obligue a un flujo futuro.
- [`_follow(force=True)` mueve el panel aunque la persona esté leyendo más arriba] → aceptado: el resultado llega justo después de una decisión suya, con la caja recién cerrada.
- [Un panel más bajo que el propio resultado] → la caja ya no se puede aprobar ahí (`NO_ROOM`); medido: a 60x18 se aprueba y el resultado se ve.
- [Un bucle sigue tras el resultado (la vuelta siguiente, la respuesta)] → el resultado sube con lo que llega después, entero y sin plegar; los tests lo miran con el proveedor retenido antes de esa vuelta.
- [El envío aprobado no tiene línea de resultado propia] → su resultado es la respuesta (bloque titulado con el proveedor) o un `error:`/`interrupted:` que ya llegaban enteros. Límite escrito, no se arregla aquí.
- [Las palabras del estado repiten la primera palabra de la línea (`uncertain  uncertain: …`)] → aceptado: la línea conserva sus caracteres en todos los modos.

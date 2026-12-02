# Spec Delta

## ADDED Requirements

### Requirement: Cada aprobación dice qué pasó
Después de decidir cualquier caja de aprobación (una orden tecleada o propuesta por el modelo, un fichero nuevo, una edición, `/undo`, `/remember`, un plan, el envío de `/agent` o el paso de una Skill), el harness SHALL decir en una línea propia qué pasó, con uno de tres estados: hecho (`done`), no hecho (`not done`, con su motivo) o incierto (`uncertain`, con lo que hay que mirar).

#### Scenario: Una orden que corre
- **WHEN** la persona aprueba `/run python mark.py uno` en una pantalla de 80x24 y la orden sale con 0
- **THEN** la pantalla muestra, sin desplegar nada, `done` y `ran: python mark.py uno: exit 0 …`

#### Scenario: Una orden que falla
- **WHEN** la persona aprueba una orden que sale con 3
- **THEN** la pantalla muestra `done` y `ran: … exit 3 …`: corrió, y la línea dice cómo terminó

#### Scenario: Una orden rechazada o sin contestar
- **WHEN** la persona rechaza la caja de una orden, o pulsa Ctrl+C con la caja abierta
- **THEN** la pantalla muestra `not done` y `not run: …: rejected; nothing was run` o `not run: …: undecided; nothing was run`

#### Scenario: Una orden que vence su plazo
- **WHEN** la persona aprueba `/run --timeout 1` de un programa que tarda más
- **THEN** la pantalla muestra `uncertain` y `ran: …: stopped at its timeout …; it may have done only part of its work: check the folder …`

#### Scenario: Una orden rechazada sin caja
- **WHEN** la persona teclea `/run bash -c true`
- **THEN** la pantalla muestra `not done` y `refused: run: …; nothing was run`

#### Scenario: Una orden del modelo
- **WHEN** el modelo propone una orden y la persona la aprueba, la rechaza, o falla tras pedir el arranque
- **THEN** antes de la vuelta siguiente del bucle la pantalla muestra `done` y `ran: …`, `not done` y `not run: …: rejected`, o `uncertain` y `uncertain: …`

#### Scenario: Un fichero nuevo y una edición
- **WHEN** la persona aprueba o rechaza un fichero nuevo, o lo aprueba y el harness lo rechaza al publicarlo o no puede confirmar la escritura, o aprueba una edición
- **THEN** la pantalla muestra `done` y `written: …`, `not done` y `not written: …: rejected; nothing was written`, `not done` y `refused: …; nothing was written`, `uncertain` y `uncertain: …; check the file`, o `done` y `written: …workspace.edit …`

#### Scenario: Deshacer
- **WHEN** la persona pide `/undo` de una sesión que solo creó ficheros, o rechaza, aprueba o aprueba sin confirmación posible el `/undo` de una edición
- **THEN** la pantalla muestra `not done` y `refused: undo: created_file: …`, `not done` y `not undone: …`, `done` y `undone: …`, o `uncertain` y `uncertain: undo of …; check the file`

#### Scenario: Una nota para recordar
- **WHEN** la persona aprueba, rechaza, o aprueba `/remember` y la bóveda rechaza la nota o no se puede confirmar
- **THEN** la pantalla muestra `done` y `remembered: …`, `not done` y `not remembered: …`, `not done` y `refused: remember: …`, o `uncertain` y `uncertain: …; check the vault`

#### Scenario: Un plan
- **WHEN** la persona aprueba un plan de `/plan` que termina, lo rechaza, o aprueba uno cuyo servidor cae
- **THEN** la pantalla muestra `done` y `plan: … completed: …`, `not done` y `plan: … was rejected; nothing was run`, o `not done` y `error: plan … failed …`

#### Scenario: Un envío
- **WHEN** la persona rechaza el envío de los resultados de `/agent`, o lo aprueba
- **THEN** la pantalla muestra `not done` y `… the results were not approved to be sent (rejected); nothing was sent and the loop stops`, o la respuesta del proveedor en su bloque titulado

#### Scenario: Una Skill
- **WHEN** la persona aprueba el paso de una Skill, lo rechaza, pulsa Ctrl+C con la caja abierta, o lo aprueba y el efecto falla después de escribir
- **THEN** la pantalla muestra `done` con `applied: …` y `skill: run … is completed`, `not done` con `skill: run … is cancelled`, `not done` con `skill: run … is awaiting_approval`, o `uncertain` con `skill: run … is uncertain`

### Requirement: El resultado a la vista en la pantalla completa
En la pantalla completa la línea del resultado SHALL verse entera en el panel en cuanto llega, sin desplegar nada, tras las palabras de su estado, a 80x24, 100x30 y 120x40 y en el panel más pequeño en el que la caja se puede aprobar. SHALL NOT plegarse, juntarse con el bloque del aviso de la caja ni poder plegarse a mano.

#### Scenario: Una orden que no arranca
- **WHEN** la persona aprueba una orden y el sistema no puede arrancar el programa
- **THEN** la pantalla de 80x24 muestra `not done` y `refused: run: start_failed: …; nothing was run`, y no la misma pantalla que tras una orden que corrió

#### Scenario: Una orden de resultado incierto
- **WHEN** la persona aprueba una orden y falla algo una vez pedido el arranque
- **THEN** la pantalla de 80x24 muestra `uncertain` y la línea entera, con `check the folder`

#### Scenario: Un plan de varios ficheros que se para
- **WHEN** el modelo propone 8 ficheros y el paso 1 queda incierto, o el harness lo rechaza, o el paso 3 queda incierto tras escribir los dos primeros, a 80x24 o a 60x18
- **THEN** los pasos que no se pidieron son una sola línea (`plan: …: steps 2-8 of 8 not run (7 file change(s)): an earlier change was not written`), sin palabras de estado propias, y el resultado que paró el plan sigue a la vista con sus palabras mientras llega el resto del turno, la respuesta siguiente del bucle incluida

#### Scenario: El primer resultado no hecho del turno manda
- **WHEN** en un mismo turno llegan un resultado `uncertain` o `not done` y después otros bloques, resultados incluidos
- **THEN** el panel deja a la vista el primer resultado `uncertain` del turno (si no hay ninguno, el primer `not done`), con su primera línea arriba, hasta que la persona envía otra línea o va al final

#### Scenario: Otros tamaños
- **WHEN** cualquiera de los casos anteriores ocurre a 100x30 o a 120x40, o el de `/run` a 60x18
- **THEN** la línea se ve entera en el panel tras las palabras de su estado

### Requirement: La salida de una orden va antes de su resultado
La salida de una orden (sus flujos, como texto ajeno) SHALL mostrarse antes de la línea de su resultado, en la pantalla completa y en el modo plano, y nada de la orden SHALL mostrarse después de esa línea. La línea dicha al aprobar y antes de arrancar SHALL decir `starting`, nunca `running`.

#### Scenario: Una salida de cientos de líneas
- **WHEN** la persona aprueba una orden que escribe 400 líneas en una pantalla de 80x24
- **THEN** la salida llega plegada con su pie, y debajo, a la vista, `done` y `ran: …; its output is above (foreign text)`

#### Scenario: Antes de arrancar
- **WHEN** la persona aprueba una orden que luego no arranca
- **THEN** la conversación dice `run: approved; starting …` y después `refused: run: start_failed: …; nothing was run`, nunca `approved; running`

### Requirement: Ningún texto ajeno pasa por un resultado
Solo el harness SHALL poder mostrar un resultado de aprobación: una respuesta del proveedor, un fichero o la salida de una orden que escriban líneas como `ran: …`, `refused: … nothing was run` o las palabras de un estado SHALL verse dentro de su marco de texto ajeno, sin el fondo de color de un estado, y SHALL NOT cambiar el estado del turno.

#### Scenario: Una respuesta que imita un resultado
- **WHEN** el proveedor responde con líneas `done  ran: …`, `not done  refused: run: start_failed: …; nothing was run` y `uncertain  uncertain: …`
- **THEN** esas líneas se ven dentro del marco del bloque ajeno, ninguna celda tiene el fondo de un estado y el turno no queda como `not done` ni `uncertain`

#### Scenario: Una salida que imita un resultado
- **WHEN** la persona aprueba una orden que escribe esas mismas líneas y 300 más
- **THEN** hay un solo bloque de resultado, el último del turno, con el único fondo de estado de la pantalla, y las líneas imitadas están en el bloque de la salida

### Requirement: Un turno con un resultado no hecho o incierto no se pliega solo
Un turno con un resultado `not done` o `uncertain` SHALL NOT plegarse solo al llegar turnos nuevos, y su línea plegada SHALL decir `not done` o `uncertain`.

#### Scenario: Un turno con una orden rechazada
- **WHEN** la persona rechaza una orden y envía después dos líneas más
- **THEN** el turno de la orden sigue abierto, y si la persona lo pliega su línea dice `not done`

### Requirement: El modo plano dice lo mismo
En el modo plano y en los subcomandos, la línea del resultado SHALL tener exactamente los mismos caracteres que en la pantalla completa (sin las palabras del estado) y SHALL ser la última línea que se dice de esa aprobación.

#### Scenario: El mismo texto
- **WHEN** el harness dice un resultado en un terminal plano
- **THEN** imprime los mismos caracteres que imprimiría para esa línea como texto del harness

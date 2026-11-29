## MODIFIED Requirements

### Requirement: Deshacer la última escritura aplicada de la sesión

`/undo` SHALL tomar como objetivo la escritura más reciente que el agente (un mensaje normal o `/agent`, agent-by-default) aplicó en la sesión actual (las rechazadas o no aprobadas no cuentan; las de la CLI, tampoco) y SHALL devolver el fichero a los bytes exactos de su copia previa, conservando los bits de permiso actuales. Si esa escritura quedó `uncertain`, SHALL rechazarse con `last_write_uncertain`, sin pasar a una anterior.

#### Scenario: Una edición aprobada se deshace con su caja
- **WHEN** un mensaje lee y edita `src/app.py` con su caja aprobada y después la persona escribe `/undo` y aprueba su caja
- **THEN** `src/app.py` vuelve a tener el SHA-256 de antes de la edición y la fila de `workspace_undos` está `applied`

#### Scenario: Se deshace solo el último fichero escrito
- **WHEN** un plan escribe `docs/a.md` y después otro edita `src/app.py`, y la persona aprueba `/undo`
- **THEN** solo `src/app.py` cambia y `docs/a.md` sigue igual

#### Scenario: Sin escrituras en la sesión no hay nada que deshacer
- **WHEN** la persona escribe `/undo` en una sesión sin escrituras aplicadas
- **THEN** se rechaza con `nothing_to_undo`, no se abre ninguna caja y queda una fila `refused`

#### Scenario: Una última escritura incierta no se deshace
- **WHEN** la escritura más reciente de la sesión está `uncertain`
- **THEN** `/undo` se rechaza con `last_write_uncertain` y ningún fichero cambia

#### Scenario: La última escritura se recuerda al reanudar la sesión
- **WHEN** una edición se aplicó en una sesión, la conversación termina y otra conversación reanuda esa sesión
- **THEN** `/undo` en la sesión reanudada propone deshacer esa edición

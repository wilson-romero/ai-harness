## MODIFIED Requirements

### Requirement: Deshacer la última escritura aplicada de la sesión

`/undo` SHALL tomar como objetivo la escritura más reciente que el agente (un mensaje normal o `/agent`, agent-by-default) aplicó en la sesión actual y que no es la creación de un fichero (las rechazadas o no aprobadas no cuentan; las de la CLI, tampoco), y SHALL devolver el fichero a los bytes exactos de su copia previa, conservando los bits de permiso actuales. Las creaciones aplicadas más recientes que ese objetivo SHALL saltarse y nombrarse, una línea cada una (`created by the agent, not removed: <ruta>; delete it by hand if unwanted`), sin borrarlas (decisión del dueño tomada por defecto el 2026-11-29, revisión independiente de #60). Una escritura `uncertain` no SHALL saltarse: si es el objetivo, SHALL rechazarse con `last_write_uncertain`, sin pasar a una anterior.

#### Scenario: Una edición aprobada se deshace con su caja
- **WHEN** un mensaje lee y edita `src/app.py` con su caja aprobada y después la persona escribe `/undo` y aprueba su caja
- **THEN** `src/app.py` vuelve a tener el SHA-256 de antes de la edición y la fila de `workspace_undos` está `applied`

#### Scenario: Se deshace solo el último fichero escrito
- **WHEN** un plan escribe `docs/a.md` y después otro edita `src/app.py`, y la persona aprueba `/undo`
- **THEN** solo `src/app.py` cambia y `docs/a.md` sigue igual

#### Scenario: Una creación más reciente se salta y se nombra
- **WHEN** un mensaje edita `src/app.py` y después crea `docs/todo.md`, y la persona escribe `/undo` dos veces y aprueba la primera caja
- **THEN** cada `/undo` nombra `docs/todo.md` como creado y no borrado, `src/app.py` vuelve a sus bytes de antes, `docs/todo.md` sigue existiendo y el segundo `/undo` se rechaza con `nothing_to_undo`

#### Scenario: Sin escrituras en la sesión no hay nada que deshacer
- **WHEN** la persona escribe `/undo` en una sesión sin escrituras aplicadas
- **THEN** se rechaza con `nothing_to_undo`, no se abre ninguna caja y queda una fila `refused`

#### Scenario: Una última escritura incierta no se deshace
- **WHEN** la escritura más reciente de la sesión está `uncertain`
- **THEN** `/undo` se rechaza con `last_write_uncertain` y ningún fichero cambia

#### Scenario: La última escritura se recuerda al reanudar la sesión
- **WHEN** una edición se aplicó en una sesión, la conversación termina y otra conversación reanuda esa sesión
- **THEN** `/undo` en la sesión reanudada propone deshacer esa edición

### Requirement: Un fichero creado no se borra

`/undo` SHALL NOT borrar ni vaciar un fichero creado. Si todas las escrituras aplicadas de la sesión son creaciones, SHALL rechazarse con `created_file`, nombrando cada fichero creado, sin abrir la caja.

#### Scenario: Deshacer un fichero nuevo se rechaza
- **WHEN** la única escritura de la sesión creó `docs/todo.md` y la persona escribe `/undo`
- **THEN** se rechaza con `created_file`, la pantalla nombra `docs/todo.md` como creado y no borrado, el fichero sigue existiendo con sus bytes y no se abre ninguna caja

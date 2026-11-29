## Purpose

Deshacer, cuando la persona lo pide con `/undo` y aprueba el diff exacto, la última escritura que `/plan` aplicó en la carpeta de trabajo durante la sesión, un solo nivel, sin borrar ficheros y sin pisar lo que cambió después.

## ADDED Requirements

### Requirement: Deshacer la última escritura aplicada de la sesión

`/undo` SHALL tomar como objetivo la escritura más reciente que `/plan` aplicó en la sesión actual (las rechazadas o no aprobadas no cuentan; las de la CLI, tampoco) y SHALL devolver el fichero a los bytes exactos de su copia previa, conservando los bits de permiso actuales. Si esa escritura quedó `uncertain`, SHALL rechazarse con `last_write_uncertain`, sin pasar a una anterior.

#### Scenario: Una edición aprobada se deshace con su caja
- **WHEN** `/plan` lee y edita `src/app.py` con su caja aprobada y después la persona escribe `/undo` y aprueba su caja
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

### Requirement: Una caja con el diff exacto de vuelta

`/undo` SHALL mostrar antes de escribir una caja con la cabecera del harness y el diff unificado exacto del fichero actual a su copia previa, y SHALL ligar la aprobación a un hash de dominio propio que cubre la sesión, la escritura deshecha, la carpeta, la ruta, los SHA-256 de lo actual y de lo nuevo y el SHA-256 del diff mostrado. Cada línea que el deshacer añade SHALL cumplir la regla de las cadenas del plan, de modo que lo mostrado sea lo escrito.

#### Scenario: La caja muestra las líneas que vuelven y las que se van
- **WHEN** se pide `/undo` de una edición que cambió `hello` por `hola`
- **THEN** la caja dice `Undo approval requested`, una línea `-` con `hola` y una línea `+` con `hello`

#### Scenario: El hash de deshacer no es el de una escritura
- **WHEN** se calcula el hash de un deshacer y el de una escritura con los mismos bytes
- **THEN** los dos hashes son distintos

### Requirement: Nada se escribe sin aprobar

`/undo` SHALL escribir solo si la persona aprueba su caja antes de la caducidad; un rechazo, una respuesta caducada, un Ctrl+C o una terminal no interactiva SHALL dejar el fichero como estaba y una fila `not_approved`.

#### Scenario: Una caja rechazada no deshace nada
- **WHEN** la persona rechaza la caja de `/undo`
- **THEN** el fichero conserva el SHA-256 de la edición y la fila está `not_approved` con `rejected`

#### Scenario: Una caja caducada no deshace nada
- **WHEN** la persona responde con el código después de la caducidad
- **THEN** el fichero no cambia y la fila dice `expired`

### Requirement: Rechazos sin escribir nada

`/undo` SHALL rechazarse con un código de una lista cerrada, sin abrir la caja y sin escribir nada, cuando: no hay carpeta (`no_workspace`); el fichero cambió desde la escritura o no existe (`changed_since_apply`); la carpeta no es la de la escritura, se cambió o no pasa `check_root` (`other_folder`, `workspace_changed`, el código de `check_root`); la copia previa falta (`pre_image_missing`) o no corresponde a su fila (`pre_image_invalid`); o el fichero es de solo lectura (`read_only`).

#### Scenario: Un fichero cambiado después de la escritura no se toca
- **WHEN** tras la edición del harness otro programa cambia `src/app.py` y la persona escribe `/undo`
- **THEN** se rechaza con `changed_since_apply`, no se abre ninguna caja y el fichero conserva los bytes del otro programa

#### Scenario: Sin copia previa no hay deshacer
- **WHEN** la copia previa de la última escritura ya no está en el directorio de datos
- **THEN** `/undo` se rechaza con `pre_image_missing` y el fichero no cambia

#### Scenario: Una copia previa que no corresponde a su escritura se rechaza
- **WHEN** la copia previa dice otra ruta que la de la fila de la escritura
- **THEN** `/undo` se rechaza con `pre_image_invalid`

#### Scenario: En otra carpeta de trabajo no se deshace
- **WHEN** tras la edición la persona elige otra carpeta de trabajo y escribe `/undo`
- **THEN** se rechaza con `other_folder` y ningún fichero de las dos carpetas cambia

#### Scenario: Sin carpeta de trabajo no se deshace
- **WHEN** tras la edición la persona escribe `/workspace off` y después `/undo`
- **THEN** se rechaza con `no_workspace`

### Requirement: La verdad tras publicar y en una carrera

Una vez empezada la publicación, cualquier error SHALL terminar como `uncertain` y nunca decir «nothing was written»; un `/undo` aprobado que pierde la carrera con otro de la misma escritura SHALL quedar `already_undone`, con la aprobación `granted` y la escritura en su fila; un `/undo` con un plan en curso SHALL rechazarse con `workspace_busy` y su fila.

#### Scenario: La base de datos no puede cerrar las filas tras restaurar
- **WHEN** el fichero se restauró y la fila no se puede cerrar
- **THEN** la línea dice `uncertain` y no «nothing was written»

#### Scenario: Dos deshacer de la misma escritura
- **WHEN** otro `/undo` de la misma escritura se aplica mientras la caja está abierta y la persona aprueba
- **THEN** se rechaza con `already_undone`, el fichero no se escribe otra vez y la fila dice `granted`

#### Scenario: Una línea que vuelve con un tabulador
- **WHEN** la línea que el `edit` quitó tenía un tabulador
- **THEN** se escribe con el tabulador y la caja lo muestra como `<U+0009>`

### Requirement: Mismo confinamiento que las escrituras

La ruta de un deshacer SHALL pasar otra vez las reglas de la escritura (forma, nombres prohibidos, componente oculto, ficheros que Python ejecuta solo) y el camino real de las lecturas (sin enlaces, un solo enlace duro, dentro de la raíz), y SHALL publicarse con la escritura atómica de `workspace-write`, que comprueba la identidad de la carpeta y del fichero justo antes de publicar.

#### Scenario: Una carpeta cambiada por un enlace no se escribe
- **WHEN** tras la edición la carpeta `src` se sustituye por un enlace a otra carpeta con un fichero de los mismos bytes
- **THEN** `/undo` se rechaza con `link` y el fichero de la otra carpeta no cambia

#### Scenario: Una ruta prohibida no se deshace
- **WHEN** la copia previa y su fila dicen una ruta con un componente oculto
- **THEN** `/undo` se rechaza con `hidden_target` y nada se escribe

### Requirement: Un fichero creado no se borra

`/undo` de una escritura que creó un fichero SHALL rechazarse con `created_file` y un mensaje que dice que el harness no borra ficheros, sin abrir la caja, sin borrar ni vaciar el fichero.

#### Scenario: Deshacer un fichero nuevo se rechaza
- **WHEN** la última escritura de la sesión creó `docs/todo.md` y la persona escribe `/undo`
- **THEN** se rechaza con `created_file`, el fichero sigue existiendo con sus bytes y no se abre ninguna caja

### Requirement: Un solo nivel y sin rehacer

Tras un deshacer aplicado de una escritura, otro `/undo` SHALL decir `nothing_to_undo` mientras esa escritura siga siendo la última aplicada de la sesión, y nunca SHALL deshacer una escritura anterior. Un deshacer no SHALL deshacerse. La base de datos SHALL impedir dos deshacer aplicados de la misma escritura.

#### Scenario: El segundo deshacer no hace nada
- **WHEN** se aplica `/undo` y la persona escribe `/undo` otra vez
- **THEN** el segundo se rechaza con `nothing_to_undo`, no se abre ninguna caja y el fichero conserva los bytes restaurados

#### Scenario: Tras una escritura nueva se deshace la nueva
- **WHEN** tras un `/undo` aplicado `/plan` aplica otra edición y la persona aprueba `/undo`
- **THEN** se deshace la edición nueva

### Requirement: Solo la persona lo pide

`/undo` SHALL ser un comando que solo la persona teclea entero; `undo` no SHALL ser una herramienta del servidor interno `workspace`, de modo que un plan de `/plan` o de `/agent` que lo nombra se rechace con `tool_not_allowed` y ningún catálogo lo ofrezca.

#### Scenario: Un plan que pide deshacer se rechaza
- **WHEN** el modelo responde un plan con un paso `workspace.undo`
- **THEN** el plan se rechaza con `tool_not_allowed` y ningún fichero cambia

#### Scenario: Una forma corta no deshace
- **WHEN** la persona escribe `/u`
- **THEN** no se ejecuta `/undo`

### Requirement: Auditoría de un deshacer sin contenido

Cada `/undo` SHALL dejar una fila en `tool_calls` (`tool = 'undo'`, `operation = 'write'`) y una en `workspace_undos` con la sesión, la escritura deshecha, el código, la decisión, el hash de la aprobación, el HMAC de la ruta y los tamaños, y ninguna columna SHALL guardar la ruta ni texto del fichero. Un deshacer interrumpido mientras se aplica SHALL quedar `uncertain` y nunca reaplicarse.

#### Scenario: Las filas no guardan la ruta ni el texto
- **WHEN** se aplica un `/undo`
- **THEN** ningún valor de `tool_calls` ni de `workspace_undos` contiene la ruta ni una línea del fichero

#### Scenario: Un deshacer abandonado queda incierto
- **WHEN** queda una fila `applying` de un deshacer cuyo proceso ya no existe y se pide otro `/undo`
- **THEN** esa fila pasa a `uncertain` y no se reaplica

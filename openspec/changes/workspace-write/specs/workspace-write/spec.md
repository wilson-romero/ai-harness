## Purpose

Crear y editar ficheros de texto dentro de la carpeta de trabajo que la persona eligió, solo después de que ella apruebe el cambio exacto que ve, con el mismo confinamiento que las lecturas y sin guardar contenido en la base de datos.

## ADDED Requirements

### Requirement: Crear solo un fichero nuevo

`write` SHALL crear un fichero que no existe, con el texto de sus líneas unidas por LF y un salto final, y SHALL rechazarlo sin escribir nada si el nombre ya existe (`exists`), si existe con otras mayúsculas o en otra forma Unicode (`name_collision`) o si la carpeta que lo contiene no existe (`parent_missing`).

#### Scenario: Un fichero nuevo se crea con los bytes aprobados
- **WHEN** se aprueba `write` de `notes/todo.txt` con dos líneas en una carpeta `notes/` que existe
- **THEN** el fichero existe y su SHA-256 es el de las dos líneas unidas por LF con salto final

#### Scenario: Un fichero que existe no se pisa
- **WHEN** se pide `write` de `src/app.py`, que ya existe
- **THEN** se rechaza con `exists`, no se abre ninguna caja y el fichero conserva su SHA-256

#### Scenario: Un nombre que solo cambia en mayúsculas no se crea
- **WHEN** se pide `write` de `src/APP.py` y existe `src/app.py`
- **THEN** se rechaza con `name_collision`

#### Scenario: Sin carpeta de destino no se crea nada
- **WHEN** se pide `write` de `nueva/a.txt` y `nueva/` no existe
- **THEN** se rechaza con `parent_missing` y no se crea ninguna carpeta

### Requirement: Editar por texto exacto y único

`edit` SHALL sustituir el bloque de líneas **completas** `old_lines`, que tiene que aparecer exactamente una vez en el fichero visto con LF (contando bloques que se solapan), por `new_lines`, nunca una parte de una línea, y SHALL rechazarlo con `no_match` si no aparece, con `ambiguous_match` y el número si aparece más de una vez y con `no_change` si el bloque viejo está vacío, es igual al nuevo o el diff queda vacío.

#### Scenario: Una coincidencia única se sustituye
- **WHEN** se aprueba `edit` de una línea que aparece una vez en un fichero leído
- **THEN** el fichero tiene el texto nuevo en su lugar y el resto de sus bytes sin cambiar

#### Scenario: Dos coincidencias se rechazan con su número
- **WHEN** se pide `edit` de un texto que aparece dos veces
- **THEN** se rechaza con `ambiguous_match` y el detalle dice `2`

#### Scenario: Ninguna coincidencia se rechaza
- **WHEN** se pide `edit` de un texto que no está en el fichero
- **THEN** se rechaza con `no_match` y no se abre ninguna caja

#### Scenario: Una parte de una línea no coincide
- **WHEN** se pide `edit` de `check = Tr` en un fichero con la línea `password_check = True`
- **THEN** se rechaza con `no_match` y el fichero no cambia

#### Scenario: El salto final se ve en el diff
- **WHEN** un `edit` añade el salto de línea final que el fichero no tenía
- **THEN** el diff muestra la línea vieja seguida de `\ No newline at end of file` y la nueva, y la cabecera dice `final newline no -> yes`

### Requirement: Leer antes de editar

`edit` SHALL aceptarse solo para un fichero leído con éxito en la misma sesión y carpeta, y SHALL rechazarse con `not_read` si no se leyó y con `changed_since_read` si su SHA-256 o su identidad ya no son los de esa lectura. Tras una escritura aplicada, el registro SHALL guardar el fichero nuevo, de modo que se puedan encadenar ediciones sin volver a leer.

#### Scenario: Un fichero no leído no se edita
- **WHEN** un plan pide `edit` de `src/app.py` sin un `read` previo de ese fichero en la sesión
- **THEN** se rechaza con `not_read` y el fichero conserva su SHA-256

#### Scenario: Un fichero cambiado desde la lectura no se edita
- **WHEN** el fichero se leyó y otro programa lo cambió después
- **THEN** `edit` se rechaza con `changed_since_read`

#### Scenario: Una edición encadenada tras otra aplicada se acepta
- **WHEN** se aplica un `edit` y después se pide otro `edit` del mismo fichero sin leerlo otra vez
- **THEN** la segunda edición se prepara contra el contenido escrito por la primera

### Requirement: Mismo confinamiento que las lecturas

Toda ruta de `write` y `edit` SHALL pasar las mismas reglas que una lectura (forma, camino real sin enlaces ni uniones, un solo enlace duro, nombres y componentes prohibidos, UTF-8, tope de 256 KiB) y además SHALL rechazarse con `hidden_target` si algún componente empieza por punto.

#### Scenario: Una ruta que sale de la carpeta se rechaza
- **WHEN** se pide `write` de `../fuera.txt`
- **THEN** se rechaza con `dot_component` y fuera de la carpeta no aparece ningún fichero

#### Scenario: Un enlace en el camino se rechaza
- **WHEN** se pide `write` de `enlace/a.txt` y `enlace` es un enlace simbólico a otra carpeta
- **THEN** se rechaza con `link` y la carpeta de destino del enlace no cambia

#### Scenario: Un fichero con dos enlaces duros no se edita
- **WHEN** se pide `edit` de un fichero que tiene otro enlace duro
- **THEN** se rechaza con `hard_link` y los dos nombres conservan su SHA-256

#### Scenario: Un nombre de credenciales no se escribe
- **WHEN** se pide `write` de `.env` o de `deploy.pem`
- **THEN** se rechaza con `denied_name`

#### Scenario: Una carpeta oculta no se escribe
- **WHEN** se pide `write` de `.github/workflows/x.yml`
- **THEN** se rechaza con `hidden_target`

### Requirement: Contenido que se puede mostrar tal cual

Cada línea nueva SHALL cumplir la regla de las cadenas del plan: sin tabuladores, `\r`, NUL, controles, caracteres de formato o bidi ni U+2028/2029 (`invisible_in_content`), en NFC (`not_nfc_content`); el texto resultante SHALL no contener una credencial de forma conocida (`credential_in_content`, nunca enmascarada) ni pasar de 256 KiB (`too_large`), y el diff mostrado SHALL no pasar de 32 KiB (`diff_too_large`, sin recortar).

#### Scenario: Un tabulador en una línea nueva se rechaza
- **WHEN** una línea de `new_lines` contiene un tabulador
- **THEN** se rechaza con `invisible_in_content` y no se abre ninguna caja

#### Scenario: Un carácter bidi en una línea nueva se rechaza
- **WHEN** una línea nueva contiene U+202E
- **THEN** se rechaza con `invisible_in_content`

#### Scenario: Un fichero con fines de línea CRLF se rechaza diciendo por qué
- **WHEN** el fichero de `--from` de `main.py workspace write` tiene fines de línea CRLF y ningún otro carácter rechazado
- **THEN** se rechaza con `invisible_in_content`, el mensaje nombra CRLF y pide guardarlo con fines LF, no se abre ninguna caja y no se escribe nada

#### Scenario: Un BOM, un CR suelto o fines mezclados se nombran por lo que son
- **WHEN** el fichero de `--from` empieza por un BOM UTF-8 y tiene fines CRLF, o acaba en un CR sin LF, o mezcla fines CRLF y LF, y no tiene ningún otro carácter rechazado
- **THEN** se rechaza con el mismo código `invisible_in_content` que antes y el mensaje dice lo que tiene (el BOM y CRLF; un CR suelto; fines mezclados con su cuenta), sin llamar CRLF a lo que no lo es

#### Scenario: Una credencial en el contenido nuevo se rechaza
- **WHEN** el contenido nuevo contiene un token sintético con la forma de una credencial conocida
- **THEN** se rechaza con `credential_in_content` y no se escribe ni se muestra enmascarado

#### Scenario: Un diff demasiado grande no se pide
- **WHEN** el diff de un cambio pasa de 32 KiB
- **THEN** se rechaza con `diff_too_large` y no se abre ninguna caja

### Requirement: Una aprobación por fichero ligada a lo mostrado

Cada `write` o `edit` SHALL abrir su propia caja con el diff unificado exacto (para `write`, el fichero entero como líneas añadidas) y SHALL escribirse solo si la persona aprueba esa caja. La aprobación SHALL ligarse a un hash de lo que se escribe y de lo mostrado; caduca y vale una sola vez. Ningún texto del modelo, de un fichero ni la regla `auto_read` SHALL aprobar una escritura.

#### Scenario: Aprobar escribe exactamente lo mostrado
- **WHEN** la persona aprueba la caja de un `edit`
- **THEN** el SHA-256 del fichero es el de los bytes nuevos que el hash de la caja cubre

#### Scenario: Rechazar no escribe nada
- **WHEN** la persona rechaza la caja
- **THEN** el fichero conserva su SHA-256 y la auditoría dice `rejected`

#### Scenario: Una respuesta después de caducar no escribe
- **WHEN** la persona aprueba después del plazo de las aprobaciones
- **THEN** no se escribe nada y la auditoría dice `expired`

#### Scenario: Ctrl+C en la caja no escribe
- **WHEN** la persona pulsa Ctrl+C con la caja abierta
- **THEN** no se escribe nada y la auditoría dice `undecided`

#### Scenario: Una escritura nunca va por regla
- **WHEN** un plan de `/plan` con un `write` de argumentos acotados llega con `HARNESS_AUTO_READ` activo
- **THEN** se abre la caja de ese fichero y no aparece la línea `running plan:`

#### Scenario: Un cambio de lo que se iba a escribir tras la caja no se aplica
- **WHEN** el contenido que se escribiría difiere del que la caja mostró
- **THEN** se rechaza con `changed_since_prepare` y el fichero conserva su SHA-256

### Requirement: Fichero cambiado mientras la caja está abierta

Al aplicar, el harness SHALL volver a confinar y a leer el destino y SHALL rechazar el cambio con `changed_since_prepare`, sin escribir nada, si su identidad o su SHA-256 ya no son los de la vista previa, o si el nombre de un `write` apareció entretanto.

#### Scenario: Otro programa escribe el fichero con la caja abierta
- **WHEN** el fichero cambia entre la vista previa y la aprobación
- **THEN** la aprobación no escribe nada y se ve `changed_since_prepare`

#### Scenario: El nombre de un write aparece con la caja abierta
- **WHEN** otro programa crea el fichero de un `write` mientras su caja está abierta
- **THEN** la aprobación no lo pisa: el fichero conserva los bytes de ese programa

### Requirement: Escritura atómica que conserva el formato

Un cambio aprobado SHALL escribirse en un temporal de la misma carpeta y publicarse de una vez (crear sin pisar nunca; editar sustituyendo), sin dejar temporales, y SHALL conservar en `edit` el fin de línea, el BOM, la ausencia de salto final y los bits de permiso. Se rechazan sin cambiar nada un fichero con fines de línea mezclados (`mixed_newlines`), uno de solo lectura (`read_only`) y una publicación que el sistema no deja hacer (`target_busy`).

#### Scenario: Un fichero CRLF sigue siendo CRLF
- **WHEN** se aprueba `edit` de un fichero con fines de línea CRLF
- **THEN** todas sus líneas siguen terminando en CRLF y solo cambia el texto sustituido

#### Scenario: El BOM se conserva
- **WHEN** se aprueba `edit` de un fichero con BOM
- **THEN** el fichero sigue empezando por el BOM

#### Scenario: No quedan temporales
- **WHEN** una escritura se aplica, o falla al publicar con `target_busy`
- **THEN** en la carpeta no queda ningún fichero temporal del harness

### Requirement: Escritura interrumpida

Una escritura aprobada cuyo resultado no se puede comprobar SHALL quedar `uncertain` y no SHALL reaplicarse sola; una que quedó a medias porque el proceso terminó SHALL marcarse `uncertain` la próxima vez que se escriba algo.

#### Scenario: Una escritura que quedó a medias se marca uncertain
- **WHEN** hay una escritura en estado `applying` cuyo proceso ya no existe
- **THEN** la siguiente escritura la marca `uncertain` y no la reaplica

### Requirement: Copia previa para deshacer

Antes de publicar un cambio, el harness SHALL guardar en el directorio de datos, en un fichero privado del dueño, el contenido anterior (o la marca de que no existía) y los SHA-256 de antes y después; la base de datos SHALL no guardar nunca ese contenido.

#### Scenario: La copia previa existe y es privada
- **WHEN** se aplica un `edit`
- **THEN** en `workspace-undo/` del directorio de datos hay un fichero con el contenido anterior, con modo 0600 donde el sistema tiene bits POSIX

### Requirement: Auditoría de una escritura sin contenido

Cada `write` o `edit` SHALL dejar una fila en `tool_calls` con `server = 'workspace'` y `operation = 'write'`, y otra en `workspace_writes` con el motivo exacto, la decisión de la persona, el hash de la aprobación, los tamaños y el HMAC de la ruta; ninguna columna SHALL guardar la ruta ni texto del fichero.

#### Scenario: La auditoría no guarda la ruta ni el texto
- **WHEN** se aplica un `write` con una línea centinela
- **THEN** ni la ruta ni la línea aparecen en ninguna columna de texto de la base de datos

### Requirement: Escrituras solo desde /plan y nunca mezcladas

Un plan con escrituras SHALL contener solo escrituras del servidor interno `workspace` (si mezcla lecturas, `mixed_plan`); una escritura de un servidor MCP SHALL seguir rechazándose (`write_not_allowed`); un argumento de tipo `lines` SHALL rechazarse en la lista MCP local; y dentro de `/agent` un plan con escrituras SHALL no escribir nada y parar el bucle.

#### Scenario: Un plan que mezcla lecturas y escrituras se rechaza
- **WHEN** un plan tiene un `read` y un `edit`
- **THEN** se rechaza con `mixed_plan` y no se ejecuta ningún paso

#### Scenario: En /agent una escritura no se aplica
- **WHEN** dentro de `/agent` el modelo propone un plan con `workspace.write`
- **THEN** no se abre ninguna caja de escritura, no se crea el fichero y el bucle se para

#### Scenario: La lista local no puede declarar el tipo lines
- **WHEN** la lista MCP local declara un argumento de tipo `lines`
- **THEN** la lista se rechaza al cargarla

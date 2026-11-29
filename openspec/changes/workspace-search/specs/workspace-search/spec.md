## Purpose

Buscar en la carpeta de trabajo que la persona eligió, sin salir de ella y sin leer lo que `read` no leería: ficheros por un patrón de su camino (`glob`) y líneas por una expresión regular (`grep`), con topes que se dicen cuando se alcanzan y un patrón que nunca bloquea la sesión.

## ADDED Requirements

### Requirement: Ficheros por patrón

`glob` SHALL devolver los ficheros regulares de la carpeta (o de `path`) cuyo camino relativo casa con el patrón (`*` y `?` dentro de un nombre, `**` para cualquier número de carpetas); sin `/`, SHALL casar con el nombre a cualquier profundidad. Cada resultado SHALL ser relativo a la carpeta de trabajo, con `/`. Un patrón absoluto, vacío o con `.`, `..` o un componente vacío SHALL rechazarse con `pattern_invalid` sin recorrer nada.

#### Scenario: Un patrón sin barra casa a cualquier profundidad
- **WHEN** se pide `glob` de `*.py` en la carpeta sintética
- **THEN** el resultado lista `src/app.py` y `src/util.py`, relativos a la carpeta y con `/`

#### Scenario: Dos asteriscos cruzan carpetas
- **WHEN** se pide `glob` de `docs/**/*.md`
- **THEN** el resultado lista los `.md` de `docs/` y de sus subcarpetas, y ningún otro

#### Scenario: Un patrón que sale de la carpeta se rechaza
- **WHEN** se pide `glob` de `../*`
- **THEN** se rechaza con `pattern_invalid` y no se recorre ninguna carpeta

### Requirement: Líneas por expresión regular

`grep` SHALL devolver cada línea que casa con el patrón (una expresión regular de Python, buscada con `search` en cada línea de la vista LF del fichero) como `ruta:número: texto`, con el número de línea que daría `read`, en los ficheros de la carpeta, de la subcarpeta `path` o del fichero `path`, y solo en los que casan con `glob` cuando se da. Un patrón que no compila SHALL rechazarse con `pattern_invalid` sin abrir ningún fichero.

#### Scenario: Una coincidencia se cita con su ruta y su línea
- **WHEN** se pide `grep` de `def greet` en la carpeta sintética
- **THEN** el resultado tiene la fila `src/app.py:N: def greet(name: str) -> str:` con el `N` de esa línea en `read`

#### Scenario: El filtro de ficheros deja fuera el resto
- **WHEN** se pide `grep` de `demo` con `glob` `*.md`
- **THEN** solo hay coincidencias de ficheros `.md`

#### Scenario: Un patrón que no compila se rechaza
- **WHEN** se pide `grep` de `def (`
- **THEN** se rechaza con `pattern_invalid`

### Requirement: Mismo confinamiento que las lecturas

`glob` y `grep` SHALL recorrer la carpeta sin seguir ningún enlace ni unión, SHALL NOT entrar en un componente prohibido (`.git`, `.ssh`, …) ni listar ni abrir un nombre prohibido (`.env`, `*.pem`, …), y SHALL aplicar a `path` la misma forma, camino real y reglas de nombre que `read`. `grep` SHALL abrir cada fichero con las mismas comprobaciones que `read` (un solo enlace duro, la misma identidad al abrir, dentro de la carpeta al resolver).

#### Scenario: Un enlace a fuera no se recorre
- **WHEN** la carpeta tiene un enlace `docs/out` a una carpeta de fuera con `secret.txt` y se pide `grep` de `outside`
- **THEN** ninguna fila nombra `docs/out` ni cita `secret.txt`, y el enlace se cuenta como saltado (`link`)

#### Scenario: Un nombre prohibido no se lista ni se abre
- **WHEN** se pide `glob` de `*` y `grep` de `PLACEHOLDER`, que solo está en `.env`
- **THEN** ninguna fila nombra `.env` ni nada bajo `.git/`, y `grep` no tiene coincidencias

#### Scenario: Una ruta fuera de la carpeta se rechaza
- **WHEN** se pide `grep` con `path` `..`
- **THEN** se rechaza con el mismo código que `read` daría a esa ruta

### Requirement: Lo que read rechaza se salta y se cuenta

`grep` SHALL saltar sin citar ninguna línea cada fichero que `read` rechazaría (`credential_in_file`, `binary`, `too_large`, `hard_link`, `not_regular`, un fichero que cambió al abrirlo) y SHALL decir cuántos saltó por cada código. Cada línea citada SHALL pasar por la misma conversión a visible, redacción y corte que una línea de `read`.

#### Scenario: Un fichero con credencial se salta
- **WHEN** se pide `grep` de `AWS_KEY`, que solo está en `config/settings.py`, con una credencial de forma conocida
- **THEN** no hay coincidencias, la línea del harness dice `1 credential_in_file` y ninguna fila cita el fichero

#### Scenario: Un binario y un fichero no UTF-8 se saltan
- **WHEN** se pide `grep` de `.` en la carpeta sintética
- **THEN** ninguna fila cita `image.bin`, `latin1.txt` ni `big.txt`, y la línea del harness cuenta `binary` y `too_large`

#### Scenario: Una línea hostil se ve y no actúa
- **WHEN** `grep` cita una línea de `hostile.txt` con una secuencia de escape
- **THEN** la fila va tras `| ` y la secuencia se ve como `<U+001B>`

### Requirement: Topes y orden determinista

Cada llamada SHALL tener topes fijos: 5 000 entradas recorridas, 200 ficheros en `glob`, 2 000 ficheros y 8 MiB leídos en `grep`, 100 coincidencias, cada línea cortada a 300 caracteres con una marca, 16 KiB de salida y 5 s. Al alcanzar uno, la llamada SHALL terminar con lo encontrado hasta ahí y una nota que dice qué tope se alcanzó y cuántos resultados más se vieron sin mostrarse. El orden SHALL ser el del recorrido por nombre, el mismo en cada llamada y en cada plataforma.

#### Scenario: Más resultados que el tope
- **WHEN** una carpeta tiene 250 ficheros `.txt` y se pide `glob` de `*.txt`
- **THEN** se muestran 200 y la nota dice `50 more`

#### Scenario: Más coincidencias que el tope
- **WHEN** un fichero tiene 150 líneas que casan y se pide `grep`
- **THEN** se muestran 100 y la nota dice `50 more`

#### Scenario: Una línea larga se corta con su marca
- **WHEN** casa una línea de 1 000 caracteres
- **THEN** la fila tiene los 300 primeros y la marca `[line cut at 300 characters]`

#### Scenario: El recorrido se para en su tope
- **WHEN** la carpeta tiene más de 5 000 entradas
- **THEN** la nota dice que el recorrido se paró en 5 000 entradas y sugiere `path`

#### Scenario: Dos llamadas dan el mismo orden
- **WHEN** se pide dos veces el mismo `grep`
- **THEN** las dos respuestas son iguales byte a byte

### Requirement: Un patrón lento no bloquea la sesión

La expresión regular SHALL buscarse fuera del proceso del harness, en un proceso que solo recibe las líneas ya leídas bajo las reglas y devuelve números de línea. Si un fichero tarda más de 1 s, ese proceso SHALL terminarse y la llamada SHALL rechazarse con `pattern_too_slow`, sin citar ninguna línea; si el proceso no arranca o muere, con `search_failed`. La sesión SHALL seguir respondiendo mientras tanto.

#### Scenario: Un patrón con retroceso catastrófico se corta
- **WHEN** se pide `grep` de `(a+)+$` sobre un fichero con una línea de 40 «a» y un «!»
- **THEN** la llamada se rechaza con `pattern_too_slow` en menos de 3 s y el proceso que buscaba ya no existe

#### Scenario: Sin grupos también se corta
- **WHEN** se pide `grep` de `\w*\w*\w*\w*\w*\w*b` sobre una línea de 200 «a»
- **THEN** la llamada se rechaza con `pattern_too_slow`

### Requirement: Búsqueda en el plan y en el bucle como las lecturas

Con una carpeta elegida, `glob` y `grep` SHALL estar en el catálogo de `/plan` y de `/agent` con una descripción fija y corta, sin la ruta de la carpeta, y SHALL ejecutarse por regla, sin caja, como `read` y `list`. En `/agent` lo que devuelven SHALL enviarse con el modelo de envío de la carpeta; con `/workspace send off` SHALL NOT enviarse nada de un paso de la carpeta, tampoco un rechazo.

#### Scenario: Grep en un plan corre sin caja
- **WHEN** el modelo propone en `/plan` un plan con un `grep` de `def greet`
- **THEN** se ejecuta por regla, se ve la coincidencia tras `| ` y queda una fila `completed` del servidor `workspace` con herramienta `grep`

#### Scenario: El bucle envía lo que encontró
- **WHEN** `/agent` ejecuta un `glob` y un `grep` en la vuelta 1 con un proveedor que no es sintético
- **THEN** el texto de la vuelta 2 lleva sus resultados y no se pide ninguna caja

#### Scenario: Con el envío apagado no sale nada
- **WHEN** con `/workspace send off` el modelo propone un `grep`, que casa, o un `grep` con `pattern_invalid`
- **THEN** el proveedor no recibe ninguna vuelta más y el bucle se para con `send_not_approved`

### Requirement: Auditoría de una búsqueda sin contenido

Cada llamada de `glob` o `grep` SHALL dejar una fila en `tool_calls` y otra en `workspace_events` con su código, y SHALL NOT guardar la ruta, el patrón ni texto de ningún fichero fuera de un HMAC. Un `pattern_invalid` SHALL auditarse como un argumento inválido (`denied`, `argument_invalid`).

#### Scenario: Un patrón inválido es un argumento denegado
- **WHEN** un plan pide `grep` de `def (`
- **THEN** la fila de `tool_calls` dice `denied` y `argument_invalid`, y la de `workspace_events`, `pattern_invalid`

#### Scenario: La auditoría no guarda el patrón ni lo encontrado
- **WHEN** se ejecuta un `grep` de una cadena centinela que casa
- **THEN** ni la base de datos ni el directorio de datos contienen la cadena, el patrón ni la ruta

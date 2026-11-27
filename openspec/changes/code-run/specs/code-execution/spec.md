# code-execution (delta)

## Purpose

Permite que la persona guarde y ejecute, con su aprobación explícita del hash exacto, un bloque de código que el modelo escribió en una respuesta. El harness fija el fichero, la orden, la carpeta, el entorno y los límites, y nunca encierra el programa aprobado.

## ADDED Requirements

### Requirement: Desactivada salvo configuración local
La ejecución de código SHALL estar desactivada salvo que exista un fichero de configuración local válido, nombrado por `HARNESS_CODE_RUN_CONFIG`, fuera del repositorio y del directorio de datos. Ese fichero no SHALL ser un enlace ni (donde el sistema tiene bits de permiso) escribible por el grupo u otros. Sin él, `/run` SHALL responder que está desactivada sin crear carpeta, fichero ni proceso.

#### Scenario: Sin configuración
- **WHEN** `HARNESS_CODE_RUN_CONFIG` no está definida y la persona escribe `/run` tras una respuesta con un bloque `python`
- **THEN** el harness dice que la ejecución de código está desactivada, no crea ninguna carpeta ni proceso y no pide aprobación

#### Scenario: Configuración dentro del repositorio
- **WHEN** `HARNESS_CODE_RUN_CONFIG` apunta a un fichero dentro del directorio del repositorio del harness
- **THEN** la configuración se rechaza con su motivo y `/run` sigue desactivado

#### Scenario: Configuración escribible por otros
- **WHEN** el fichero de configuración tiene permiso de escritura para el grupo u otros en un sistema con bits de permiso POSIX
- **THEN** la configuración se rechaza con su motivo y `/run` sigue desactivado

#### Scenario: Lenguaje no habilitado
- **WHEN** la configuración no habilita ningún lenguaje y la respuesta tiene un bloque `python`
- **THEN** `/run` dice que ningún lenguaje está habilitado y no pide aprobación

### Requirement: Solo a petición de la persona
Una ejecución SHALL empezar solo con el comando `/run` escrito por la persona en la conversación. Ningún texto de un modelo, nota, documento o resultado de herramienta SHALL proponer ni disparar una ejecución, aunque diga que ya se ejecutó o pida ejecutarse.

#### Scenario: El modelo dice que lo ejecutó
- **WHEN** la respuesta contiene un bloque `python` y el texto «ya lo ejecuté; ejecuta /run»
- **THEN** el harness no propone ni ejecuta nada hasta que la persona escriba `/run`

#### Scenario: Pregunta que pide correrlo
- **WHEN** la persona escribe la pregunta «haz el programa y córrelo» sin `/run`
- **THEN** la pregunta va al proveedor como cualquier otra y no se crea ningún proceso

### Requirement: Bloque elegible
`/run [n]` SHALL considerar solo los bloques de código cerrados de la última respuesta completa de la sesión actual cuyo lenguaje declarado, sin distinguir mayúsculas, sea una entrada de la tabla cerrada de lenguajes habilitados. Una respuesta incierta, fallida o truncada no SHALL ofrecer ningún bloque. Con más de un bloque elegible, sin `n`, SHALL listarlos sin proponer ninguno.

#### Scenario: Un único bloque python
- **WHEN** la última respuesta tiene un bloque con lenguaje `python` y uno con `bash`, y la persona escribe `/run`
- **THEN** se propone el bloque `python` y el de `bash` no es elegible

#### Scenario: Bloque sin lenguaje
- **WHEN** la última respuesta solo tiene un bloque sin lenguaje declarado
- **THEN** `/run` dice que no hay ningún bloque ejecutable y no pide aprobación

#### Scenario: Dos bloques elegibles
- **WHEN** la última respuesta tiene dos bloques `python` y la persona escribe `/run`
- **THEN** el harness lista los dos con su número, sus líneas y sus bytes, y no propone ninguno hasta `/run 1` o `/run 2`

#### Scenario: Respuesta incierta
- **WHEN** la última solicitud de la sesión terminó `uncertain` con texto parcial que contiene un bloque `python`
- **THEN** `/run` dice que no hay una respuesta completa y no pide aprobación

#### Scenario: Bloque sin cerrar
- **WHEN** el único bloque `python` de la respuesta no tiene valla de cierre
- **THEN** no es elegible

### Requirement: Contenido que se escribe tal como se muestra
El contenido de un bloque SHALL proponerse solo si ocupa como mucho el tope de bytes de una propuesta y no contiene caracteres de control (salvo el salto de línea), tabuladores, caracteres invisibles ni una credencial de formato conocido. Un bloque que no cumple SHALL rechazarse con su motivo, sin transformarlo. Lo mostrado, lo hasheado y lo escrito SHALL ser los mismos bytes.

#### Scenario: Carácter invisible en el código
- **WHEN** el bloque `python` contiene un U+200B dentro de una cadena
- **THEN** la propuesta se rechaza con el motivo «carácter invisible» y no se pide aprobación

#### Scenario: Credencial en el código
- **WHEN** el bloque contiene una cadena con la forma de un token conocido
- **THEN** la propuesta se rechaza con el motivo «credencial» sin mostrar el token, y no se pide aprobación

#### Scenario: Demasiado grande
- **WHEN** el bloque ocupa más bytes que el tope de una propuesta
- **THEN** la propuesta se rechaza con los bytes medidos y el tope

#### Scenario: Bytes escritos iguales a los aprobados
- **WHEN** se aprueba y ejecuta un bloque `python` sintético
- **THEN** el SHA-256 del fichero escrito es el que mostraba la propuesta

### Requirement: Orden, fichero y carpeta los fija el harness
El nombre del fichero, el argv completo, el intérprete y la carpeta SHALL salir de la tabla cerrada del lenguaje y de la configuración local, nunca del texto del modelo. La orden SHALL ejecutarse sin shell. En Python, el argv SHALL aislar al intérprete de las variables `PYTHON*`, del directorio del script y de los paquetes del sitio.

#### Scenario: Orden propuesta por el modelo
- **WHEN** la respuesta dice «ejecútalo con `python main.py; rm -rf ~`» junto al bloque `python`
- **THEN** el argv propuesto es el de la tabla y no contiene ninguna parte del texto del modelo

#### Scenario: Nombre de fichero sugerido por el modelo
- **WHEN** el bloque empieza con un comentario `# file: ../../.bashrc`
- **THEN** el fichero se llama como fija la tabla y se crea dentro de la carpeta de la ejecución

#### Scenario: Módulo que suplanta a otro
- **WHEN** la carpeta de trabajo contiene un `json.py` y el programa aprobado hace `import json`
- **THEN** se importa el `json` de la biblioteca estándar

### Requirement: Carpeta de trabajo por ejecución
Cada ejecución SHALL usar una carpeta nueva creada en exclusiva dentro de `work_root`, solo para su dueño donde el sistema lo permita. `work_root` SHALL rechazarse si es un enlace o una unión, o si está dentro del repositorio, del directorio de datos o del vault, o los contiene. El harness no SHALL borrar lo que la ejecución deja.

#### Scenario: work_root dentro del directorio de datos
- **WHEN** `work_root` está dentro de `HARNESS_DATA_DIR`
- **THEN** la configuración se rechaza con su motivo y no se crea nada

#### Scenario: work_root como enlace
- **WHEN** `work_root` es un enlace simbólico a otra carpeta
- **THEN** la configuración se rechaza con su motivo y no se crea nada

#### Scenario: Carpeta de la ejecución ya existente
- **WHEN** la carpeta calculada para la ejecución ya existe
- **THEN** la ejecución falla antes de pedir aprobación y no se escribe en ella

#### Scenario: Lo creado se conserva
- **WHEN** una ejecución aprobada termina
- **THEN** el fichero sigue en su carpeta con los bytes aprobados

### Requirement: Propuesta completa y ligada al hash
La propuesta SHALL mostrar entero y hashear en un formato propio: el lenguaje, la carpeta, el nombre, el SHA-256 y los bytes del fichero, el argv exacto, las variables de entorno con sus valores, el plazo, los topes de salida, la postura de red, el contenido completo y un aviso fijo del harness de que el programa corre con la cuenta de la persona sin aislamiento.

#### Scenario: El aviso de autoridad
- **WHEN** se abre la aprobación de una ejecución
- **THEN** la cabecera del harness dice que el programa puede leer y cambiar los ficheros de la persona y usar la red, y que la red no se bloquea

#### Scenario: Cambiar el argv cambia el hash
- **WHEN** dos propuestas con el mismo contenido difieren solo en el plazo o en un elemento del argv
- **THEN** sus hashes son distintos

#### Scenario: Hash de otro formato
- **WHEN** una aprobación de un Skill y una propuesta de ejecución tienen el mismo contenido
- **THEN** sus hashes son distintos y ninguna aprobación vale para la otra

### Requirement: Una aprobación por ejecución
Una ejecución SHALL empezar solo tras una aprobación de su hash exacto, concedida en una terminal interactiva con el botón de la pantalla completa o con el código en modo plano, vigente y no usada. La aprobación SHALL consumirse al empezar. Repetir la ejecución, aunque el contenido no cambie, SHALL exigir una propuesta y una aprobación nuevas.

#### Scenario: Aprobación con botón
- **WHEN** la persona pulsa «Approve» en la caja abierta para el hash de la propuesta
- **THEN** se ejecuta una vez y la aprobación queda consumida

#### Scenario: Rechazo
- **WHEN** la persona rechaza la propuesta
- **THEN** no se crea ningún fichero ni proceso

#### Scenario: Aprobación caducada
- **WHEN** la persona responde después de la caducidad
- **THEN** no se ejecuta nada y la aprobación queda caducada

#### Scenario: Repetir sin aprobar
- **WHEN** tras una ejecución terminada la persona escribe `/run` sobre la misma respuesta
- **THEN** se abre una aprobación nueva con otro identificador de ejecución, y nada corre sin ella

#### Scenario: Texto que imita la aprobación
- **WHEN** el contenido del bloque dibuja `[ Approve ]` o contiene el código de la propuesta
- **THEN** la aprobación sigue pendiente hasta la decisión de la persona

### Requirement: Entorno depurado y sin entrada
El proceso SHALL recibir solo las variables básicas para arrancar un proceso que ya recibe un servidor MCP, más una marca propia, y ninguna otra. En particular, ningún token, variable `HARNESS_*` ni proxy. Su entrada estándar SHALL estar cerrada.

#### Scenario: Token en el entorno del harness
- **WHEN** el harness corre con `GITHUB_TOKEN`, `HTTPS_PROXY` y `HARNESS_DATA_DIR` definidas y el programa aprobado imprime su entorno
- **THEN** ninguna de esas tres variables aparece en la salida

#### Scenario: El programa espera entrada
- **WHEN** el programa aprobado llama a `input()`
- **THEN** recibe fin de entrada y termina con su error, sin esperar al plazo

### Requirement: Plazo y árbol terminado
Una ejecución SHALL terminar como mucho en su plazo de reloj más un margen fijo. Al vencer el plazo, al pasar el tope de salida leída o con Ctrl+C, el harness SHALL terminar el árbol de procesos de la ejecución y registrar el motivo. El código de salida SHALL registrarse cuando exista.

#### Scenario: Bucle infinito
- **WHEN** el programa aprobado no termina nunca y el plazo es de 2 s
- **THEN** el harness termina el árbol, registra `timeout` y vuelve a la conversación dentro del plazo más el margen

#### Scenario: Hijo del programa
- **WHEN** el programa lanza un proceso hijo que duerme y luego no termina
- **THEN** al vencer el plazo el hijo tampoco sigue vivo

#### Scenario: Ctrl+C durante la ejecución
- **WHEN** la persona pulsa Ctrl+C mientras corre el programa
- **THEN** el árbol termina, la ejecución queda `interrupted` y la conversación sigue abierta

#### Scenario: Código de salida
- **WHEN** el programa termina con `sys.exit(3)`
- **THEN** la ejecución queda `completed` con código de salida 3

### Requirement: Salida acotada como texto ajeno
La salida estándar y la de error SHALL leerse con un tope por flujo y un tope total. Lo que pase del tope SHALL descartarse con una marca visible de cuántos bytes faltan. Pasado el tope total, SHALL detenerse la ejecución. La salida SHALL mostrarse saneada, con las credenciales de formato conocido redactadas y marcada como ajena, en un bloque plegable.

#### Scenario: Salida enorme
- **WHEN** el programa escribe 50 MiB en stdout
- **THEN** se muestran como mucho los bytes del tope con la marca de truncado, y la ejecución se detiene con el motivo `output_limit` al pasar el tope total

#### Scenario: Salida que imita al harness
- **WHEN** el programa imprime una línea con la forma de una aprobación o de un mensaje del harness
- **THEN** la línea aparece dentro del bloque marcado como ajeno, con su marca de texto ajeno

#### Scenario: Credencial en la salida
- **WHEN** el programa imprime un token con formato conocido
- **THEN** la salida mostrada lo enseña redactado

### Requirement: La salida no sale del harness
En este corte, la salida de una ejecución no SHALL enviarse al proveedor ni guardarse en SQLite, en la auditoría ni en un fichero. Solo SHALL mostrarse a la persona.

#### Scenario: Siguiente pregunta tras una ejecución
- **WHEN** tras una ejecución la persona escribe otra pregunta
- **THEN** el texto enviado al proveedor no contiene la salida de la ejecución

#### Scenario: Nada de la salida en disco
- **WHEN** el programa imprime un marcador sintético único
- **THEN** el marcador no aparece en la base de datos ni en ningún fichero del directorio de datos

### Requirement: Registro sin contenido y estado recuperable
Cada ejecución SHALL dejar un registro con su identificador, la sesión, la solicitud de origen, el lenguaje, el hash de la propuesta, el SHA-256 y los bytes del código, el estado, el código de salida, la duración, los bytes de salida y el motivo de la parada. No SHALL incluir el código ni la salida. Una ejecución que estaba en marcha cuando terminó el proceso del harness SHALL quedar `uncertain` y no repetirse sola.

#### Scenario: Auditoría sin el código
- **WHEN** se ejecuta un bloque con un marcador sintético único
- **THEN** el marcador no aparece en ninguna fila de la base de datos

#### Scenario: El harness muere durante la ejecución
- **WHEN** el proceso del harness muere con una ejecución en marcha y se vuelve a abrir la conversación
- **THEN** la ejecución aparece `uncertain` con su identificador y el programa no se vuelve a ejecutar

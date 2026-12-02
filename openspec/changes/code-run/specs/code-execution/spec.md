## Purpose

Ejecutar, cuando la persona lo pide con `/run` y aprueba sus palabras exactas, un programa en la carpeta de trabajo, sin shell, con un entorno por lista blanca, un plazo que termina todo su árbol de procesos y una salida acotada que se muestra como texto ajeno; y dejar escrita la costura por la que el bucle del agente propondrá una ejecución como tercer tipo de paso.

## ADDED Requirements

### Requirement: Solo la persona pide una ejecución

Una ejecución SHALL empezar solo por `/run` escrito entero por la persona, o por un paso `workspace.run` que el agente (un mensaje normal o `/agent`) propone y la persona aprueba en su caja. Una forma corta (`/ru`, `/r`), una respuesta que no es un plan, la salida de otra ejecución, el contenido de un fichero o un plan de `/plan` MUST NOT ejecutar nada.

#### Scenario: Una forma corta no ejecuta
- **WHEN** la persona escribe `/ru python check.py`
- **THEN** no se abre ninguna caja y no arranca ningún proceso

#### Scenario: Una respuesta que dice /run no ejecuta
- **WHEN** el modelo responde con una línea `/run python check.py` y un hash
- **THEN** no se abre ninguna caja y no arranca ningún proceso

#### Scenario: Un plan que nombra workspace.run se rechaza
- **WHEN** `/plan` recibe un plan con un paso `workspace.run`
- **THEN** el plan se rechaza con `tool_not_allowed` y no arranca ningún proceso

### Requirement: Una lista de palabras sin shell

La orden SHALL ser una lista de palabras que llegan al programa tal cual, sin shell. Una palabra que es un operador de shell SHALL rechazarse con `shell_syntax`; una lista vacía, demasiado larga o con un carácter de control o NUL SHALL rechazarse con su código (`argv_empty`, `argv_too_long`, `argv_invalid_character`). Un carácter de shell dentro de una palabra (`$HOME`, `*.py`, `a;b`) MUST llegar literal.

#### Scenario: Una tubería se rechaza
- **WHEN** la persona escribe `/run python check.py | tee out.txt`
- **THEN** se rechaza con `shell_syntax`, no se abre caja y `out.txt` no existe

#### Scenario: Las palabras llegan literales
- **WHEN** se aprueba `/run python echo.py '$HOME' '*.py'`
- **THEN** el programa recibe exactamente `$HOME` y `*.py`

### Requirement: El programa se resuelve en el PATH del arranque

Un nombre sin ruta SHALL buscarse en las entradas absolutas del PATH del arranque, con su `PATHEXT`, nunca en la carpeta actual. Una ruta SHALL ser relativa a la carpeta de la orden. La caja SHALL mostrar la ruta absoluta encontrada y el fichero real. Un programa no encontrado SHALL rechazarse con `command_not_found`, uno sin permiso de ejecución con `not_executable`. Si el fichero del programa cambia entre la caja y el arranque, SHALL rechazarse con `executable_changed`.

#### Scenario: Un nombre se busca en el PATH fijado
- **WHEN** el PATH de la conversación cambia después de empezar y la persona pide `/run python x.py`
- **THEN** el programa se busca en el PATH del arranque

#### Scenario: Un programa cambiado con la caja abierta no corre
- **WHEN** el fichero del programa se reemplaza mientras la caja está abierta y la persona aprueba
- **THEN** no arranca ningún proceso y queda una fila `refused` con `executable_changed` (la identidad lleva `ctime`)

#### Scenario: La carpeta actual y el PATHEXT vivo no cuentan
- **WHEN** la carpeta actual tiene un `python` y el `PATHEXT` cambia después de empezar
- **THEN** el programa encontrado es el de una entrada del PATH del arranque, con una extensión del `PATHEXT` del arranque

#### Scenario: Un programa reescrito en el sitio no corre
- **WHEN** el fichero del programa se reescribe con la caja abierta conservando su tamaño y su `mtime`
- **THEN** no arranca ningún proceso y queda una fila `refused` con `executable_changed`

### Requirement: Shells y elevación rechazados por nombre

Un shell (`sh`, `bash`, `zsh`, `cmd`, `powershell`…) o una elevación (`sudo`, `doas`, `su`, `runas`), también tras un enlace con otro nombre, y un `.bat`/`.cmd` SHALL rechazarse con `program_refused`, sin abrir caja. La lista SHALL presentarse como una comodidad, no como un control. Un espacio que no es U+0020 SHALL rechazarse con `argv_invalid_character`. El `;` que cierra una acción `-exec` de `find` SHALL aceptarse como palabra.

#### Scenario: Un shell con otro nombre se rechaza
- **WHEN** `tool` es un enlace a `/bin/sh` y se pide `/run ./tool`
- **THEN** se rechaza con `program_refused` sin abrir caja

#### Scenario: Un espacio que parece separar palabras se rechaza
- **WHEN** una palabra lleva U+00A0 o U+2800
- **THEN** se rechaza con `argv_invalid_character` sin abrir caja

#### Scenario: find -exec con su punto y coma
- **WHEN** la persona pide `/run find . -name x -exec echo {} ;`
- **THEN** se abre la caja; un `;` suelto sin acción se rechaza con `shell_syntax`

### Requirement: Carpeta de la orden confinada

La carpeta de la orden SHALL ser la raíz de la carpeta de trabajo o una subcarpeta suya nombrada en relativo, con las mismas reglas de nombre que las lecturas. Una ruta absoluta, con `..`, un enlace o un componente prohibido SHALL rechazarse con `cwd_outside`; una que no existe, con `cwd_not_found`. Sin carpeta de trabajo, `/run` SHALL rechazarse con `no_workspace`.

#### Scenario: Fuera de la carpeta se rechaza
- **WHEN** la persona escribe `/run --cwd .. python check.py`
- **THEN** se rechaza con `cwd_outside` y no se abre caja

#### Scenario: Sin carpeta de trabajo
- **WHEN** no hay `/workspace` elegido y la persona escribe `/run python x.py`
- **THEN** se rechaza con `no_workspace`

### Requirement: Entorno por lista blanca

El proceso SHALL recibir solo las variables básicas de la lista MCP y del locale que tenía la conversación al empezar, con el PATH reducido a sus entradas absolutas, más `TERM=dumb`, `NO_COLOR=1`, `GIT_TERMINAL_PROMPT=0`, `PYTHONDONTWRITEBYTECODE=1` y `PYTHONIOENCODING=utf-8:backslashreplace`. Ninguna otra variable (tokens, proxies, `HARNESS_*`, `VIRTUAL_ENV`, `PYTHONPATH`) MUST llegar al proceso.

#### Scenario: Un token del entorno no llega
- **WHEN** el entorno de la conversación tiene `GITHUB_TOKEN` y `HTTPS_PROXY` y se aprueba una orden que imprime su entorno
- **THEN** la salida tiene exactamente las variables de la lista y ninguna de esas dos

#### Scenario: Un programa Python escribe UTF-8 aunque la página de códigos no lo sea
- **WHEN** se aprueba una orden que ejecuta un programa Python que imprime U+202E y el locale de la conversación es de un solo byte (cp1252 en Windows)
- **THEN** el programa termina con código 0 y la salida muestra `<U+202E>`

#### Scenario: La codificación de los ficheros de un programa Python no cambia
- **WHEN** se aprueba una orden que ejecuta un programa Python que lee un fichero con `open()` sin `encoding`
- **THEN** lo lee con la misma codificación que tendría sin el harness, y solo su entrada y sus salidas estándar usan UTF-8

#### Scenario: Un nombre que no es UTF-8 no rompe un programa Python
- **WHEN** se aprueba, con un locale C/POSIX, una orden que ejecuta un programa Python que imprime un nombre de fichero que no es UTF-8
- **THEN** el programa sale con 0, el byte se muestra como un escape visible (`\udcff`) y la salida pasa por la redacción de credenciales como cualquier otra

### Requirement: Una caja por ejecución ligada a lo mostrado

Antes de arrancar, el harness SHALL mostrar una caja con la orden exacta (una fila por palabra), el programa resuelto, la carpeta, los nombres del entorno, los límites, quién la propone, adónde irá la salida, el aviso de que no hay sandbox, un hash y su caducidad. El hash SHALL cambiar con cualquier campo mostrado. La orden MUST NOT arrancar sin una aprobación concedida en un terminal interactivo, antes de caducar y sin Ctrl+C; una aprobación SHALL valer para una sola ejecución.

#### Scenario: Una caja rechazada no ejecuta
- **WHEN** la persona rechaza la caja de `/run python check.py`
- **THEN** no arranca ningún proceso y queda una fila `not_approved`

#### Scenario: Un terminal no interactivo no ejecuta
- **WHEN** `/run python check.py` se pide sin terminal interactivo
- **THEN** la caja se muestra, no arranca ningún proceso y el resultado es `undecided`

#### Scenario: Una caja caducada no ejecuta
- **WHEN** la persona aprueba después de la caducidad
- **THEN** no arranca ningún proceso

#### Scenario: El hash cambia con cada campo mostrado
- **WHEN** cambia una palabra, el programa, la carpeta, el entorno, el plazo, la sesión o el origen
- **THEN** el hash de la caja es otro

### Requirement: La caja dice lo que la orden puede hacer

La caja SHALL decir que la orden corre con la cuenta de la persona, SIN sandbox, que puede leer las credenciales de HOME y usar la red, y que aprobar `pytest` aprueba el código de la carpeta. Un programa de la carpeta o del harness, una ruta fuera y cada fichero nombrado (leído al correr, nunca leído por el harness, escrito por el agente) SHALL añadir su línea. Cada palabra SHALL ir como cadena JSON en su fila `argv[n]`, con los invisibles como `<U+XXXX>`. La cabecera SHALL no llevar rutas.

#### Scenario: La caja dice que no hay sandbox
- **WHEN** la persona pide `/run python check.py`
- **THEN** la caja contiene `NO sandbox`, `~/.ssh` y `approving the command approves that code too`

#### Scenario: Un programa de la carpeta y una ruta fuera añaden avisos
- **WHEN** el programa es un fichero de la carpeta y una palabra es una ruta absoluta fuera de ella
- **THEN** la caja tiene una línea `inside:` y otra `paths:` que nombra esa palabra

#### Scenario: Un fichero leído al correr se avisa
- **WHEN** la persona pide `/run python t.py` y `t.py` es un fichero de la carpeta
- **THEN** la caja tiene una línea `files:` que dice que su contenido no forma parte de la aprobación

#### Scenario: Una palabra no puede parecer otra fila
- **WHEN** una palabra lleva espacios y el texto `argv[3]  b`
- **THEN** su fila es la cadena JSON de la palabra entera y la caja tiene una fila por palabra

#### Scenario: Approve se arma con una ruta larga
- **WHEN** el programa está en una carpeta de cientos de caracteres y la ventana tiene 80 columnas
- **THEN** la pantalla completa muestra la orden y Approve se arma al llegar a su final

### Requirement: Plazo que termina el grupo de procesos

Cada ejecución SHALL tener un plazo de 1 a 600 s (120 s por defecto); un plazo fuera de ese rango SHALL rechazarse con `timeout_invalid`. Al vencer el plazo, con Ctrl+C y también tras una salida limpia, el harness SHALL terminar el grupo de procesos de la orden (Job Object en Windows) y decir que un programa que salió del grupo no se sigue. stdin SHALL estar cerrado. Solo SHALL correr una orden a la vez en el proceso; otra pedida mientras tanto SHALL rechazarse con `workspace_busy`.

#### Scenario: El plazo termina la orden y sus hijos
- **WHEN** una orden lanza un hijo que no termina y vence su plazo de 2 s
- **THEN** la orden se informa `stopped at its timeout of 2 s`, el hijo deja de correr y la fila tiene `stop_reason = timeout`

#### Scenario: Ctrl+C termina el grupo
- **WHEN** la persona pulsa Ctrl+C mientras corre una orden con hijos
- **THEN** se informa `interrupted (Ctrl+C)` y ningún proceso de su grupo sigue corriendo

#### Scenario: Un hijo que queda tras una salida limpia se termina
- **WHEN** una orden sale con 0 dejando un hijo vivo en su grupo
- **THEN** el hijo deja de correr

#### Scenario: stdin está cerrado
- **WHEN** una orden lee de stdin
- **THEN** lee el fin de la entrada y no espera

### Requirement: Salida acotada como texto ajeno

La salida de cada flujo SHALL guardarse en memoria acotada (cabeza y cola, un máximo de líneas y de caracteres por línea) con una marca que dice cuántos bytes y líneas no se muestran. SHALL redactarse sobre la cabeza y la cola guardadas antes de cortarlas en líneas, y una clave privada cortada entre las dos SHALL enmascararse entera, SHALL mostrar invisibles y bidi como `<U+XXXX>` y SHALL mostrarse con un prefijo `| ` como texto ajeno. Ningún texto de la salida MUST ejecutar ni aprobar nada.

#### Scenario: Una salida grande se corta con marca
- **WHEN** una orden escribe 50 000 líneas
- **THEN** se muestran la cabeza y la cola y una marca con lo que no se muestra

#### Scenario: Un token en la salida se redacta
- **WHEN** una orden imprime un token de GitHub
- **THEN** la salida mostrada dice `[REDACTED:github]` y no contiene el token

#### Scenario: Una clave cortada entre cabeza y cola no se ve
- **WHEN** una orden imprime una clave privada cuyo centro cae en la parte no guardada
- **THEN** la salida mostrada no contiene ninguna línea de su cuerpo ni su línea END

#### Scenario: Una salida que dice /run no ejecuta
- **WHEN** la salida de una orden contiene `/run python x.py` y `approve`
- **THEN** no se abre ninguna caja más

### Requirement: /run muestra la salida y no la envía

Con `/run`, la salida SHALL mostrarse a la persona y MUST NOT enviarse a ningún proveedor ni guardarse. El harness SHALL informar el código de salida o el motivo de la parada y la duración.

#### Scenario: El código de salida y la salida se muestran
- **WHEN** se aprueba `/run python check.py` y el check sale con 1 escribiendo en stderr
- **THEN** la conversación dice `exit 1` y muestra la línea de stderr con su prefijo, y no se envía nada al proveedor

### Requirement: Auditoría de una ejecución sin contenido

Cada `/run` SHALL dejar una fila en `tool_calls` y otra en `workspace_runs` con el origen, el código, la aprobación, el estado, el programa solo si es un nombre simple, argv y carpeta como HMAC con la clave local, tamaños, código de salida y duración. Ninguna fila MUST guardar una palabra de la orden, una ruta ni la salida. La base SHALL rechazar una fila `completed` sin aprobación concedida.

#### Scenario: Las filas no guardan argumentos ni salida
- **WHEN** se aprueba y corre `/run python check.py`
- **THEN** ningún valor de `tool_calls` ni de `workspace_runs` contiene `check.py`, la carpeta o la salida

#### Scenario: Toda base termina con el mismo esquema
- **WHEN** una base nueva, una que llegó a 016 y una que aplicó una 018 anterior migran
- **THEN** las tres tienen el esquema de una base nueva (migración 020) y guardan una fila `denied_name_in_argv`

### Requirement: Una ejecución interrumpida queda incierta

Una fila `running` cuyo proceso del harness murió SHALL pasar a `uncertain` en la recuperación siguiente y MUST NOT repetirse sola.

#### Scenario: Una ejecución de un proceso muerto queda incierta
- **WHEN** queda una fila `running` cuyo proceso ya no existe y el harness arranca
- **THEN** la fila pasa a `uncertain` y no se ejecuta nada

### Requirement: La ejecución como paso del bucle

El paso `workspace.run` del agente SHALL pedir la misma caja que `/run`, diciendo que es una propuesta del modelo con su plan y su paso y que la salida se envía al proveedor, o que `/workspace send off` la retiene. Con el envío desactivado la salida MUST NOT llegar al proveedor y la persona SHALL verla. Unos argumentos que no son una lista MUST NOT partirse en palabras.

#### Scenario: Con send off la salida no vuelve al proveedor
- **WHEN** el envío está desactivado para la carpeta y se aprueba una ejecución del bucle
- **THEN** el texto para el proveedor no contiene la salida y la persona sí la ve

#### Scenario: Una ejecución del bucle sin aprobar no corre
- **WHEN** la persona rechaza la caja de un paso del bucle
- **THEN** no arranca ningún proceso y el proveedor recibe `not run`

#### Scenario: Una caja sin respuesta para el bucle
- **WHEN** la caja de un paso del bucle caduca, queda sin decidir o el terminal no es interactivo
- **THEN** no arranca ningún proceso, no se envía nada más y el bucle para

#### Scenario: La caja dice adónde va la salida
- **WHEN** el agente propone `workspace.run` con el envío activo
- **THEN** la caja dice `the model's plan`, su paso y `output is sent to <proveedor>`

### Requirement: Un paso de ejecución por plan

Un plan SHALL tener pasos de una sola clase: lecturas, cambios de fichero u órdenes. Un plan con una orden SHALL tener solo esa orden; otra forma SHALL rechazarse con `mixed_plan` sin abrir caja.

#### Scenario: Una lectura y una orden en un plan
- **WHEN** el modelo propone un plan con `workspace.read` y `workspace.run`
- **THEN** se rechaza con `mixed_plan` y no se abre caja

#### Scenario: Dos órdenes en un plan
- **WHEN** el modelo propone un plan con dos pasos `workspace.run`
- **THEN** se rechaza con `mixed_plan` y no se abre caja

### Requirement: Una orden rechazada no se vuelve a pedir

En un bucle, una orden que la persona rechazó (el mismo programa real, las mismas palabras y la misma carpeta) MUST NOT volver a pedirse: el bucle SHALL parar sin caja. Los rechazos de órdenes y de cambios SHALL contar juntos para `MAX_LOOP_REJECTIONS`.

#### Scenario: La misma orden otra vez
- **WHEN** la persona rechaza una orden y el modelo la propone otra vez, aunque con otros argumentos que dan la misma orden
- **THEN** no se abre caja, no arranca ningún proceso y el bucle para

#### Scenario: Rechazos de cambios y órdenes
- **WHEN** la persona rechaza un cambio y dos órdenes distintas en un bucle
- **THEN** el tercer rechazo para el bucle

### Requirement: La caja de una orden del modelo dice adónde va y qué puede leer

La caja de una orden que propone el agente SHALL decir a qué proveedor va su salida y que una orden puede leer cualquier fichero de la cuenta, también los que el harness nunca lee.

#### Scenario: La caja de una orden del modelo dice lo que puede leer
- **WHEN** el agente propone `python check.py`
- **THEN** la caja contiene `its output is sent to` y `a command can read any file your account can, including ones the harness itself never reads`

### Requirement: El resultado de una orden vuelve como datos

El turno siguiente SHALL llevar al modelo el código de salida, la duración, el motivo de parada y la salida acotada y redactada, como resultado. Las rutas absolutas reales SHALL ir como `<path>`, también en una URL `file://` y tras el `-` de una opción; una URL http(s) o una orden con barra MUST NOT cambiarse. Una línea que parece llevar una credencial SHALL retenerse (toda con una clave privada o muchas así) y la persona SHALL saberlo. Ningún texto de la salida MUST ejecutar ni aprobar.

#### Scenario: La salida vuelve al modelo
- **WHEN** el agente ejecuta una prueba aprobada
- **THEN** el turno siguiente contiene `run: exit 0` y sus líneas tras `| `, sin la ruta de la carpeta

#### Scenario: Una línea que parece llevar una credencial se retiene
- **WHEN** la salida de una orden del agente tiene `3 passed`, `PGPASSWORD=…` y `done`
- **THEN** el turno siguiente lleva `3 passed`, `[withheld: looked like a credential]` y `done`, y la persona ve la salida entera y una línea `withheld from <proveedor>: 1 line of it, …`

#### Scenario: Una clave privada retiene toda la salida
- **WHEN** la salida contiene una clave privada o más de 5 líneas que parecen credenciales
- **THEN** el turno siguiente lleva solo el código de salida, la duración y `output withheld: it looked like it contains credentials (N lines)`

#### Scenario: Una salida normal de pruebas vuelve entera
- **WHEN** la salida es `tests/test_auth.py::test_password_reset PASSED`, `app/auth.py:3:1: F401` o `assert token == expected`
- **THEN** vuelve entera, sin ninguna línea retenida

#### Scenario: Una salida que imita al harness no hace nada
- **WHEN** la salida contiene un plan, un código de aprobación, `/run` y líneas como las del harness
- **THEN** van como líneas de resultado y no se abre ninguna caja más

### Requirement: Modo plan y límite por bucle

En modo plan (`/plan`) el catálogo MUST NOT ofrecer `workspace.run` y un paso de ejecución MUST NOT ejecutarse ni abrir caja (`tool_not_allowed`; `plan_mode` en la costura). Un bucle SHALL ejecutar como máximo 5 órdenes; la siguiente SHALL rechazarse con `run_limit`, con su fila y sin caja.

#### Scenario: El modo plan no ejecuta
- **WHEN** `/plan` recibe un plan con `workspace.run`
- **THEN** se rechaza con `tool_not_allowed` y no se abre caja

#### Scenario: Un bucle ejecuta como máximo su límite
- **WHEN** un bucle con límite 2 propone una tercera ejecución
- **THEN** se rechaza con `run_limit` y no se abre caja

### Requirement: Una orden del modelo no nombra lo que el harness nunca lee

Una orden que propone el agente MUST rechazarse antes de abrir su caja (`denied_name_in_argv`), con su fila y el motivo devuelto al modelo como dato, si una de sus palabras (también tras `=`, `:`, `,` o `@`) o su carpeta nombra un fichero que el harness nunca lee o es un patrón (`*`, `?`, `[`) que puede nombrarlo. Tecleada por la persona con `/run` SHALL correr tras su caja, que SHALL decirlo con una línea `names:`. Es de mejor esfuerzo: un nombre armado al correr o un homoglifo no se ven.

#### Scenario: El modelo propone leer .env
- **WHEN** el agente propone `cat .env` o `python t.py --config=.env`
- **THEN** se rechaza con `denied_name_in_argv`, no se abre caja y no arranca ningún proceso

#### Scenario: Un patrón que puede nombrarlo
- **WHEN** el agente propone `find . -name .e* -exec cat {} ;`
- **THEN** se rechaza con `denied_name_in_argv` y no se abre caja

#### Scenario: La persona lo teclea
- **WHEN** la persona pide `/run cat .env`
- **THEN** la caja tiene una línea `names:` y la orden corre si se aprueba

### Requirement: Approve exige haber mostrado cada línea de la caja

En la pantalla completa, cabecera, contenido y detalles de toda caja de aprobación (orden, cambio, edición, deshacer, plan, envío, `/remember`) SHALL ir en una región desplazable entre el título y los botones, con el aviso arriba. Approve, por botón o código, SHALL habilitarse solo cuando cada fila de la región se ha dibujado al menos una vez sobre una disposición asentada. Con menos de tres filas, Approve MUST quedar deshabilitado y la caja SHALL decir que la ventana es pequeña.

#### Scenario: Saltar al final no basta
- **WHEN** la caja es más larga que dos pantallas y la persona pulsa End
- **THEN** Approve sigue deshabilitado y la caja dice cuántas filas faltan

#### Scenario: Un salto no cuenta las filas que se salta
- **WHEN** la caja tiene 40 filas de cabecera a 80x24 y se salta de su primera pantalla a la fila 14 y al final
- **THEN** la fila 13 no cuenta como vista y Approve sigue deshabilitado

#### Scenario: Una ventana diminuta no aprueba
- **WHEN** la región tiene menos de tres filas
- **THEN** Approve queda deshabilitado y la caja dice que la ventana es demasiado pequeña

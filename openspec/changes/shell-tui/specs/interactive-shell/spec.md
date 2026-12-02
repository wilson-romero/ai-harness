# Spec Delta

## ADDED Requirements

### Requirement: Pantalla completa y respaldo plano
Al entrar en la conversación desde una consola, el sistema SHALL abrir la pantalla completa: la conversación con su propio desplazamiento, un panel lateral de contexto, la entrada fija abajo y un pie con los atajos. El sistema SHALL usar el texto plano cuando la persona lo pide, cuando la consola no admite la pantalla completa o cuando una variable de depuración de Textual está puesta.

#### Scenario: Consola sin indicaciones
- **WHEN** la persona ejecuta `chat` en una consola sin ninguna de esas indicaciones
- **THEN** la conversación se abre en la pantalla completa, en la pantalla alternativa de la terminal

#### Scenario: Texto plano pedido o necesario
- **WHEN** la persona ejecuta `chat --plain`, o `chat` con `NO_COLOR=1`, `TERM=dumb`, `HARNESS_PLAIN=1` o `TEXTUAL_LOG` puesta
- **THEN** la conversación muestra la cabecera de texto plano y la salida no contiene ninguna secuencia de escape

### Requirement: Un solo núcleo para los dos modos
La pantalla completa SHALL conducir la misma conversación que el texto plano: la misma sesión tomada, el mismo análisis de líneas, el mismo motor de Skills con su aprobación y la misma apertura y cierre del proveedor. La pantalla completa SHALL NOT enviar al núcleo nada que no sea una línea, una respuesta a la aprobación, una interrupción o el fin de la entrada.

#### Scenario: Un selector acaba en una línea
- **WHEN** la persona elige una sesión en el selector de sesiones
- **THEN** la conversación recibe la línea `/resume N` con el número que `/sessions` le daría, y la cambia como si se hubiera escrito

#### Scenario: Varias líneas escritas de golpe
- **WHEN** llegan varias pulsaciones de `Enter` antes de que el núcleo vuelva a esperar una línea
- **THEN** el núcleo recibe una sola línea y el proveedor una sola petición

### Requirement: Una respuesta por pregunta de la aprobación
La pantalla completa SHALL entregar al núcleo una sola respuesta por cada pregunta de la aprobación y SHALL descartar cualquier respuesta que llegue antes de que la pregunta se muestre.

#### Scenario: Dos respuestas seguidas
- **WHEN** la persona envía dos respuestas antes de que el núcleo haga la pregunta siguiente
- **THEN** el núcleo recibe la primera y la segunda se rechaza

### Requirement: Texto ajeno contenido e inerte en la pantalla completa
En la pantalla completa, el texto que viene de fuera del harness SHALL mostrarse solo dentro de un bloque con borde cuyo título pone el harness, a partir del texto ya saneado, y SHALL NOT interpretarse como marcado de la pantalla: corchetes de estilo, de enlace o de acción se muestran como caracteres, y ninguna parte del bloque ejecuta una acción ni abre nada al pulsarla. El texto ajeno SHALL NOT dibujarse fuera de su bloque, cambiar el panel lateral ni abrir la caja de aprobación.

#### Scenario: Respuesta hostil
- **WHEN** el proveedor responde con `[@click=app.quit]salir[/]`, `[link=https://example.invalid]enlace[/link]`, secuencias de escape y un texto que imita la caja de aprobación y el panel lateral
- **THEN** todo eso aparece como caracteres dentro del bloque de la respuesta, sin estilos de enlace ni acciones; pulsarlo no hace nada; el panel no cambia y no se abre ninguna caja

#### Scenario: Respuesta muy larga
- **WHEN** el proveedor responde con 1 MiB de texto
- **THEN** la pantalla muestra lo que cabe en el límite de la conversación y avisa de lo que no se muestra, en un tiempo acotado

### Requirement: Panel lateral de la sesión tomada
El panel lateral SHALL mostrar solo estado del harness de la sesión tomada en ese momento: su nombre e identificador, el proyecto, el proveedor configurado, las notas de memoria incluidas en la última pregunta de esa sesión (número y nombres, saneados), el número de peticiones de la sesión y el estado de la última. El panel SHALL actualizarse cada vez que la conversación vuelve a esperar una línea.

#### Scenario: Sesión nueva
- **WHEN** la persona pulsa `ctrl+n` o escribe `/new`
- **THEN** al volver a esperar una línea, el panel muestra la sesión nueva y ya no la anterior

### Requirement: Paleta de órdenes del harness
La paleta SHALL ofrecer solo órdenes del harness y SHALL NOT ofrecer órdenes de sistema de la librería (tema, captura de pantalla, salir sin cerrar). La paleta SHALL NOT abrirse sobre la caja de aprobación.

#### Scenario: Orden desde la paleta
- **WHEN** la persona abre la paleta con `ctrl+p`, escribe `status` y pulsa Intro
- **THEN** la conversación muestra lo mismo que con `/status`

### Requirement: Caja de aprobación en la pantalla completa
La aprobación SHALL mostrarse en una caja del harness con la cabecera del motor (destino, hash, caducidad) y el contenido propuesto en un área marcada como ajena, con su propia entrada. Las reglas de la decisión no cambian: el código son los primeros caracteres del hash de los bytes mostrados, `n` pide escribir `reject` para rechazar y cualquier otra respuesta deja la aprobación pendiente.

#### Scenario: Aprobación con el código
- **WHEN** la persona escribe en la caja los primeros 8 caracteres del hash mostrado
- **THEN** la Skill se aplica una vez y el código no aparece en el historial de la entrada ni en la conversación

#### Scenario: Rechazo sin confirmar
- **WHEN** la persona escribe `n` y después algo distinto de `reject`
- **THEN** la aprobación queda pendiente y no se aplica nada

### Requirement: Entrada de la aprobación
La entrada de la caja de aprobación SHALL NOT guardar historial, SHALL NOT aceptar un pegado y SHALL rechazar una respuesta enviada antes de un intervalo mínimo desde que la caja se abrió.

#### Scenario: Pegado en la caja
- **WHEN** la persona pega el código en la entrada de la caja
- **THEN** la entrada sigue vacía y la aprobación no se decide

#### Scenario: Código pegado con el teclado
- **WHEN** el código está en el portapapeles de la aplicación y la persona pulsa `ctrl+v` en la entrada de la caja
- **THEN** la entrada sigue vacía y la aprobación no se decide

#### Scenario: Respuesta adelantada
- **WHEN** llega una respuesta a la caja antes del intervalo mínimo
- **THEN** la caja la rechaza, sigue abierta y la aprobación no se decide

### Requirement: La propuesta entera antes del código
La caja de aprobación SHALL dejar recorrer la propuesta con el teclado sin quitar el foco a la entrada, SHALL decir cuántas líneas quedan por debajo y SHALL rechazar el código mientras el final de la propuesta no se haya mostrado; la caja SHALL decir esa regla. Rechazar SHALL NOT exigir haber llegado al final.

#### Scenario: Propuesta larga
- **WHEN** la propuesta tiene 120 líneas y la persona escribe el código sin haber bajado hasta el final
- **THEN** la caja rechaza el código, sigue abierta y dice que se lea la propuesta entera; tras bajar al final con el teclado, el mismo código se acepta

### Requirement: Salir de la pantalla completa
Salir SHALL hacerse con una tecla distinta de `ctrl+c` (`ctrl+q`), con `ctrl+d` en la entrada vacía o con `/exit`, y SHALL cerrar el proveedor, soltar la sesión y devolver la terminal a su estado (fuera de la pantalla alternativa, cursor visible), también tras un error o una señal de terminación.

#### Scenario: Salir con ctrl+q
- **WHEN** la persona pulsa `ctrl+q`
- **THEN** la conversación cierra el proveedor, suelta la sesión, la terminal vuelve a su estado y el código de salida es 0

### Requirement: Ctrl+C en la pantalla completa
En la pantalla completa, `ctrl+c` SHALL interrumpir la pregunta en curso, que queda incierta y no se reenvía, sin cerrar la pantalla; con nada en curso SHALL NOT salir; en la caja de aprobación SHALL dejar la aprobación sin decidir; mientras el proveedor abre SHALL cancelar la apertura y salir con el código 130.

#### Scenario: Ctrl+C durante una pregunta
- **WHEN** la persona pulsa `ctrl+c` mientras el proveedor trabaja
- **THEN** la petición queda incierta, el proveedor no recibe otra petición y la pantalla sigue abierta esperando una línea

#### Scenario: Ctrl+C sin nada en curso
- **WHEN** la persona pulsa `ctrl+c` sin nada en curso
- **THEN** la pantalla sigue abierta y dice cómo salir

#### Scenario: Ctrl+C mientras el proveedor abre
- **WHEN** la persona pulsa `ctrl+c` antes de que el proveedor termine de abrir
- **THEN** la conversación cierra el proveedor y sale con el código 130

### Requirement: Nada escrito queda en disco
La pantalla completa SHALL guardar lo que la persona escribe solo en memoria y SHALL NOT escribir registros, capturas de pantalla ni historial en disco. La única excepción es la copia que la persona pide ella misma (requisito «Copiar lo que se muestra»).

#### Scenario: Captura pedida
- **WHEN** algo pide a la pantalla completa una captura de pantalla
- **THEN** la pantalla la rechaza y no se escribe ningún fichero

### Requirement: Nada sale de la pantalla
La pantalla completa SHALL NOT guardar ficheros, abrir enlaces, suspenderse ni escribir en el portapapeles de la terminal por su cuenta: solo la copia que pide la persona (requisito «Copiar lo que se muestra») sale de la pantalla. Si la pantalla falla por dentro, SHALL imprimir un mensaje fijo y SHALL NOT imprimir nada del contenido mostrado ni variables del programa.

#### Scenario: Fallo interno
- **WHEN** la pantalla completa se detiene por un error interno
- **THEN** la salida de error tiene solo el mensaje fijo, sin traza ni texto de la conversación

#### Scenario: Copiar de Textual sin petición
- **WHEN** una acción de Textual (el copiar de `Input` o de la selección) pide copiar al portapapeles
- **THEN** el texto queda solo dentro de la aplicación y no se escribe nada hacia la terminal

### Requirement: Copiar lo que se muestra
Cuando la persona lo pide (`/copy`, `/copy all`, `/copy file` o una selección con el ratón), la pantalla completa SHALL copiar el texto tal como lo muestra, ya enmascarado, al portapapeles del sistema o, si no lo alcanza, a un fichero solo del propietario bajo el directorio de datos. SHALL NOT pedir aprobación, enviar nada ni detener la conversación si falla.

#### Scenario: Copiar la última respuesta
- **WHEN** la persona escribe `/copy` tras una respuesta que contenía una credencial
- **THEN** el portapapeles recibe la respuesta con la credencial enmascarada y una línea dice cuántos caracteres se copiaron

#### Scenario: Sin herramienta de portapapeles
- **WHEN** la persona escribe `/copy` y no hay ninguna herramienta de portapapeles que funcione
- **THEN** el texto queda en un fichero bajo el directorio de datos y la línea dice por qué y dónde

#### Scenario: Selección con el ratón
- **WHEN** la persona selecciona texto de la conversación con el ratón y suelta el botón
- **THEN** ese texto se copia y un aviso de una línea lo dice; un clic sin selección no copia nada

#### Scenario: Herramienta plantada en la carpeta
- **WHEN** la carpeta donde se arrancó `chat` o la de trabajo tiene un programa con el nombre de una herramienta de portapapeles (también `.cmd` o `.bat`), y el PATH tiene `.` o una entrada vacía
- **THEN** ese programa no se ejecuta, y la herramienta, si se usa, recibe solo el entorno de la lista blanca

#### Scenario: Texto plano
- **WHEN** la persona escribe `/copy` en la conversación de texto plano
- **THEN** una línea le dice que seleccione con su terminal, y no se escribe ningún fichero

### Requirement: Qué copia `/copy`
`/copy` SHALL copiar la última respuesta del modelo que se muestra antes de esa línea: el bloque más nuevo con la respuesta del proveedor mostrada entera, venga de una pregunta de chat, del bucle del agente o de `/plan`. SHALL NOT copiar las líneas del harness que la rodean (memoria, bucle, captura) ni lo que imprimió un comando posterior. Si todavía no se ha mostrado ninguna respuesta en esta pantalla, copia el bloque más nuevo que se ve.

#### Scenario: Respuesta que llegó por el bucle del agente
- **WHEN** un mensaje normal pasa por el bucle del agente (con o sin vault, con o sin pasos de herramientas, o con `/plan`), la pantalla muestra líneas del harness antes y después de la respuesta, y la persona escribe `/copy`
- **THEN** el portapapeles recibe exactamente el texto de la respuesta final del modelo, sin ninguna línea del harness

#### Scenario: Un comando imprimió después de la respuesta
- **WHEN** tras una respuesta la persona ejecuta un comando que imprime algo (`/status`, `/context`) y luego escribe `/copy`
- **THEN** el portapapeles recibe la respuesta, no lo que imprimió el comando

#### Scenario: Antes de cualquier respuesta
- **WHEN** la persona escribe `/copy` y en esta pantalla todavía no se ha mostrado ninguna respuesta
- **THEN** el portapapeles recibe el bloque más nuevo que se ve, y no se envía nada

### Requirement: Consola que no admite la pantalla completa
Si la pantalla completa no puede arrancar en la consola, la conversación SHALL seguir en texto plano tras decirlo en una línea, sin traza, y antes de haber abierto nada.

#### Scenario: El driver no arranca
- **WHEN** Textual carga pero su driver no puede manejar la consola
- **THEN** se ve una línea que lo dice y la conversación de texto plano

### Requirement: Cuelgue de la terminal
Si la terminal se cuelga (SIGHUP) con una pregunta en curso, la conversación SHALL dejar la petición `uncertain`, soltar la sesión y salir con código 0.

#### Scenario: SIGHUP durante una pregunta
- **WHEN** la terminal desaparece mientras el proveedor trabaja
- **THEN** la petición queda `uncertain`, la sesión se puede tomar de nuevo y el proceso sale con 0

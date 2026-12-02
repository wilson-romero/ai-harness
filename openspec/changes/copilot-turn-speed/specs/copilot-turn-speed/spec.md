## ADDED Requirements

### Requirement: Tiempos por fases sin texto
Cada pregunta a Copilot Web SHALL registrar la duración de cada fase, el camino, cómo terminó la respuesta y el resultado, solo con números y palabras de listas cerradas: nunca el prompt, la respuesta, la URL ni nombres. La persona SHALL verlo con `history SESSION_ID --timings` y, con `HARNESS_COPILOT_TIMINGS=on`, como un aviso de cada pregunta. Un registro que no se puede escribir no SHALL cambiar la pregunta.

#### Scenario: Cada pregunta deja sus fases
- **WHEN** el usuario hace dos preguntas a Copilot Web en una sesión
- **THEN** hay dos registros, cada uno con las fases de navegar, chat listo, asentarse, guarda, escribir, enviar, inicio y fin de la respuesta, lectura y comprobaciones finales, y ninguno contiene el texto del prompt ni de la respuesta

#### Scenario: La persona ve los tiempos de una sesión
- **WHEN** el usuario ejecuta `history SESSION_ID --timings`
- **THEN** cada solicitud muestra una línea con resultado, camino, fin, total y la duración de cada fase, y sin `--timings` esas líneas no aparecen

#### Scenario: Un registro manipulado no llega a la terminal
- **WHEN** el fichero de tiempos contiene una línea con caracteres de control, una fase desconocida, un motivo que no es de la lista, un campo de otro tipo o fuera de sus límites, o un JSON anidado sin fin
- **THEN** esa línea no se muestra y las demás sí

#### Scenario: Un fichero de tiempos roto no cambia la pregunta
- **WHEN** el fichero de tiempos no es UTF-8, no se puede escribir o es una carpeta
- **THEN** la pregunta termina `completed` con su respuesta entera

#### Scenario: Los tiempos solo los lee su dueño
- **WHEN** el harness crea la carpeta y el fichero de tiempos, o los recorta
- **THEN** la carpeta es 0700 y el fichero 0600 donde el sistema tiene esos permisos

### Requirement: Pestaña de confianza
Con la reutilización medida y encendida, una pregunta SHALL hacerse sin recargar solo si la pestaña es de confianza: la que respondió la pregunta anterior de esta sesión en esta conversación hace menos de 120 s, con su dirección en el host configurado, el chat listo, los mismos turnos que mostraba, sin respuesta en curso y con el editor vacío. Ante cualquier duda SHALL recargar. Toda guarda del camino de siempre SHALL valer también en la pestaña reutilizada.

#### Scenario: Las guardas siguen en la pestaña reutilizada
- **WHEN** el usuario pide un modo de respuesta en una pregunta hecha en la pestaña reutilizada
- **THEN** el modo se pone y se confirma antes de escribir, se envía una sola vez y la respuesta es la del prompt nuevo

#### Scenario: Una conversación sin cambios no recarga
- **WHEN** el usuario hace tres preguntas seguidas en una sesión y nadie toca la pestaña
- **THEN** la página se carga una sola vez, la segunda y la tercera pregunta no navegan ni esperan a que la página se asiente, y cada una recibe su respuesta completa

#### Scenario: La pestaña se llevó a otra dirección
- **WHEN** la persona abre un chat nuevo en la pestaña entre dos preguntas
- **THEN** la pregunta siguiente recarga la conversación de la sesión y no escribe en el chat nuevo

#### Scenario: La pestaña la usó otra sesión
- **WHEN** entre dos preguntas de la sesión A se hace una pregunta de la sesión B
- **THEN** la pregunta siguiente de A recarga su propia conversación

#### Scenario: La página cerró la sesión
- **WHEN** entre dos preguntas la pestaña pasa a pedir inicio de sesión
- **THEN** la pregunta termina en `authentication_required` sin escribir nada

#### Scenario: La conversación se borró en otro sitio
- **WHEN** entre dos preguntas la conversación se borra y la pestaña sale de ella
- **THEN** la pregunta no escribe nada y la sesión se da por perdida, como al recargar

#### Scenario: Otro dispositivo añadió un turno
- **WHEN** entre dos preguntas aparece en la pestaña un turno que el harness no envió
- **THEN** la pregunta recarga, avisa del turno de más y devuelve la respuesta a su propio prompt

#### Scenario: Demasiado tiempo sin usar
- **WHEN** la pestaña lleva más tiempo sin responder que el límite de inactividad
- **THEN** la pregunta recarga, y a 1 s por debajo del límite no recarga

#### Scenario: Tras una pregunta sin respuesta, recarga
- **WHEN** una pregunta termina `uncertain`, `failed` o cancelada
- **THEN** la pregunta siguiente de la sesión recarga

#### Scenario: Apagada por defecto
- **WHEN** la reutilización está medida y `HARNESS_COPILOT_REUSE_TAB` está vacío
- **THEN** cada pregunta recarga

### Requirement: Fin por señal positiva
Con una regla de fin rápido medida y encendida, en un modo en que se midió, una respuesta SHALL darse por terminada antes de la ventana de estabilidad solo si la señal se vio ocupada con la respuesta ya en la página, luego libre sin interrupción, y el texto no cambió en la ventana corta. Si después el texto crece o la señal vuelve a ocupada, SHALL seguir esperando y contarlo como fin temprano. Nunca SHALL devolver un texto más corto.

#### Scenario: La señal termina antes que la ventana
- **WHEN** una respuesta termina y su señal medida queda libre
- **THEN** la respuesta completa se devuelve tras la ventana corta, al menos 2,5 s antes que sin la regla

#### Scenario: Una pausa con la respuesta aún ocupada
- **WHEN** la página deja de escribir 1,5 s a mitad de la respuesta con la señal todavía ocupada
- **THEN** la respuesta se devuelve entera

#### Scenario: Una señal que parpadea
- **WHEN** durante una pausa la señal pasa a libre y vuelve a ocupada
- **THEN** la respuesta se devuelve entera

#### Scenario: Una señal que nunca aparece
- **WHEN** la página no muestra nunca la señal ocupada
- **THEN** decide la ventana de estabilidad y la respuesta se devuelve entera

#### Scenario: Una respuesta muy lenta
- **WHEN** la respuesta llega en trozos separados por 0,8 s
- **THEN** la respuesta se devuelve entera

#### Scenario: Un bloque añadido tras la señal
- **WHEN** la página añade un bloque en varios trozos después de que la señal quede libre
- **THEN** la respuesta devuelta incluye el bloque entero

#### Scenario: Una pausa libre entre dos fases
- **WHEN** a mitad de la respuesta la señal queda libre 0,7 u 0,8 s, más que la ventana corta, y luego la respuesta sigue
- **THEN** la respuesta se devuelve entera, se envió una vez y los tiempos cuentan un fin temprano

#### Scenario: Un bloque tardío tras un momento quieto
- **WHEN** 0,8 s después de que la respuesta parezca terminada llega un bloque de citas
- **THEN** la respuesta devuelta incluye el bloque y los tiempos cuentan un fin temprano

#### Scenario: El elemento de la señal se quita y se crea otro
- **WHEN** a mitad de la respuesta el botón de parar desaparece de la página y vuelve como un elemento nuevo
- **THEN** la respuesta se devuelve entera

#### Scenario: Una respuesta instantánea
- **WHEN** la respuesta aparece entera de una vez y la señal nunca se ve ocupada
- **THEN** decide la ventana de estabilidad y la respuesta se devuelve entera

#### Scenario: La señal ya estaba ocupada antes de enviar
- **WHEN** el botón de parar se ve antes de enviar, se oculta al aparecer la respuesta y no vuelve
- **THEN** decide la ventana de estabilidad y la respuesta se devuelve entera

#### Scenario: Un modo en que no se midió
- **WHEN** la regla se midió solo en `auto` y la pregunta va en `deep`
- **THEN** decide la ventana de estabilidad, y si se midió también en `deep`, la regla actúa

### Requirement: Interruptores
Cada optimización SHALL actuar solo si la sonda la midió y su interruptor (`HARNESS_COPILOT_REUSE_TAB`, `off` si está vacío; `HARNESS_COPILOT_FAST_END`, `on` si está vacío) está encendido. Sin la medida, el camino y las esperas SHALL ser los de antes de este cambio. Un valor que no sea `on` ni `off` SHALL rechazarse como error de configuración.

#### Scenario: Sin medida, como antes
- **WHEN** `ui.json` no tiene regla de fin rápido ni reutilización y los interruptores están encendidos
- **THEN** cada pregunta recarga, espera a que la página se asiente y termina por la ventana de estabilidad

#### Scenario: Cada interruptor apaga solo lo suyo
- **WHEN** las dos optimizaciones están medidas y una de las dos se apaga
- **THEN** esa vuelve a la conducta de antes y la otra sigue actuando

### Requirement: Sin ventana solo si se pide
Las preguntas SHALL hacerse con la ventana de Edge visible salvo que la persona pida lo contrario con `HARNESS_COPILOT_HEADLESS=on`. El inicio de sesión SHALL usar siempre una ventana. Sin ventana, el sandbox de Edge SHALL seguir activado. Si sin ventana la página pide iniciar sesión o no llega a ser el chat medido, la pregunta SHALL fallar con `authentication_required` o como página no lista, sin escribir nada.

#### Scenario: Por defecto, con ventana
- **WHEN** el usuario hace una pregunta sin `HARNESS_COPILOT_HEADLESS`
- **THEN** la página se carga en un Edge con ventana

#### Scenario: Sin ventana cuando se pide
- **WHEN** el usuario hace una pregunta con `HARNESS_COPILOT_HEADLESS=on`
- **THEN** la página se carga en un Edge sin ventana y la respuesta llega completa

#### Scenario: Sin ventana la página pide iniciar sesión
- **WHEN** sin ventana la página muestra una página de inicio de sesión
- **THEN** la pregunta termina en `authentication_required` y no se escribe nada

#### Scenario: Sin ventana la página es otra
- **WHEN** sin ventana la página no tiene la estructura medida
- **THEN** la pregunta falla como página no lista y no se escribe nada

#### Scenario: Iniciar sesión siempre con ventana
- **WHEN** el usuario ejecuta el inicio de sesión con `HARNESS_COPILOT_HEADLESS=on`
- **THEN** Edge se abre con ventana

### Requirement: Medida en un solo comando
El paso `speed` SHALL medir en un comando las reglas de fin rápido y las preguntas con las optimizaciones apagadas, encendidas y sin ventana, con prompts fijos y como mucho los envíos que anuncia antes de que la persona pulse Enter. Una regla que se adelanta, cuya señal vuelve a ocupada o cuyo texto cambia en una lectura 5 s después SHALL no escribirse. SHALL guardar solo duraciones, recuentos y hashes. Sin ventana, sin respuesta entera SHALL dar «not usable».

#### Scenario: Una medida completa
- **WHEN** el coordinador ejecuta `speed --questions 2` sobre una página que se comporta bien y pulsa Enter
- **THEN** la página recibe exactamente 18 prompts, todos de la lista fija, `ui.json` gana la regla de fin rápido y la reutilización, y ni el resumen ni el resultado contienen texto de las respuestas

#### Scenario: Una regla que cortaría un bloque tardío
- **WHEN** la página añade un bloque 1,5 s después del fin de cada respuesta
- **THEN** ninguna regla de fin rápido es válida, `ui.json` no la gana y las respuestas de las variantes llegan enteras

#### Scenario: Sin ventana la página es distinta
- **WHEN** sin ventana la página pide iniciar sesión o tiene otra estructura
- **THEN** la variante sin ventana no escribe nada en la página y el resumen dice «not usable» en lugar de un tiempo

#### Scenario: Sin Enter no envía
- **WHEN** la persona no pulsa Enter tras el anuncio de envíos
- **THEN** el paso termina sin enviar nada

#### Scenario: Una página que se queda quieta entre fases
- **WHEN** la página oculta el botón de parar 0,8 s a mitad de cada respuesta
- **THEN** la regla de 500 ms del botón de parar se adelanta en cada envío y no se elige, y la de 1000 ms, que dura más que la pausa, sigue valiendo

#### Scenario: Un bloque que solo ve la lectura tardía
- **WHEN** la página añade un bloque 5 s después del fin, cuando el muestreo ya terminó
- **THEN** la lectura 5 s después lo ve y ninguna regla se escribe

#### Scenario: Con `deep` medido
- **WHEN** el selector de modo está medido con `deep`
- **THEN** dos envíos van en `deep` y la regla escrita dice que se midió en `auto` y `deep`

#### Scenario: Sin medida previa no envía
- **WHEN** no hay `ui.json`
- **THEN** el paso termina con error sin enviar nada

### Requirement: Por qué un envío de las reglas terminó así
Cada envío de las reglas de `speed` SHALL decir cómo terminó y, si no se asentó o una regla no se cumplió, qué siguió cambiando y en qué estado quedó cada señal, sin texto de la página. Con `--only` SHALL enviar solo los prompts fijos elegidos por número, sin variantes, y SHALL dejar `ui.json` sin cambios.

#### Scenario: Un envío que no se asienta dice por qué
- **WHEN** tras la respuesta, un texto después del marcador cambia cada 300 ms sin parar
- **THEN** el envío termina como `decoration` en lugar de esperar su plazo, y su línea dice que el cambio está después del marcador, la ruta de etiquetas del elemento y por qué no se cumplió cada regla, sin texto de la página

#### Scenario: Solo los prompts elegidos
- **WHEN** el coordinador ejecuta `speed --only 5,6` y pulsa Enter
- **THEN** la página recibe exactamente los prompts fijos 5 y 6, el anuncio dice 2 envíos y `ui.json` queda igual

### Requirement: Fin por señal cuando aparece
Con una regla de fin rápido medida y encendida, una respuesta sin la señal SHALL terminar por la ventana de estabilidad y una con ella por la señal, pregunta a pregunta. Si el texto crece o la señal vuelve a ocupada dentro de la ventana corta tras el fin por señal, SHALL no devolver el texto más corto y SHALL contarlo como fin temprano. Una pausa más larga con la señal ya libre no la ve el proveedor: límite conocido, que cubre la sonda.

#### Scenario: La señal aparece en unas respuestas y no en otras
- **WHEN** en una conversación la segunda de tres respuestas no muestra ninguna señal estructural
- **THEN** la primera y la tercera terminan por la señal, la segunda por la ventana de estabilidad, las tres enteras y cada una enviada una vez

#### Scenario: Una señal que aparece con texto aún por llegar
- **WHEN** el control de «hecho» aparece a mitad de la respuesta y el texto sigue tras una pausa de 0,8 s, dentro de la ventana corta de 500 ms desde que se dispara el fin
- **THEN** la respuesta se devuelve entera y los tiempos cuentan un fin temprano

### Requirement: Regla válida cuando aparece
El paso `speed` SHALL escribir una regla de fin rápido solo en una medida completa, solo si nunca se adelantó ni se disparó en un envío sin marcador en el turno leído, y solo para los modos en que se cumplió en al menos la mitad de los envíos de ese modo y en los prompts 5 y 6 que ese modo envió, aunque no en todos los envíos. El resumen SHALL decir «valid when present (met k/n, early 0» de una regla así, y con `--only` nada que se lea como regla aceptada.

#### Scenario: Una regla que vale cuando aparece
- **WHEN** en `speed --rounds 1` los prompts 3 y 4 no muestran ninguna señal estructural y el control de «hecho» del prompt 1 aparece a mitad de la respuesta durante una pausa
- **THEN** la regla del botón de parar dice «valid when present (met 4/6, early 0» y se escribe en `ui.json`, la del control de «hecho» no es válida, y las preguntas de la variante encendida terminan por la señal y llegan enteras

#### Scenario: Una regla que aparece en menos de la mitad
- **WHEN** una regla nunca temprana se cumplió en 2 de 6 envíos
- **THEN** no es válida y el resumen dice «met on fewer than half»

#### Scenario: Una regla que se disparó donde no se puede juzgar
- **WHEN** una regla se cumplió en 5 de 6 envíos y en el sexto se disparó sin el marcador en el turno leído
- **THEN** no es válida

#### Scenario: Una regla cumplida solo en los prompts cortos
- **WHEN** una regla nunca temprana se cumplió en 4 de 6 envíos y no en los prompts 5 y 6
- **THEN** no es válida y el resumen dice «prompt 5 never met» y «prompt 6 never met»

#### Scenario: Un modo en que la regla no se cumplió
- **WHEN** con `deep` medido, los prompts 1 y 5 no muestran ninguna señal en `auto` ni en `deep`
- **THEN** ninguna regla se escribe, y el resumen dice «auto: prompt 5 never met» y «deep: met on fewer than half»

#### Scenario: Solo los modos en que pasó
- **WHEN** con `deep` medido, ninguna respuesta en `deep` muestra señal y todas las de `auto` sí
- **THEN** la regla se escribe solo para `auto`

#### Scenario: Con `--only` no hay regla aceptada
- **WHEN** el coordinador ejecuta `speed --only 5,6` y la regla se cumple en los dos envíos
- **THEN** el resumen dice «met 2/2, early 0, … (--only: not judged)» y no dice «valid»

### Requirement: La sonda juzga el turno que lee el proveedor
En cada envío de las reglas de `speed`, el turno que la sonda juzga SHALL ser el que lee el proveedor: la primera respuesta después del turno de usuario nuevo, encontrada con la misma búsqueda, nunca uno elegido por cuántos turnos hay. Un envío que no lee ningún turno SHALL decir qué sigue al turno de usuario solo con etiquetas, roles, nombres de atributos y recuentos.

#### Scenario: Una lista que desmonta turnos antiguos al responder
- **WHEN** la página conserva solo cuatro preguntas y respuestas y quita la más antigua mientras responde, y los seis prompts fijos van en una conversación con `--only 1,2,3,4,5,6`
- **THEN** los envíos 5 y 6 leen la respuesta del proveedor, tienen su marcador y se asientan, aunque la cuenta de turnos de asistente no pase de la de antes de enviar

#### Scenario: Un envío que no lee ningún turno dice qué sigue a la pregunta
- **WHEN** la respuesta aparece en un elemento que el localizador de turnos de asistente no reconoce
- **THEN** el envío termina sin leer turno y su línea dice los turnos de usuario y de asistente y, por cada elemento que sigue al turno de usuario, su etiqueta, los nombres de sus atributos y sus recuentos, sin texto, clases ni valores de la página

### Requirement: Los prompts largos en su propia conversación
En cada ronda de las reglas de `speed`, los prompts 5 (respuesta larga por fases) y 6 (búsqueda con citas) SHALL ir en una conversación nueva distinta de la de los prompts 1 a 4, sin cambiar el número de envíos anunciado.

#### Scenario: Los prompts largos en su propia conversación
- **WHEN** el coordinador ejecuta `speed --questions 2` y pulsa Enter
- **THEN** en cada ronda la página recibe los prompts 1 a 4 en una conversación nueva y los prompts 5 y 6 en otra, y el total de envíos es el anunciado

### Requirement: La respuesta se lee por su elemento
El proveedor y la sonda SHALL leer la respuesta por su elemento, tomado después de encontrarla por orden del documento, nunca por un índice recordado; una lectura de un elemento que la página quitó SHALL contar como no leída, sin esperar el plazo de un localizador.

#### Scenario: Una conversación larga en una pestaña reutilizada
- **WHEN** la página conserva solo cuatro preguntas y respuestas y quita la más antigua al terminar cada respuesta, y el coordinador hace seis preguntas en una sesión con la pestaña reutilizada encendida o apagada
- **THEN** las seis preguntas terminan completas con su respuesta entera, ninguna `uncertain`

### Requirement: Un prompt que no salió se dice en segundos
Tras pulsar enviar, mientras el prompt no aparece en la página, ningún turno cambió y el editor en que se escribió sigue en la página como su editor, con exactamente el prompt y aceptando la pulsación, la pregunta SHALL pulsarse como mucho una vez más y, si tampoco sale, SHALL terminar en segundos como `failed` con el código `not_sent`, sin cambiar el estado de la sesión, con un mensaje que no afirma certeza: que probablemente no salió y que se mire la ventana de Edge antes de repetirlo.

#### Scenario: Dos pulsaciones perdidas
- **WHEN** con la pestaña reutilizada y el fin rápido, la página no envía nada durante 12 s tras una respuesta, con botón o con Enter
- **THEN** se pulsa dos veces, nunca tres, la pregunta termina `failed` con `not_sent` antes de 25 s (el plazo es 40 s) sin que el servidor la reciba, la sesión sigue `active` y la tercera pregunta se responde

#### Scenario: Una página que retiene sin marcar un prompt enviado
- **WHEN** la página envía el prompt pero lo deja en el editor, editable y con el botón activo, ignora las pulsaciones y no muestra nada durante 10 s
- **THEN** la pregunta termina `failed` con `not_sent` (el límite documentado: el servidor sí lo recibió) y el mensaje dice «probably not sent» y que se mire Edge antes de repetirlo, sin afirmar que nada llegó

#### Scenario: Una pulsación perdida un momento
- **WHEN** la página no envía nada durante 2,5 s tras una respuesta
- **THEN** se pulsa una vez más, la pregunta se responde entera, el servidor la recibe una vez y la persona ve el aviso de que se pulsó otra vez

### Requirement: Una pregunta en duda se dice sin esperar el plazo
Tras pulsar enviar, si sin pregunta en la página el editor se vació, se sustituyó o cambió su texto, dejó de aceptar la pulsación, o un turno cambió, la pregunta SHALL quedar en duda para siempre: nunca `not_sent`, nunca pulsada otra vez ni reenviada; si la pregunta no aparece, SHALL terminar `uncertain` a los 30 s del envío, no al final del plazo.

#### Scenario: El editor se vacía sin pregunta en la página
- **WHEN** la página vacía el editor y envía el prompt, pero la pregunta no aparece en la página
- **THEN** la pregunta queda `uncertain` con el mensaje de que no apareció ninguna pregunta, se pulsó una sola vez y no espera el plazo entero

#### Scenario: El editor se sustituye con el prompt dentro
- **WHEN** con la pestaña reutilizada y el fin rápido, la segunda pregunta se escribe justo tras la primera respuesta en un editor que la página no envía y sustituye a los 3 s por otro vacío
- **THEN** la pregunta termina `uncertain` sin pulsarse otra vez y sin esperar el plazo entero, y el servidor no la recibe

#### Scenario: La página envía y sustituye el editor
- **WHEN** la página envía el prompt, pone un editor nuevo vacío en lugar del que lo tenía y pinta la pregunta 6 s después
- **THEN** la pregunta se responde, con una sola pulsación, y el servidor la recibe una vez

#### Scenario: La página envía y retiene el prompt
- **WHEN** la página envía el prompt pero lo deja en el editor 6 s con el botón de enviar desactivado
- **THEN** la pregunta se responde, con una sola pulsación, y el servidor la recibe una vez

#### Scenario: La página cambia algo tras la pulsación sin enviar
- **WHEN** tras la pulsación la página añade un turno antiguo arriba, desactiva el botón un momento o cambia el texto del editor, sin enviar nada
- **THEN** la pregunta termina `uncertain`, nunca `not_sent`, con una sola pulsación

#### Scenario: Una pregunta que aparece tarde
- **WHEN** la pregunta aparece en la página 6 s después de salir del editor
- **THEN** se responde con una sola pulsación

### Requirement: Listo para enviar antes de pulsar
Justo antes de pulsar, el editor SHALL tener exactamente el prompt y, al enviar con botón, el botón SHALL estar visible y activo; un editor que perdió el prompt SHALL recibirlo una vez más antes de pulsar, y una página que no está lista en 5 s SHALL terminar la pregunta sin enviar nada.

#### Scenario: Código sangrado en un editor enriquecido
- **WHEN** el prompt lleva espacios al principio, al final o una línea sangrada, y el editor enriquecido los guarda como espacios de no separación
- **THEN** la pregunta se envía y se responde

#### Scenario: El botón de enviar desactivado se espera
- **WHEN** la página marca el botón de enviar desactivado mientras vuelve de una respuesta y entonces sustituye el editor
- **THEN** el prompt se escribe otra vez en el editor nuevo, se pulsa una sola vez y la pregunta se responde

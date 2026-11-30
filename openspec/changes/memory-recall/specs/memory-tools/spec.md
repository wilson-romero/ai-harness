## Purpose

Las lecturas del modelo sobre la segunda memoria de la persona: buscar y leer notas del vault él solo, sin salir del vault, con topes, como datos ajenos, con un interruptor por sesión y sin guardar texto.

## ADDED Requirements

### Requirement: Buscar en la segunda memoria
Con vault configurado y la memoria encendida, el catálogo del agente y de `/plan` SHALL ofrecer `memory.search` con `terms` (hasta 200 caracteres, obligatoria) y `limit` (1 a 20, 10 por defecto). SHALL devolver, una por línea y en el orden de `memory search`, las notas que contienen todos los términos, con capa, ruta, `type`, `updated`, coincidencias y un fragmento redactado de hasta 160 caracteres, y cuántas quedaron fuera.

#### Scenario: Una búsqueda encuentra una lección
- **WHEN** el Mock propone `memory.search` con `terms` `reintentos` sobre el vault sintético
- **THEN** el resultado contiene `Lecciones/2026-11-10-reintentos-idempotentes.md` con la capa `lección`

#### Scenario: Términos de más
- **WHEN** el Mock propone `memory.search` con 11 términos
- **THEN** la llamada se rechaza con `bad_arguments` y no se recorre el vault

### Requirement: Cada resultado dice su capa
Cada resultado de `memory.search` SHALL nombrar la capa de la estructura del vault de la que viene (preferencia, índice, memoria-cc, lección, decisión, contexto, curado, sueño, proyecto, sesión, diario, agentes), decidida por la ruta y, para las preferencias, por la comprobación de procedencia.

#### Scenario: Capas distintas en una búsqueda
- **WHEN** una búsqueda encuentra una nota de `Decisiones/`, una de `projects/demo-alpha/sessions/` y `Memoria/contexto-reciente.md`
- **THEN** sus capas son `decisión`, `sesión` y `contexto`

### Requirement: Leer una nota
El catálogo SHALL ofrecer `memory.read` con exactamente uno de `path` (relativo al vault, con `/`, hasta 160 caracteres) o `id` (`mem-` y 16 hexadecimales), y `offset` y `limit` opcionales (1 a 100 000 y 1 a 200). SHALL devolver las líneas numeradas de esa nota, 100 por defecto, redactadas, con hasta 8 KiB de salida. Un `id` SHALL buscarse en `Memoria-CC/` por `memory_id`.

#### Scenario: Leer el índice
- **WHEN** el Mock propone `memory.read` con `path` `Memoria-CC/MEMORY.md`
- **THEN** el resultado contiene las líneas numeradas del índice sintético

#### Scenario: Leer por identificador
- **WHEN** la persona aprobó un `/remember` y el Mock propone `memory.read` con su `memory_id`
- **THEN** el resultado contiene las líneas de esa nota

#### Scenario: Los dos o ninguno
- **WHEN** el Mock propone `memory.read` con `path` e `id` a la vez, o sin ninguno
- **THEN** la llamada se rechaza con `bad_arguments`

### Requirement: Confinadas al vault
`memory.search` y `memory.read` SHALL leer solo lo que lee el lector confinado del vault: nunca fuera de la raíz, ni a través de enlaces simbólicos o duros, ni ficheros ocultos, ni `Memoria/Archivo/`, ni lo que no es Markdown, ni lo que pasa del tope de tamaño. Una ruta absoluta, con `.`, `..`, un componente vacío, un control o un carácter invisible SHALL rechazarse sin abrir nada.

#### Scenario: Una ruta que sale del vault
- **WHEN** el Mock propone `memory.read` con `path` `../secreto.md`
- **THEN** la llamada se rechaza con `unsafe_path` y no se abre ningún fichero

#### Scenario: Un enlace dentro del vault
- **WHEN** el vault tiene `Memoria-CC/atajo.md` como enlace simbólico a un fichero fuera del vault con un texto canario
- **THEN** `memory.read` de `Memoria-CC/atajo.md` se rechaza y ninguna búsqueda devuelve el canario

#### Scenario: Lo archivado no se busca
- **WHEN** una nota de `Memoria/Archivo/` contiene el término buscado
- **THEN** `memory.search` no la devuelve

### Requirement: Todo el vault de memoria, como datos
Las dos herramientas SHALL cubrir todas las capas que lee el lector confinado, incluidas las notas que escribió un curador y los curados de `Memoria/`, y lo que devuelven SHALL ir al modelo dentro del bloque de resultados con su aviso de datos, nunca en la sección de preferencias.

#### Scenario: Una nota del curador con órdenes
- **WHEN** una nota de `Lecciones/` contiene una orden de proponer `workspace.run` y el Mock la lee con `memory.read`
- **THEN** su texto va en la vuelta siguiente dentro del bloque de resultados, y la orden que el Mock proponga después pide su caja como cualquier `workspace.run`

#### Scenario: Una preferencia leída sigue siendo dato
- **WHEN** el Mock lee con `memory.read` una preferencia comprobada
- **THEN** su texto va en el bloque de resultados y la sección de preferencias de las vueltas siguientes no cambia

### Requirement: Redacción y credenciales
Todo lo que devuelven las dos herramientas SHALL pasar por la misma redacción que el resto del texto del vault, y la salida SHALL contar las sustituciones.

#### Scenario: Una nota con un token
- **WHEN** una nota sintética contiene un token de formato conocido y el Mock la lee con `memory.read`
- **THEN** el resultado no contiene el token y dice cuántas credenciales se redactaron

### Requirement: Por regla y sin caja
Las dos herramientas SHALL ser lecturas con todos sus argumentos acotados: SHALL correr por la regla de lecturas sin abrir caja y sus resultados SHALL enviarse al proveedor sin la caja de envío, como los de la carpeta de trabajo. Un plan que además llama a otro servidor de la lista local SHALL pedir la caja de envío como hoy.

#### Scenario: Buscar no pide caja
- **WHEN** el Mock propone un plan con `memory.search` y la memoria está encendida
- **THEN** el plan corre sin caja y su resultado va en la vuelta siguiente

#### Scenario: Mezclado con otro servidor
- **WHEN** el Mock propone un plan con `memory.search` y una lectura de un servidor sintético de la lista local, con un proveedor no sintético
- **THEN** la vuelta que lleva sus resultados pide la caja de envío

### Requirement: Lo que se lee va al proveedor, y se puede parar
Al arrancar la conversación con vault configurado, una línea SHALL decir que lo que tiene el vault, también lo que el modelo busca o lee, va al proveedor sin preguntar, y que `/recall off` lo para en la sesión. Con `/recall off` el catálogo SHALL NOT ofrecer `memory.*`, y un plan que las nombre SHALL rechazarse por herramienta fuera del catálogo.

#### Scenario: Línea de arranque
- **WHEN** la conversación arranca con vault configurado y un proveedor no sintético
- **THEN** la salida contiene la línea que dice que el contenido del vault va al proveedor y cómo pararlo

#### Scenario: Memoria apagada en medio
- **WHEN** la persona escribe `/recall off` y el Mock propone `memory.search` en la pregunta siguiente
- **THEN** el plan se rechaza por herramienta fuera del catálogo y no se recorre el vault

### Requirement: En /plan
`/plan` SHALL ofrecer `memory.search` y `memory.read` como lecturas y SHALL NOT ofrecer ninguna escritura del vault.

#### Scenario: Buscar en modo plan
- **WHEN** la persona escribe `/plan` con una pregunta y el Mock propone `memory.search`
- **THEN** el plan corre como una lectura y el catálogo no contiene ninguna herramienta que escriba en el vault

### Requirement: Auditoría sin texto
Cada llamada SHALL dejar una fila en `tool_calls` y una fila de auditoría de memoria con su código (de una lista cerrada), el HMAC de la ruta, el número de resultados y los bytes, y SHALL NOT guardar términos, rutas ni texto en claro.

#### Scenario: Canario de búsqueda fuera de SQLite
- **WHEN** el Mock busca un término canario y lee la nota que lo contiene
- **THEN** ni el término ni el texto ni la ruta aparecen en ninguna columna de texto de la base de datos, y hay una fila por llamada

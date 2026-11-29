# mcp-discovery

## ADDED Requirements

### Requirement: Índice de solo nombres
En cada envío que lleva el catálogo de un plan, cada servidor instalado habilitado en el alcance de la sesión SHALL ir como una línea con su nombre, su número de herramientas y los nombres de sus herramientas `ask` y `allow` ofrecibles, sin argumentos ni descripciones, salvo lo que dice «Un servidor pequeño va entero». Los servidores de la lista a mano y el interno `workspace` SHALL seguir con sus líneas completas. `/context` SHALL mostrar el índice tal como se envía.

#### Scenario: Un servidor de 40 herramientas
- **WHEN** está instalado el servidor sintético de 40 herramientas y la persona pregunta con `/agent`
- **THEN** el texto enviado nombra las 40 herramientas, no contiene ninguna descripción del servidor ni ningún tipo de argumento suyo, y su línea ocupa menos de 600 caracteres

#### Scenario: Apagado
- **WHEN** el servidor está `off` o fuera del alcance de la sesión
- **THEN** no aparece en el índice

### Requirement: Presupuesto del índice
El índice SHALL ocupar como mucho 2 000 caracteres y 160 herramientas. Por encima, la pregunta SHALL NOT enviarse y el mensaje SHALL decir cuánto ocupa cada servidor y cómo reducirlo.

#### Scenario: Demasiados servidores
- **WHEN** las herramientas habilitadas suman más de 160
- **THEN** no se registra ni se envía nada, el motivo es `index_over_budget` y el mensaje nombra cada servidor con su tamaño

### Requirement: Un servidor pequeño va entero
Un servidor instalado cuyas líneas completas suman 1 200 caracteres o menos SHALL ir con sus líneas completas, mientras el total de líneas completas de servidores instalados sea 3 000 o menos.

#### Scenario: Tres herramientas
- **WHEN** está instalado un servidor de tres herramientas cortas
- **THEN** el texto enviado lleva sus tres firmas y no hace falta `mcp.describe` para usarlas

### Requirement: Detalles bajo demanda
El servidor interno `mcp` SHALL ofrecer la lectura por regla `mcp.describe(server, tool_names)`, con hasta 8 herramientas del índice, que devuelve por cada una su firma derivada escrita por el harness y su descripción del servidor saneada, enmascarada, cortada a 300 caracteres y marcada como datos. Un nombre que no está en el índice SHALL rechazarse con `tool_not_in_index` sin arrancar nada. `mcp` SHALL ser un nombre reservado.

#### Scenario: Describir y usar
- **WHEN** el Mock contesta una primera vuelta con un plan de `mcp.describe` y la segunda con un plan que usa la herramienta descrita con argumentos válidos
- **THEN** la primera corre sin caja, la segunda pasa por la caja de la herramienta `ask` y el servidor sintético recibe una sola llamada

#### Scenario: Una herramienta fuera del índice
- **WHEN** un plan pide `mcp.describe` de una herramienta `off`
- **THEN** se rechaza con `tool_not_in_index`

### Requirement: Lo descrito es lo aprobado
`mcp.describe` SHALL comprobar el hash de cada herramienta pedida contra la lista aprobada antes de devolverla. Si no coincide, SHALL NOT devolver su descripción y el servidor SHALL quedar `needs_review`. El registro SHALL NOT guardar descripciones.

#### Scenario: Descripción cambiada
- **WHEN** el servidor en modo `rug-pull` cambia una descripción y un plan la pide con `mcp.describe`
- **THEN** el resultado dice `tool_list_changed` y no contiene la descripción nueva

### Requirement: Buscar herramientas
El servidor interno `mcp` SHALL ofrecer la lectura por regla `mcp.search(text)`, que devuelve hasta 10 herramientas del índice cuyo nombre o nombres de argumento contienen el texto, con su firma derivada.

#### Scenario: Buscar por un nombre de argumento
- **WHEN** un plan pide `mcp.search` con `project`
- **THEN** el resultado lista las herramientas del índice con un argumento `project` y ninguna que esté `off`

### Requirement: Sin caja de envío para descubrir
Un turno de `/agent` cuyos pasos solo son del servidor `workspace` o del servidor `mcp` SHALL salir sin la caja del primer envío con resultados. Un turno con un paso de un servidor instalado o de la lista a mano SHALL seguir pidiéndola.

#### Scenario: Describir y después leer
- **WHEN** con un proveedor no sintético, un turno solo tiene `mcp.describe` y el siguiente una herramienta instalada aprobada
- **THEN** el turno de `describe` sale sin caja y la caja se abre una vez, antes del turno con el resultado de la herramienta

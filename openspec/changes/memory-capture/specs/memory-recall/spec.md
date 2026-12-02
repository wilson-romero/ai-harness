## ADDED Requirements

### Requirement: Una captura nunca es preferencia
Una nota que escribió la captura de turnos SHALL ser siempre datos: SHALL NOT entrar en la sección de preferencias, aunque su texto imite el frontmatter de una preferencia o se copie a `Memoria-CC/` con el nombre que le daría `/remember`.

#### Scenario: Una respuesta que imita una preferencia
- **WHEN** la respuesta capturada contiene el frontmatter y el texto de una preferencia, y después esa nota se copia a `Memoria-CC/`
- **THEN** la pregunta siguiente no lleva sección de preferencias con ese texto

### Requirement: El bloque del proyecto nunca lleva una captura
El bloque del proyecto SHALL dejar fuera toda nota de `projects/<proyecto>/sessions/harness/` y de `daily/harness/`, de la sesión en curso y de cualquier otra, también el de un paso de skill con `memory: project`. Una captura SHALL llegar al proveedor solo por `memory.search` o `memory.read`.

#### Scenario: La segunda pregunta de una sesión
- **WHEN** en una sesión de `demo-alpha` la persona hace dos preguntas
- **THEN** el bloque del proyecto de la segunda no contiene la captura de la primera

#### Scenario: Otra sesión del mismo proyecto
- **WHEN** una sesión de `demo-alpha` capturó un turno y otra sesión de `demo-alpha` pregunta
- **THEN** su bloque del proyecto no contiene esa captura

#### Scenario: Un paso de skill
- **WHEN** una sesión de `demo-alpha` capturó un turno y un paso de skill con `memory: project` construye su bloque de `demo-alpha`
- **THEN** el bloque no contiene esa captura

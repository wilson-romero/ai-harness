## ADDED Requirements

### Requirement: Una captura nunca es preferencia
Una nota que escribió la captura de turnos SHALL ser siempre datos: SHALL NOT entrar en la sección de preferencias, aunque su texto imite el frontmatter de una preferencia o se copie a `Memoria-CC/` con el nombre que le daría `/remember`.

#### Scenario: Una respuesta que imita una preferencia
- **WHEN** la respuesta capturada contiene el frontmatter y el texto de una preferencia, y después esa nota se copia a `Memoria-CC/`
- **THEN** la pregunta siguiente no lleva sección de preferencias con ese texto

### Requirement: El eco de la sesión en curso
El bloque del proyecto SHALL dejar fuera las capturas de la sesión en curso (mismo `session_id`, `source: ai-harness`, `origin: capture`) y SHALL incluir las de otras sesiones como cualquier nota de sesión.

#### Scenario: La segunda pregunta de una sesión
- **WHEN** en una sesión de `demo-alpha` la persona hace dos preguntas
- **THEN** el bloque del proyecto de la segunda no contiene la captura de la primera

#### Scenario: Otra sesión del mismo proyecto
- **WHEN** una sesión de `demo-alpha` capturó un turno y otra sesión de `demo-alpha` pregunta
- **THEN** su bloque del proyecto contiene esa captura entre las sesiones recientes

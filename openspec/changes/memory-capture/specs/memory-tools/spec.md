## ADDED Requirements

### Requirement: Las capturas se ven como capturas
`memory.search` y `memory.read` SHALL mostrar con la capa `captura` una nota directamente en `projects/*/sessions/harness/` o `daily/harness/` cuyo frontmatter diga `source: ai-harness`, `origin: capture` y `type: session`. `memory.search` SHALL dejar fuera las capturas de la sesión en curso y decir cuántas, y SHALL decir cuántas capturas antiguas no buscó porque solo lee las 2 000 más recientes.

#### Scenario: Lo hablado en otra sesión se encuentra
- **WHEN** una sesión capturó un turno con la palabra `zanahoria-sintetica` y otra sesión busca esa palabra con `memory.search`
- **THEN** el resultado contiene la nota con la capa `captura`

#### Scenario: La propia sesión no se encuentra
- **WHEN** la misma sesión que capturó ese turno busca la palabra
- **THEN** el resultado no contiene la nota y dice `1 capture(s) of this session left out`

#### Scenario: Más capturas de las que se leen
- **WHEN** el vault tiene más capturas que las 2 000 que se leen y el modelo busca con `memory.search`
- **THEN** el resultado dice `[only the newest 2000 capture(s) were searched; N older capture(s) left out]`

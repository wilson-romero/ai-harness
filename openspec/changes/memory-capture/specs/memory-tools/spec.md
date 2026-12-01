## ADDED Requirements

### Requirement: Las capturas se ven como capturas
`memory.search` y `memory.read` SHALL mostrar con la capa `captura` una nota de `projects/*/sessions/` o `daily/` cuyo frontmatter diga `source: ai-harness` y `origin: capture`. `memory.search` SHALL dejar fuera las capturas de la sesión en curso y decir cuántas.

#### Scenario: Lo hablado en otra sesión se encuentra
- **WHEN** una sesión capturó un turno con la palabra `zanahoria-sintetica` y otra sesión busca esa palabra con `memory.search`
- **THEN** el resultado contiene la nota con la capa `captura`

#### Scenario: La propia sesión no se encuentra
- **WHEN** la misma sesión que capturó ese turno busca la palabra
- **THEN** el resultado no contiene la nota y dice `1 capture(s) of this session left out`

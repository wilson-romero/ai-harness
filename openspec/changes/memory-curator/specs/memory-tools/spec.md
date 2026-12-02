## ADDED Requirements

### Requirement: Los resúmenes se ven como resúmenes
`memory.search` y `memory.read` SHALL mostrar con la capa `resumen` una nota directamente en una carpeta de captura con nombre de resumen cuyo frontmatter diga `source: ai-harness`, `origin: curated` y `type: session`, y SHALL marcar como `lección (harness)` una nota de `Lecciones/` con `source: ai-harness` y `origin: model`.

#### Scenario: Un resumen encontrado
- **WHEN** un resumen contiene la palabra `berenjena-sintetica` y el modelo la busca
- **THEN** el resultado lista el resumen con la capa `resumen`

### Requirement: Lo curado va antes que lo crudo
`memory.search` SHALL ordenar por la puntuación BM25 de `memory-search-ranking`, con la de una captura contando 0,75 y la de un resumen 1,0 (a medir en la rebanada D2), y con la misma puntuación SHALL listar las notas de las capas curadas (preferencia, índice, decisión, lección, contexto, resumen, memoria-cc, curado) antes que las de sesión, diario o proyecto, y estas antes que las capturas.

#### Scenario: Un resumen y su captura
- **WHEN** una captura y el resumen de su sesión contienen la palabra buscada el mismo número de veces y tienen el mismo largo
- **THEN** el resumen sale antes que la captura

### Requirement: Lo archivado no se busca ni se lee
`memory.search` SHALL NOT buscar en el archivo de una carpeta de captura, y `memory.read` SHALL rechazar una ruta dentro de él diciendo que está archivada.

#### Scenario: Una captura archivada
- **WHEN** una captura con la palabra `chirivia-sintetica` está en `daily/harness/archivo/2026-12/` y el modelo la busca y luego la pide por su ruta
- **THEN** la búsqueda no la lista y la lectura se rechaza como archivada

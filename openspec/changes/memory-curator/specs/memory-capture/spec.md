## ADDED Requirements

### Requirement: Una captura resumida se archiva, nunca se borra
Una captura cuya sesión tiene resumen SHALL quedar, con sus mismos bytes, en el archivo de su carpeta de captura, que la búsqueda y el lector no leen; ninguna captura SHALL borrarse, y una captura cuyos bytes ya no casan con su fila SHALL quedarse donde está.

#### Scenario: Lo que se busca deja de crecer
- **WHEN** diez sesiones cerradas con 10 capturas cada una se resumen
- **THEN** sus carpetas de captura tienen directamente 10 resúmenes y ninguna captura, y el archivo tiene las 100 capturas con sus mismos bytes

#### Scenario: Una captura cambiada no se mueve
- **WHEN** una captura de una sesión resumida tiene un byte cambiado
- **THEN** sigue directamente en su carpeta de captura y la búsqueda la sigue viendo con la capa `captura`

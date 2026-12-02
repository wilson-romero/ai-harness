## Purpose

La nota de decisión deja de ser la única escritura del harness en el vault: el mismo escritor (fichero nuevo, temporal exclusivo, enlace duro) escribe también la nota de `/remember` en `Memoria-CC/` (`memory-remember`). La nota de decisión no cambia.

## MODIFIED Requirements

### Requirement: Única escritura del harness en el vault
El harness SHALL escribir en el vault solo ficheros nuevos de una lista cerrada de carpetas, y solo como efecto de una aprobación `granted` y vigente: una nota de decisión nueva directamente dentro de `Decisiones/`, cuyo hash coincide con la propuesta recalculada y no consumida, y una nota de `/remember` directamente dentro de `Memoria-CC/`, según `memory-remember`. Ningún comando `memory …` de lectura SHALL escribir en el vault, y nada SHALL copiarlo, subirlo ni sincronizarlo.

#### Scenario: Comandos de memoria siguen sin escribir
- **WHEN** se ejecutan `memory search`, `memory context`, `memory maintain --dry-run` y `ask --project` sobre el vault sintético
- **THEN** la huella del vault es idéntica antes y después de cada uno

#### Scenario: Un fichero nuevo y nada más
- **WHEN** se aprueba y se escribe una decisión
- **THEN** la huella del vault después es la de antes más exactamente una entrada nueva, en `Decisiones/`

## Purpose

Ajusta la garantía de `memory-vault` de que el harness no modifica el vault: además de la nota de decisión de `architecture-skills-llm`, admite una segunda escritura, la nota nueva de `/remember` en `Memoria-CC/`, solo tras su caja (`memory-remember`). Los comandos `memory …` de lectura siguen sin escribir nada.

## MODIFIED Requirements

### Requirement: El harness no copia, sincroniza ni modifica el vault
El sistema SHALL NOT copiar, subir ni sincronizar el vault, y ningún comando de memoria de lectura SHALL crear, modificar, mover ni borrar nada en el vault ni fuera del directorio de datos. Las únicas escrituras en el vault SHALL ser ficheros nuevos tras una aprobación: una nota de decisión en `Decisiones/` (`decision-notes`) y una nota de `/remember` en `Memoria-CC/` (`memory-remember`). Un comando que usa la memoria SHALL rechazar un directorio de datos dentro de la raíz del vault.

#### Scenario: Ningún comando de memoria escribe fuera del directorio de datos
- **WHEN** se ejecutan todos los comandos de memoria de lectura sobre el vault sintético
- **THEN** el vault queda idéntico (mismas rutas, tamaños y contenidos) y no se crea ningún fichero fuera del directorio de datos

#### Scenario: Directorio de datos dentro del vault
- **WHEN** `HARNESS_DATA_DIR` es una carpeta dentro de `HARNESS_VAULT_ROOT` (directamente o a través de un enlace) y el usuario ejecuta un comando `memory …` o `ask --project`
- **THEN** el sistema lo rechaza con un error controlado y el vault queda idéntico; con el vault dentro del directorio de datos, el comando funciona

#### Scenario: Ninguna nota existente cambia tras un /remember
- **WHEN** se aprueba y se escribe una nota de `/remember` sobre el vault sintético
- **THEN** todas las entradas que existían antes conservan ruta, tamaño y contenido, y la única novedad está en `Memoria-CC/`

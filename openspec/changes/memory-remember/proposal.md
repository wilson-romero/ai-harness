# Proposal

## Why

Hoy el dueño no tiene forma de enseñarle nada al harness desde la conversación. Medido el 2026-11-29 en macOS sobre `origin/develop` = `82f23e8`:

- La tabla de comandos de la conversación (`harness/shell/commands.py`, `TABLE`) tiene **16** comandos. **Ninguno** guarda una nota: `/memory` busca y `/context` muestra.
- El harness escribe en el vault en **un solo** sitio: la nota de decisión de `architecture-memory` en `Decisiones/`. `harness/memory/decisions.py` es el único módulo de `harness/memory/` exento de la lista blanca sin escrituras (`tests/security/test_memory_no_writes.py`, `EXEMPTIONS`).
- `memory context demo-alpha` sobre una copia del vault sintético incluye **7 notas, 3975 de 8192 bytes**. La preferencia sintética `Memoria-CC/feedback_estilo.md`, que no declara proyecto, **no entra**. Cualquier preferencia que el dueño quiera fijar hoy tiene que escribirla a mano en Obsidian, y además declarar un proyecto.

Es el **primer tramo (T1)** del mapa `docs/research/2026-11-29-memory-system-mapping.md` y la primera mitad del paso **3.3** del Hito 3 del plan por hitos (`docs/plan/2026-11-27-plan-por-hitos.md`). Sigue el tramo (a) del estudio `docs/estudios/2026-11-28-segunda-memoria-como-claude-memory-system.md` (§4.1).

## What Changes

- **Un comando nuevo de la conversación, `/remember [--type TYPE] [--project SLUG|--global] <texto>`, y su equivalente `main.py memory remember <texto> [--type TYPE] [--project SLUG]`** (revisado al implementar, 2026-11-29: `--kind` pasó a `--type`, como pidió el dueño, y la CLI entra porque reutiliza la caja de `workspace write` sin coste). Convierte el texto **que teclea la persona** en una nota con el formato de `claude-memory-system` (commit `92b19ea`), sin preguntar nada al modelo:
  - `TYPE` ∈ {`feedback` (por defecto), `user`, `reference`, `project`} escribe `Memoria-CC/<type>_<slug>-<id8>.md`. `lesson` (`Lecciones/`) **no entra** en este tramo: es otra carpeta y otro nombre, y el dueño pidió solo los cuatro tipos (design D3);
  - frontmatter estándar del sistema original (`type`, `machine`, `created`, `updated`, `tags`, `description` entre comillas) más los campos propios del harness, `source: ai-harness`, `origin: owner`, `memory_id` y `run_id`;
  - si la sesión tiene proyecto, `tags` lleva su slug. Así la nota **ya entra** en el contexto de ese proyecto, por la regla vigente de `project-context`, sin cambiarla.
- **La misma caja que una escritura de la carpeta de trabajo.** La nota entera se muestra como un fichero nuevo (diff con todas las líneas nuevas), con la misma cabecera, el mismo hash de aprobación, la misma caducidad y uso único, y los botones o el código tecleado (`approvals.decide`). Se escribe solo si la persona aprueba antes de que caduque.
- **Escritura que nunca sustituye**, generalizando el escritor de la nota de decisión: temporal con creación exclusiva, publicación por enlace duro, carpeta creada solo si falta y solo tras la aprobación, `uncertain` tras un fallo posterior a publicar, sin reintento.
- **Rechazos cerrados, sin escribir nada:** `no_vault`, `data_dir_in_vault`, `empty_text`, `text_too_long` (cuerpo de más de 1500 caracteres), `invisible_in_note`, `bad_type`, `bad_project`, `project_not_found`, `credential_in_note` (una credencial de formato conocido rechaza la nota, no se enmascara), `duplicate_memory` (mismo `memory_id` que una nota que ya existe), `machine_not_set` o `machine_invalid` (falta `HARNESS_MEMORY_MACHINE` o no tiene la forma de un nombre corto), `conflict` (el nombre ya existe), `unsafe_target` (confinamiento del vault) y `too_large_for_recall` (el cuerpo escrito pasa del tope por nota del recuerdo; revisión independiente de `fdca5f3`).
- **Auditoría sin contenido:** una tabla nueva `memory_notes` (migración 019) con el estado, el código, la aprobación y los bytes; la ruta, los bytes escritos y el `memory_id` solo como HMAC con la clave local (revisado al implementar: la ruta y el SHA-256 en claro permitirían adivinar una nota corta). Nunca el texto.
- **Documentación y demo:** README (sección de memoria), runbook, fila de la matriz SEC y una demo con el Mock que termina en `demo: PASS`.

## Qué NO entra en el alcance

- **Ninguna propuesta del modelo.** `/remember` sin texto, la oferta al cerrar la sesión y el JSON de candidatas son el tramo T4 (`memory-capture`). Este tramo hace **cero** envíos a Copilot.
- **Las notas globales no vuelven al contexto.** Una nota sin proyecto se escribe, pero no entra en `memory context` hasta el tramo T2 (`memory-recall-global`).
- **Sin editar, mover ni borrar nada del vault.** No se añade la línea a `MEMORY.md` (la nota queda huérfana hasta que el Sueño del dueño la indexe, y `memory maintain` la lista así), no se edita `Memoria/preferencias.md` y no existe `memory forget` (tramo T3).
- Ni cola de revisión, ni firma HMAC, ni hooks, ni `AGENTS.md`.
- `memory forget` (retirar una nota a `Memoria/Archivo/` si sus bytes siguen siendo los escritos) **no entra**: es otra caja, un movimiento con primitivas nuevas en el escritor y sus propios tests de colocación. Queda para T3; la fila de `memory_notes` ya guarda el HMAC de los bytes escritos que esa comprobación necesita.
- **Capacidades vigentes que sí cambian.** Grep del 2026-11-29 sobre `openspec/specs/` (`git grep -n -i "escrib\|write\|Memoria-CC" openspec/specs`): `memory-vault`, «El harness no copia, sincroniza ni modifica el vault», dice que ningún comando de memoria crea nada en el vault. Este change añade una segunda escritura permitida. El delta `decision-notes` del change `architecture-skills-llm`, sin archivar, dice «Única escritura del harness en el vault» y habrá que modificarlo en el mismo sentido. `project-context` **no** cambia: su regla de «notas de `Memoria-CC/` que declaran el proyecto por etiqueta» ya cubre la nota nueva.

## Corte, riesgo, SEC y plataformas

- **Corte:** el plan por cortes (`docs/plan/2026-11-24-ai-harness-cortes.md`) no tiene todavía una fila para el aprendizaje. Se propone el **Corte 14 · Aprender en la memoria** (la fila más alta hoy es la 13), que se añade a la tabla cuando el dueño apruebe esta propuesta. Hito 3, paso 3.3, del plan por hitos.
- **Riesgo:** **N2**, porque escribe en el vault personal de la persona y una nota afecta a todas las sesiones futuras.
- **SEC que cubre:**
  - SEC-01: ninguna credencial de formato conocido llega al vault;
  - SEC-03: la nota se inyecta después como datos marcados, igual que las demás;
  - SEC-04: la escritura queda confinada a `Memoria-CC/` dentro del vault;
  - SEC-07: una escritura interrumpida queda `uncertain` y no se reintenta;
  - SEC-12: hash exacto, caducidad y uso único;
  - SEC-15: topes de tamaño.

  SEC-13 no cambia: el harness no sincroniza nada, y si el sistema del dueño une `Memoria-CC/` entre máquinas, es efecto suyo y se documenta.
- **Plataformas:** se demuestra en **macOS** con el Mock y el vault sintético. Es el mismo código para Windows, sin ramas por plataforma, y una ejecución allí es una confirmación opcional.

## Capabilities

### New Capabilities

- `memory-remember`: el comando, el formato de la nota, sus rechazos, la caja y la escritura.

### Modified Capabilities

- `memory-vault`: «El harness no copia, sincroniza ni modifica el vault» admite la nota nueva de `/remember` como segunda escritura aprobada.
- `decision-notes` (delta sin archivar de `architecture-skills-llm`): «Única escritura del harness en el vault» deja de ser única.

Los deltas de las tres capacidades están en `specs/`, con `design.md` y `tasks.md` (2026-11-29); la línea provisional `skip_specs: true` ya no está en `.openspec.yaml`. El delta de `decision-notes` modifica un requisito que solo existe en el change `architecture-skills-llm`, sin archivar: `openspec validate` lo acepta y avisa de que el archivo lo rechazaría, así que este change se archiva **después** de `architecture-skills-llm` (design, «Migration Plan»).

## Impact

- Código: `harness/memory/decisions.py` (el escritor se generaliza a una lista cerrada de carpetas), `harness/memory/note_text.py` (el slug y el inertizado, movidos sin cambios), `harness/memory/remember.py` (el render de la nota, puro), `harness/remember_flow.py` (comprobaciones, caja, escritura y auditoría), `harness/shell/commands.py` y `conversation.py` (`/remember`), `harness/cli.py` (`memory remember`) y la migración 019. Sin efecto de Skill ni reconciliación: es una llamada directa, como `/undo` (design D1).
- Tests: la lista blanca sin escrituras sigue con **una** exención, el escritor. Tests de formato contra el vault sintético, de rechazos con sus controles negativos y de confinamiento.
- Sin dependencias nuevas. No toca `harness/providers/` ni el envío a Copilot.

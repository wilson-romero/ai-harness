# Proposal

## Why

Hoy el dueño no tiene forma de enseñarle nada al harness desde la conversación. Medido el 2026-11-29 en macOS sobre `origin/develop` = `82f23e8`:

- La tabla de comandos de la conversación (`harness/shell/commands.py`, `TABLE`) tiene **16** comandos. **Ninguno** guarda una nota: `/memory` busca y `/context` muestra.
- El harness escribe en el vault en **un solo** sitio: la nota de decisión de `architecture-memory` en `Decisiones/`. `harness/memory/decisions.py` es el único módulo de `harness/memory/` exento de la lista blanca sin escrituras (`tests/security/test_memory_no_writes.py`, `EXEMPTIONS`).
- `memory context demo-alpha` sobre una copia del vault sintético incluye **7 notas, 3975 de 8192 bytes**. La preferencia sintética `Memoria-CC/feedback_estilo.md`, que no declara proyecto, **no entra**. Cualquier preferencia que el dueño quiera fijar hoy tiene que escribirla a mano en Obsidian, y además declarar un proyecto.

Es el **primer tramo (T1)** del mapa `docs/research/2026-11-29-memory-system-mapping.md` y la primera mitad del paso **3.3** del Hito 3 del plan por hitos (`docs/plan/2026-11-27-plan-por-hitos.md`). Sigue el tramo (a) del estudio `docs/estudios/2026-11-28-segunda-memoria-como-claude-memory-system.md` (§4.1).

## What Changes

- **Un comando nuevo de la conversación, `/remember [--kind KIND] <texto>`.** Convierte el texto **que teclea la persona** en una nota con el formato de `claude-memory-system` (commit `92b19ea`), sin preguntar nada al modelo:
  - `KIND` ∈ {`feedback` (por defecto), `user`, `reference`, `project`} escribe `Memoria-CC/<kind>_<slug>-<id8>.md`; `lesson` escribe `Lecciones/AAAA-MM-DD-<slug>-<id8>.md`;
  - frontmatter estándar del sistema original (`type`, `machine`, `created`, `updated`, `tags`, `description` entre comillas) más los campos propios del harness, `source: ai-harness`, `origin: owner`, `memory_id` y `run_id`;
  - si la sesión tiene proyecto, `tags` lleva su slug. Así la nota **ya entra** en el contexto de ese proyecto, por la regla vigente de `project-context`, sin cambiarla.
- **La misma caja que una escritura de la carpeta de trabajo.** La nota entera se muestra como un fichero nuevo (diff con todas las líneas nuevas), con la misma cabecera, el mismo hash de aprobación, la misma caducidad y uso único, y los botones o el código tecleado (`approvals.decide`). Se escribe solo si la persona aprueba antes de que caduque.
- **Escritura que nunca sustituye**, generalizando el escritor de la nota de decisión: temporal con creación exclusiva, publicación por enlace duro, carpeta creada solo si falta y solo tras la aprobación, `uncertain` tras un fallo posterior a publicar, sin reintento.
- **Rechazos cerrados, sin escribir nada:** `no_vault`, `empty_text`, `text_too_long` (cuerpo de más de 1500 caracteres), `bad_kind`, `credential_in_note` (una credencial de formato conocido rechaza la nota, no se enmascara), `duplicate_memory` (mismo `memory_id` que una nota que ya existe), `machine_not_set` (falta `HARNESS_MEMORY_MACHINE`) y los del confinamiento del vault.
- **Auditoría sin contenido:** en SQLite, la ruta relativa, el SHA-256, los bytes, el estado y la aprobación. Nunca el texto.
- **Documentación y demo:** README (sección de memoria), runbook, fila de la matriz SEC y una demo con el Mock que termina en `demo: PASS`.

## Qué NO entra en el alcance

- **Ninguna propuesta del modelo.** `/remember` sin texto, la oferta al cerrar la sesión y el JSON de candidatas son el tramo T4 (`memory-capture`). Este tramo hace **cero** envíos a Copilot.
- **Las notas globales no vuelven al contexto.** Una nota sin proyecto se escribe, pero no entra en `memory context` hasta el tramo T2 (`memory-recall-global`).
- **Sin editar, mover ni borrar nada del vault.** No se añade la línea a `MEMORY.md` (la nota queda huérfana hasta que el Sueño del dueño la indexe, y `memory maintain` la lista así), no se edita `Memoria/preferencias.md` y no existe `memory forget` (tramo T3).
- Ni cola de revisión, ni firma HMAC, ni hooks, ni `AGENTS.md`.
- No hay `main.py memory remember` en la CLI: solo el comando de la conversación.
- **Capacidades vigentes que sí cambian.** Grep del 2026-11-29 sobre `openspec/specs/` (`git grep -n -i "escrib\|write\|Memoria-CC" openspec/specs`): `memory-vault`, «El harness no copia, sincroniza ni modifica el vault», dice que ningún comando de memoria crea nada en el vault. Este change añade una segunda escritura permitida. El delta `decision-notes` del change `architecture-skills-llm`, sin archivar, dice «Única escritura del harness en el vault» y habrá que modificarlo en el mismo sentido. `project-context` **no** cambia: su regla de «notas de `Memoria-CC/` que declaran el proyecto por etiqueta» ya cubre la nota nueva.

## Corte, riesgo, SEC y plataformas

- **Corte:** el plan por cortes (`docs/plan/2026-11-24-ai-harness-cortes.md`) no tiene todavía una fila para el aprendizaje. Se propone el **Corte 14 · Aprender en la memoria** (la fila más alta hoy es la 13), que se añade a la tabla cuando el dueño apruebe esta propuesta. Hito 3, paso 3.3, del plan por hitos.
- **Riesgo:** **N2**, porque escribe en el vault personal de la persona y una nota afecta a todas las sesiones futuras.
- **SEC que cubre:**
  - SEC-01: ninguna credencial de formato conocido llega al vault;
  - SEC-03: la nota se inyecta después como datos marcados, igual que las demás;
  - SEC-04: la escritura queda confinada a `Memoria-CC/` y `Lecciones/` dentro del vault;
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

Por ahora el change solo tiene esta propuesta. Su `.openspec.yaml` lleva `skip_specs: true` de forma **provisional**, para que `openspec validate` pase sin inventar requisitos. Esa línea se quita cuando se escriban los deltas de las tres capacidades de arriba, junto con `design.md` y `tasks.md`.

## Impact

- Código: `harness/memory/decisions.py` (el escritor se generaliza a una lista cerrada de carpetas), un módulo nuevo para el render de la nota, `harness/shell/commands.py` (`/remember`), el efecto y su reconciliación, y una migración nueva para la auditoría.
- Tests: la lista blanca sin escrituras sigue con **una** exención, el escritor. Tests de formato contra el vault sintético, de rechazos con sus controles negativos y de confinamiento.
- Sin dependencias nuevas. No toca `harness/providers/` ni el envío a Copilot.

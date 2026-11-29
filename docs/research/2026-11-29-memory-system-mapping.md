# Mapa: la segunda memoria del dueño frente al harness

Fecha: 2026-11-29. Paso 3.1 del [plan por hitos](../plan/2026-11-27-plan-por-hitos.md) (Hito 3, «Que aprenda y se adapte»).

Este documento **no repite** el estudio largo del 2026-11-28 ([`docs/estudios/2026-11-28-segunda-memoria-como-claude-memory-system.md`](../estudios/2026-11-28-segunda-memoria-como-claude-memory-system.md)). Ese estudio tiene las líneas exactas de cada script. Aquí va lo que falta para empezar a construir: el mapa corto, el modelo de seguridad, los tramos y las preguntas al dueño.

## Qué se leyó

- `claude-memory-system`, el repositorio público del dueño, en el commit `92b19ea` (`VERSION` 2.1.2, licencia MIT). Se clonó en un directorio temporal fuera de este repositorio, solo para leerlo, y no se ejecutó nada. El `HEAD` público del 2026-11-29 **es el mismo commit** que leyó el estudio del 2026-11-28, así que sus citas siguen valiendo.
- `ai-harness` en `origin/develop` = `82f23e8`.
- No se leyó ningún vault real, ni notas personales, ni configuración local. Los ejemplos de formato de este documento son **sintéticos**.

## El sistema del dueño en cinco líneas

1. Es Markdown dentro de una carpeta de un vault de Obsidian, con frontmatter YAML corto y carpetas fijas.
2. Lo mueven dos hooks de Claude Code: `SessionStart` **carga** unos 6 KB de memoria al empezar, y `Stop` **captura** en cada turno.
3. La captura es un script sin modelo. Un **curador** (un modelo sin supervisión) resume la sesión y escribe notas nuevas o edita las curadas.
4. Cada noche, un **Sueño** consolida: repara enlaces, fusiona duplicados, compacta y archiva. Nunca borra.
5. Todo es automático. Ninguna nota pasa por una aprobación.

## Formatos, con ejemplos sintéticos

**Frontmatter estándar** (todas las notas semánticas):

```yaml
---
type: feedback          # feedback | project | reference | lesson | session | daily | curated | user
machine: equipo-demo    # dónde nació la nota
created: 2026-01-15
updated: 2026-01-15
tags: []
description: "Una línea, siempre entre comillas"
---
```

**Carpetas** (las que importan aquí):

| Carpeta | Qué guarda | Quién escribe allí |
|---|---|---|
| `Memoria-CC/` | Notas sueltas con prefijo: `feedback_` (corrección de conducta), `project_`, `reference_`, `user_`. Índice `MEMORY.md`, una línea por nota | Curador y Sueño |
| `Lecciones/` | `AAAA-MM-DD-<slug>.md`, `type: lesson`: un bug resuelto, un patrón | Curador |
| `Memoria/` | Curados de la máquina: preferencias, proyectos activos, contexto reciente. Se **editan** | Curador; el Sueño archiva en `Memoria/Archivo/` |
| `projects/<slug>/` | `_project.md` y `sessions/AAAA-MM-DD-HHMMSS.md` | Captura (determinista) |
| `Decisiones/` | Sin formato en el repositorio público | Nadie allí; el harness sí |

**Índice** (sintético):

```markdown
- [Respuestas cortas](feedback_respuestas-cortas.md) — preferir respuestas breves con un diagrama
- [Reintentos](../Lecciones/2026-01-10-reintentos-idempotentes.md) — por qué el reintento es idempotente
```

## Tabla de correspondencia

«Hoy» es `develop` = `82f23e8`. «Paso» es el tramo de la sección [Tramos del Hito 3](#tramos-del-hito-3).

| Pieza | Su sistema | El harness hoy | Hueco | Paso |
|---|---|---|---|---|
| **Dónde vive** | Una carpeta dentro de un vault de Obsidian, fuera de cualquier repositorio | `HARNESS_VAULT_ROOT`, fuera del repositorio. La carpeta de trabajo se rechaza si **es, está dentro o contiene** el vault (`harness/workspace/root.py`), y la memoria rechaza un directorio de datos dentro del vault (spec `memory-vault`) | Ninguno. Hay que mantenerlo cuando se escriba más | Todos |
| **Estructura** | Carpetas fijas que crea su instalador | El harness lee esas carpetas con lectura confinada. No crea ninguna, salvo `Decisiones/` al escribir la primera decisión. Desde `memory-format-conformance`, el vault sintético tiene la forma real | Para escribir notas de aprendizaje, crear `Memoria-CC/` o `Lecciones/` si faltan, solo con una escritura aprobada | T1 |
| **Formato de nota** | Frontmatter estándar y prefijos de nombre | Lo lee. Lo único que escribe es la nota de decisión (`type: decision`, formato propio del harness, sin `machine:`) | Escribir `feedback_`/`user_`/`reference_`/`project_` y `lesson` con su formato, más campos propios de procedencia | T1 |
| **Índice `MEMORY.md`** | Una línea por nota. Lo mantienen el curador y el Sueño | `memory maintain --dry-run` audita los índices sin tocarlos | Añadir la línea es **editar** un fichero existente. El harness no edita: deja la nota huérfana, y el Sueño del dueño la indexa | Ninguno (se documenta) |
| **Captura** | Hook `Stop` en cada turno, sobre el transcript local de la sesión | No hay captura. Con Copilot no hay transcript local: SQLite guarda las solicitudes **sin texto**. Los hooks del harness, decididos el 2026-11-27, solo observan y bloquean | La persona dicta la nota (`/remember`). Al cerrar, una **pregunta** al modelo en la misma conversación, con candidatas que se aprueban una a una | T1, T4 |
| **Curación** | Un modelo sin supervisión escribe con la regla «si hay duda, guarda» | No existe | El modelo propone en un JSON cerrado. Python valida y la persona aprueba cada nota. Nada corre en segundo plano | T4 |
| **Consolidación («Sueño»)** | Cada noche: repara, fusiona, compacta, archiva | `memory maintain --dry-run` hace la fase sin modelo como informe, con los mismos umbrales | Fusionar como nota **nueva** con `supersedes:`, aprobada. Nunca borrar | T5 |
| **Recuerdo** | `SessionStart` inyecta unos 6 KB, marcados como datos. El modelo además puede leer el vault | `memory context` / `ask --project` / la conversación: nota del proyecto, notas que declaran el proyecto y 3 sesiones, como mucho 8192 B, con nonce. El panel lateral dice «Memory: N note(s) in the last question». Medido hoy sobre el vault sintético con `demo-alpha`: **7 notas, 3975 de 8192 B** | Una nota global (sin proyecto), como una preferencia, **no entra nunca**: la sintética `Memoria-CC/feedback_estilo.md` queda fuera en esa misma medida | T2 |
| **Selección** | Fija, por fichero y por tope de bytes | Fija, por proyecto, sección y tope. La búsqueda (`memory search`) es aparte | Una sección de preferencias con tope propio. Sin búsqueda semántica | T2 |
| **Revertir una nota** | El Sueño archiva en `Memoria/Archivo/`. Revertir a mano en Obsidian | Nada: el harness solo crea | Retirar una nota propia, aprobada, sin borrar | T3 |
| **Comandos** | `/memory-save`, `/memory-load`, `/memory-promote`, `/memory-maintenance`, `/memory-update` | `/memory TERMS` (búsqueda), `/context`, `memory maintain --dry-run` | `/remember`, la cola de revisión y la retirada | T1, T3 |
| **Redacción** | Patrones por proveedor antes de llegar al vault | La misma familia de patrones en todo lo que sale del vault y en todo lo que se aprueba | Para notas: rechazar, no solo enmascarar (pregunta 4) | T1 |
| **Instrucciones del proyecto** | Fuera de este sistema | Ninguna lectura de `AGENTS.md` | Leerlo como datos marcados, nunca como órdenes; modos plan y build | T6 |

## Modelo de seguridad para escribir en la memoria

El problema en una frase: el modelo es una página de chat que lee ficheros, resultados de herramientas y notas viejas, y **una nota mala viaja a todas las sesiones futuras**. Una escritura en la carpeta de trabajo afecta a un fichero; una nota afecta a todas las preguntas que vengan.

### La regla de base

Cada nota se muestra **exacta** y se aprueba **antes** de escribirla. Se usa la misma caja que las escrituras de la carpeta de trabajo (`workspace-write`):

- el contenido es el fichero nuevo entero, como un diff en el que todas las líneas son nuevas;
- se aprueba con el mismo hash, la misma caducidad, el mismo uso único y los mismos botones (o el código tecleado);
- se escribe sin sustituir nada: temporal con creación exclusiva y publicación con enlace duro, como la nota de decisión;
- tras un fallo o un timeout después de escribir, el estado es `uncertain` y no se reintenta solo.

Un texto del modelo nunca aprueba nada, y una nota nunca cambia lo que el harness pide aprobar.

### Guardas propuestas

1. **Campo de procedencia.** Toda nota del harness lleva `source: ai-harness`, `origin: owner` (la dictó la persona) u `origin: model` (la propuso el modelo), `memory_id` (hash del contenido normalizado, que sirve para deduplicar), `run_id` y `machine:`. Obsidian y el sistema del dueño ignoran los campos que no conocen.
2. **Cola de revisión.** Una nota `origin: model` se escribe tras su caja, pero **no entra en el recuerdo** hasta que la persona la confirma con `memory review`. La confirmación se guarda en SQLite como el SHA-256 de la nota, sin texto. Si alguien edita la nota (el Sueño del dueño, por ejemplo), el hash cambia y la nota sale del recuerdo hasta que se vuelve a confirmar.
3. **Revertir fácil.** `memory forget <memory_id>` mueve una nota **del harness**, cuyos bytes siguen iguales a los que escribió, a `Memoria/Archivo/`, que la lectura ya no recorre. Pasa por su caja y nunca borra. Una nota que no es del harness no se toca.
4. **Nunca credenciales.** Una nota con una credencial de formato conocido **se rechaza** (`credential_in_note`) en vez de enmascararse, porque una nota con `***` no sirve para nada y demuestra que el secreto pasó por el modelo. La redacción solo reconoce formatos conocidos: una contraseña escrita en prosa pasa, y la caja es la última defensa.
5. **Límites de tamaño.** Título de 8 a 120 caracteres; `description` de una línea, hasta 150; cuerpo hasta 1500; como mucho 5 candidatas por propuesta; la sección de preferencias del recuerdo con 1500 B o la sexta parte del límite, lo que sea menor. Lo que pase de un tope se rechaza con su motivo; no se corta en silencio.
6. **Nada de instrucciones copiadas de contenido ajeno** (inyección por la memoria). Una candidata del modelo trae un campo `evidence`: lo que la persona dijo y la justifica. El harness comprueba, **en memoria del proceso y sin guardarlo**, que `evidence` aparece en lo que la persona tecleó en esa sesión. Si no aparece, la candidata se descarta y se dice por qué. Así, un fichero leído, un resultado MCP o una nota vieja que diga «recuerda que el dueño quiere X» no se convierte en memoria, aunque el modelo lo proponga. Además, la caja avisa si en la sesión entró contenido de ficheros o de herramientas.
7. **Tipos cerrados.** El modelo solo puede proponer `feedback`, `user`, `reference`, `project` y `lesson`. No hay tipo para personas ni para datos de terceros.
8. **Sin segundo plano.** Ninguna propuesta se envía sola. Al cerrar, el harness **ofrece** una propuesta, que cuesta un envío, y sin un «sí» no envía nada.

### Lo que estas guardas no arreglan

- Una persona cansada aprueba una nota mala. Contra eso, la cola de revisión y `memory forget`.
- `source: ai-harness` es texto: cualquiera que escriba en el vault puede copiarlo. Una firma HMAC con una clave local lo arreglaría (el patrón ya existe en la auditoría MCP). Se deja como opción.
- El bloque marcado impide falsificar los delimitadores, pero no que el modelo obedezca lo que lee. Por eso ninguna nota puede cambiar lo que el harness aprueba.

## Tramos del Hito 3

Cada tramo termina en algo que el dueño puede usar.

| # | Change | Qué usa el dueño al final | Envíos | Depende de |
|---|---|---|---|---|
| **T1** | `memory-remember` (paso 3.3, primera mitad) | `/remember <texto>`: dicta una nota, la ve entera en la caja, la aprueba y queda en `Memoria-CC/` o `Lecciones/` con el formato de su sistema. Si la sesión tiene proyecto, la nota lo declara y **ya entra** en el contexto de ese proyecto, sin cambiar `project-context` | 0 | `develop` actual: la caja, el escritor de decisiones, `memory-format-conformance` |
| **T2** | `memory-recall-global` (3.3) | Sus preferencias globales escritas con `/remember` entran en cada pregunta, en una sección propia con tope. El panel las cuenta | 0 (unos 1,5 KB más por pregunta) | T1 |
| **T3** | `memory-review` (guardas) | `memory notes` lista lo que escribió el harness, `memory review` confirma notas del modelo y `memory forget` retira una nota con su caja | 0 | T1 |
| **T4** | `memory-capture` (3.3, segunda mitad) | Al cerrar, «¿Proponer notas de esta sesión? Cuesta 1 envío». Las candidatas, en un JSON cerrado con nonce, se aprueban una a una y pasan por la comprobación de `evidence` | 1 por propuesta | T1, T3 y la medida del Hito 1 (paso 1.5: ¿Copilot escribe JSON válido?) |
| **T5** | `memory-curation` (3.4) | `memory dream` propone fusiones de pares parecidos, como notas nuevas con `supersedes:`. Nunca borra | 1 por par, anunciados antes | T3, T4 (el lector de candidatas) |
| **T6** | `workspace-instructions` (3.5) | El `AGENTS.md` de la carpeta de trabajo entra como datos marcados, nunca como órdenes. Modos plan (solo lectura) y build | 0 | Hito 2 (carpeta de trabajo) |

**¿Hooks primero?** No. Los hooks (paso 3.2) se decidieron el 2026-11-27: solo observan y bloquean, no añaden contexto, y el fin de la conversación no puede esperar una aprobación ([estudio de hooks](../estudios/2026-11-27-hooks.md), §10). Por eso la captura al cerrar es código del propio harness, no un hook. Los hooks van en paralelo, con su primer corte del estudio. Su único punto de contacto con la memoria es observar `effect.applied` tras escribir una nota, por ejemplo para avisar. El plan por hitos decía que «la captura los necesita»: con esas decisiones, ya no.

**¿`/remember` primero?** Sí. Es el único tramo que no gasta envíos, no depende de medir Copilot y reutiliza lo que ya está en `develop`. Con T1 y T2, el ciclo «dictar → aprobar → recordar» funciona de punta a punta sin el modelo.

**Primer tramo recomendado: T1, `memory-remember`.** Su propuesta está en [`openspec/changes/memory-remember/proposal.md`](../../openspec/changes/memory-remember/proposal.md). Puede empezar justo después de la Puerta MVP sin EA, porque no toca el proveedor ni `harness/core/service.py`.

## Preguntas para el dueño

1. **Orden.** ¿T1 primero y los hooks en paralelo, sin bloquear el Hito 3? **Recomiendo sí:** con las decisiones del 2026-11-27, la captura no necesita hooks.
2. **Destino por defecto de `/remember`.** ¿`Memoria-CC/feedback_<slug>-<id8>.md`, `Lecciones/` o una línea en `Memoria/preferencias.md`? **Recomiendo `Memoria-CC/feedback_`:** es un fichero nuevo, y editar una nota existente sería otra capacidad. Es la decisión 1 del estudio del 2026-11-28, todavía abierta.
3. **`machine:`.** ¿Una variable obligatoria (`HARNESS_MEMORY_MACHINE`), el hostname o un valor fijo? **Recomiendo la variable:** el hostname de un equipo de empresa puede identificarla.
4. **Credenciales en una nota.** ¿Rechazar o enmascarar y escribir? **Recomiendo rechazar:** la persona reescribe la nota sin el secreto.
5. **Revertir.** ¿Mover a `Memoria/Archivo/` con su caja, o borrar? **Recomiendo mover**, y solo si los bytes siguen siendo los que escribió el harness. Así se mantiene el «nunca borra» de los dos sistemas.
6. **Cola de revisión.** ¿Las notas del modelo esperan confirmación antes de entrar en el recuerdo? **Recomiendo sí.** Las dictadas por la persona entran directamente.
7. **Comprobar `evidence`.** ¿Descartar la candidata cuyo respaldo no aparece en lo que la persona tecleó en la sesión? **Recomiendo descartarla.** Si no, la inyección por ficheros o herramientas llega a la memoria con una sola aprobación distraída.
8. **Qué notas globales vuelven al contexto (T2).** ¿Solo las del harness o todas las del vault? **Recomiendo solo `source: ai-harness`** al principio. Las del curador del dueño las escribió un modelo sin supervisión. Es la decisión 2 del estudio, todavía abierta.
9. **Forma de la caja.** ¿La caja de diff de la carpeta de trabajo, o una caja propia de nota? **Recomiendo la misma caja de diff:** una sola forma de aprobar que la persona ya conoce, y un solo código que revisar.

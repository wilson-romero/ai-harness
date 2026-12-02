# Proposal

## Why

`memory.search` (corte B de `memory-recall`) casi nunca pone la nota que responde entre los cinco primeros. Medido el 2026-12-01 en macOS, `origin/develop` = `1ca159e`, con un vault **sintético** de 3 187 notas (lecciones, decisiones, notas curadas, notas de sesión y 2 600 capturas) y 50 preguntas inventadas, pasando a `terms` las palabras que un modelo elegiría: **recall@5 = 22 %**, MRR 0,220 (en la variante con capturas que nombran las palabras de las lecciones sin su respuesta: 20 %, MRR 0,203). Por tipo de pregunta: exactas 7/7, pero acentos 0/3, paráfrasis 0/16, sinónimos 1/9, inglés→español 0/4 y español→inglés 1/8. Las causas, leídas en `harness/memory/tools.py`:

- **Todos los términos tienen que estar** (un AND): una sola palabra que el vault no tiene vacía el resultado (39 de 50 preguntas devolvieron cero filas).
- **Los acentos no se pliegan**: `configuracion` no encuentra `configuración`.
- **El orden es el número bruto de apariciones**: una captura larga que repite una palabra gana a la lección que la explica, y el desempate por `updated` más reciente favorece a las capturas, que siempre son nuevas.
- **`terms` cabe en 64 caracteres y 10 palabras**: no hay sitio para sinónimos ni traducción.

El estudio previo (misma fecha y máquina, guiones fuera del repo) midió que un BM25 calculado en cada llamada, con acentos plegados y términos en OR, llega a 62 % sin dependencias nuevas ni índice. El dueño eligió esa opción: OR de términos, orden BM25, plegado de acentos y pedir al modelo sinónimos y traducción en la misma llamada.

## What Changes

- **Cualquier término cuenta** (OR); las notas salen de la más a la menos relevante por **BM25** calculado en cada llamada sobre las notas que la búsqueda puede mostrar. Las palabras de la ruta de la nota cuentan tres veces.
- **Mayúsculas y acentos plegados** igual en la nota y en lo buscado (NFKC, sin mayúsculas, NFKD sin marcas); el fragmento muestra la línea tal como está en la nota. Un término unido con `-`, `.` o `_` (`uv.lock`) se busca entero.
- **Capturas detrás**: la puntuación de una captura cuenta 0,75 y, a igual puntuación, una nota que no es captura va antes; después `updated` (la más reciente primero) y la ruta.
- **Más sitio para buscar**: dos argumentos nuevos, `synonyms` y `translation`, acotados como `terms` (64 caracteres y patrón), y hasta **24 palabras** entre los tres. Siguen corriendo por regla, sin caja (code-mode A3-12: todo argumento acotado).
- **La línea de memoria** de las instrucciones pide mandar en **una sola** búsqueda la pregunta (o sus palabras clave si no cabe), sus sinónimos y su traducción al inglés o al español, con los topes. Instrucciones de memoria por pregunta: **2 734 → 3 054 bytes** (+320, +11,7 %), medido con el catálogo de solo `memory` y la línea de memoria.
- **Lo oculto no mueve lo visible**: lo que la búsqueda deja fuera (nombres de secreto, `Memoria/Archivo/`, preferencias con `/recall prefs off`, capturas de la sesión en curso) se quita antes de contar nada para el orden (salvo en los topes del recorrido, que ya existían: design D4).
- **El detector de credenciales mira también la línea plegada** (revisión de #81, design D7): plegar dejaba que una búsqueda corta encontrara `contraseña` en NFD, `ｐａｓｓｗｏｒｄ` o `pássword` y los mostrara; ahora se retienen en la búsqueda, la lectura, la captura, `/remember` y `/run`. Solo añade retenciones.

Resultado medido (mismo vault, mismas preguntas, `terms` tal cual): **recall@5 22 % → 62 %**, MRR 0,220 → 0,512 (con capturas trampa: 20 % → 62 %, MRR 0,203 → 0,522). Con sinónimos y traducción escritos a mano viendo las notas objetivo: 90 %, una **cota superior**, no lo que hará un modelo (ver `design.md`).

## Qué NO entra en el alcance

- **Raíces de palabras** (stemmer), **embeddings** o **búsqueda semántica**, y cualquier **índice o estado en disco**: nada de eso entra. La búsqueda semántica queda escrita como mejora futura con su disparador (`design.md`, «Trabajo futuro»; `docs/security/known-debt.md` §24).
- **Paráfrasis y preguntas en otro idioma** siguen fallando si el modelo no manda sinónimos y traducción (paráfrasis 8/16 con `terms` solos).
- **La búsqueda de la persona por CLI** (`memory search`, `/memory`): sigue pidiendo todos los términos; su capacidad `memory-search` de `openspec/specs/` no cambia.
- **La caché FTS5** para vaults grandes: escrita como deuda con su disparador (≈10 000 notas leídas por búsqueda), no se construye.
- **Capacidades vigentes:** ninguna de `openspec/specs/` se modifica. Grep del 2026-12-01 (`grep -rln "memory.search\|memory-tools" openspec/specs/`): **0** ficheros. `memory-tools` vive en el change sin archivar `memory-recall`; este change modifica su requisito «Buscar en la segunda memoria» por delta (`specs/memory-tools/spec.md`), así que se archiva **después** de `memory-recall` (y de `memory-capture`).

## Corte, riesgo, SEC y plataformas

- **Corte:** Corte 14 · Aprender en la memoria, mejora del tramo B (la búsqueda del modelo) de `memory-recall`. Hito 3, paso 3.3 del plan por hitos (`docs/plan/2026-11-27-plan-por-hitos.md`).
- **Riesgo:** **N1**. No abre ninguna superficie nueva: mismo lector confinado, mismos topes de salida, misma auditoría; cambia qué notas visibles salen primero. El riesgo nuevo es de fuga por el orden (una nota oculta que mueva las visibles), cerrado por D4 y su test.
- **SEC que cubre:** 01 (credenciales retenidas en el fragmento, también escritas con acentos combinados o ancho completo), 03 (todo sigue siendo datos), 04 (confinamiento sin cambios; lo oculto no influye en el orden), 15 (topes de argumentos, de salida y de tiempo lineal).
- **Plataformas:** puerta en macOS con el Mock y vaults sintéticos. Mismo código en Windows (sin `sys.platform` ni `os.name`; el plegado es `unicodedata`, igual en las dos); **NOT RUN** en Windows.

## Capabilities

### New Capabilities

Ninguna.

### Modified Capabilities

Ninguna de `openspec/specs/`. Delta sobre el change sin archivar `memory-recall`: `memory-tools` (el requisito «Buscar en la segunda memoria» y cuatro requisitos nuevos de orden, plegado, ocultos y tiempo), en `specs/memory-tools/spec.md`.

## Impact

- **Código:** `harness/memory/tools.py` (palabras, BM25, orden, argumentos), `harness/text/fold.py` (el plegado, nuevo), `harness/text/credential_lines.py` (mira también la línea plegada), `harness/memory/search.py` (`_snippet` acepta un peso por línea y un tope; la CLI no cambia), `harness/memory_server.py` (dos argumentos y la descripción del catálogo), `harness/memory/recall.py` (una frase en la línea de memoria).
- **Tests:** `tests/unit/test_memory_search_ranking.py` y `tests/unit/test_credential_lines_folded.py` nuevos; formas de 1 MiB plegadas en `tests/unit/test_credential_lines_linear.py`; `tests/security/test_memory_no_writes.py` admite `math` (a mano, comentado); en `tests/unit/test_memory_tools.py` cambian dos tests cuyo comportamiento cambia a propósito (AND → OR; el tope de palabras).
- **Ninguna dependencia nueva, ninguna migración, ningún código de proveedor ni de navegador.**
- **Documentación:** `docs/runbook/harness-funcional.md` («Buscar en la segunda memoria»), `SECURITY.md` (topes; lo oculto no cuenta para el orden), `docs/security/known-debt.md` (§22 instrucciones, §24 nueva).

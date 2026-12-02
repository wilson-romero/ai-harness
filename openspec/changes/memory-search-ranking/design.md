# Design

## Context

Premisas medidas el 2026-12-01 en macOS (Python 3.14.8), rama `feature/memory-search-ranking` desde `origin/develop` = `1ca159e`:

| Premisa | Medida |
|---|---|
| `memory.search` pide todos los términos, sin plegar acentos, y ordena por apariciones, `updated` desc y ruta | `harness/memory/tools.py`, `search_notes`: `all(term in folded …)`, `folded = ….casefold()`, `found.sort(…)` tres veces |
| Un argumento cuenta como acotado (corre por regla, sin caja) solo con patrón y `max_length` ≤ 64 | `harness/mcp/config.py`, `free_argument` y `BOUNDED_STRING_MAX_LENGTH = 64` |
| `terms`: 64 caracteres y 10 palabras (`QUERY_MAX_TERMS` de la CLI) | `tools._terms` |
| Instrucciones de memoria por pregunta (bucle con catálogo de solo `memory`, más la línea de memoria) | 2 388 + 346 = **2 734 bytes** (guion `instr_bytes.py` del scratchpad; `shown_loop_instructions(…, turns=6)`) |
| El recorrido lee como mucho 20 000 ficheros y, de capturas, las 2 000 más recientes | `paths.WALK_MAX_FILES`, `CAPTURE_WALK_MAX` |
| `memory-tools` no está en `openspec/specs/` | `ls openspec/specs/`: sin `memory-tools`; vive en `openspec/changes/memory-recall/` |

### Banco de pruebas

Vault **sintético** del estudio previo (generador y 50 preguntas inventadas, fuera del repo): 3 187 notas (`vault`: 33 notas objetivo, 300 notas curadas de relleno, 150 de sesión, 90 diarias, 2 600 capturas), la variante `hard` (un tercio de las capturas nombra palabras de una nota objetivo sin su respuesta) y `vault20k` (23 287 notas, casi todas capturas). Cada pregunta tiene un tipo (exacta, acento, sinónimo, paráfrasis, español→inglés, inglés→español, captura, captura antigua) y los `terms` que un modelo elegiría leyendo solo la pregunta. Tres formas de llamar: `terms` tal cual; `question` (la pregunta entera cortada a 64 caracteres); `expanded` (`terms` más `synonyms` y `translation` escritos a mano **por quien implementa, después de haber visto las notas objetivo**: cifra optimista, no una medida del modelo real). Métricas: recall@5 y MRR (sobre los 20 primeros). **Dos lecturas de las cifras** (revisión de #81): la de `expanded` (0,90) es una **cota superior**, no lo que hará un modelo; y el «antes» de `question` (0,08) mezcla dos causas, porque 9 de las 50 preguntas enteras las rechazaba el tope viejo de 10 palabras antes de buscar. Guiones y datos en el scratchpad de la sesión, nada en el repo; una porción determinista con notas y preguntas inventadas aparte es `test_the_invented_benchmark_finds_each_answer_first`.

## Goals / Non-Goals

**Goals:** que una palabra desconocida no vacíe la búsqueda; que los acentos y las mayúsculas no cuenten; que la nota que responde salga arriba y una captura larga no la entierre; que el modelo pueda mandar sinónimos y traducción en la misma llamada; todo lo que era verdad (confinamiento, nombres que nunca se leen, credenciales, `/recall off`, `/recall prefs off`, topes, auditoría) sigue siéndolo; nada oculto mueve el orden.

**Non-Goals:** raíces, embeddings, índice o caché en disco, dependencias nuevas, cambiar la búsqueda de la CLI.

## Decisions

### D1. BM25 por llamada, en OR, con acentos plegados y la ruta pesando más

**Qué.** Una nota entra si tiene **alguna** palabra buscada en su ruta, frontmatter o texto. La puntuación es BM25 (k1 = 1,2, b = 0,75; peso de una palabra `ln(1 + (N − n + 0,5)/(n + 0,5))`, con N las notas visibles y n las que la tienen), calculado en cada llamada sobre las notas que la búsqueda puede mostrar. Texto y términos se pliegan igual: NFKC, sin mayúsculas (`casefold`) y cada carácter en NFKD sin sus marcas (Mn, Mc, Me) ni caracteres invisibles de formato (Cf: un guion blando o un espacio de ancho cero dentro de una palabra), con `str.translate` y una tabla que se llena en la llamada y se tira al acabar. Plegar va **antes** de partir en palabras: una palabra son letras y dígitos (`[^\W_]+`), así que `configuración`, `configuracion` y la forma NFD son una sola palabra. Un término unido por `-`, `.` o `_` (`uv.lock`, `journal_mode`) se busca entero como texto literal, sin estar dentro de otra palabra. Las palabras vacías más comunes en español e inglés se quitan de lo buscado (salvo que no quede otra cosa). Las palabras de la ruta (sin `.md`) se cuentan **dos veces más** (`PATH_EXTRA = 2`). La fila muestra en `<matches>` cuántas veces tiene la nota los términos (sin el extra de la ruta) y el fragmento es la primera de las líneas que más peso suman: se busca hasta la primera línea con todos los términos que tiene la nota (ninguna puede pesar más) o hasta 1 000 líneas con algún término (`SNIPPET_WEIGHED_LINES`, revisión de #81; antes se pesaba cada línea de cada nota mostrada).

**Por qué.** OR + BM25 + plegado es lo que el estudio midió como mejor sin dependencias (62 %), y es lo que eligió el dueño. El peso de la ruta: en el banco `PATH_EXTRA` 1 y 2 dan lo mismo (vault: 0,62/0,513 y 0,62/0,512; hard: 0,62/0,523 y 0,62/0,522) y ambos ganan a 0 (0,58/0,500; 0,58/0,507); se eligió 2 porque en el vault sintético del repo, con 1, el índice `Memoria-CC/MEMORY-tecnico.md` (24 palabras que enlazan tres veces a la lección) salía por delante de la propia lección `reintentos-idempotentes`. El nombre de una nota de Obsidian es su título.

**Alternativas consideradas y rechazadas.** *Snowball u otro stemmer*: dependencia nueva, el dueño la excluyó. *FTS5 de SQLite como índice*: estado en disco y una copia del vault fuera del lector confinado. *Contar los identificadores también por sus piezas en la nota y en la consulta*: buscar `CANARIO-ARCHIVO-5521` encontraría cualquier nota con `archivo`, y los tests que comprueban que un marcador oculto no sale (`rows == []`) dejarían de decir algo. *Una sola cadena `terms` más larga*: deja de estar acotada (más de 64) y la búsqueda pediría caja (D2). *Un peso extra del título (`# …`)*: medido y rechazado (D6).

**Impacto.** Spec `memory-tools`: «Buscar en la segunda memoria» (modificado), «Mayúsculas y acentos no cuentan», «El orden de los resultados».

### D2. `synonyms` y `translation`, y una frase en las instrucciones

**Qué.** Dos argumentos opcionales nuevos con el mismo patrón y los mismos 64 caracteres que `terms`; entre los tres, como mucho 24 palabras distintas (contadas tras plegar, antes de quitar las vacías); más es `bad_arguments` sin recorrer nada. La descripción del catálogo pasa a «notes of the second memory with any of the words, best first: layer, path and id of each», y la línea de memoria de D7 de `memory-recall` gana una frase: «En una sola búsqueda: la pregunta o sus palabras clave en terms, sinónimos en synonyms y su traducción (inglés o español) en translation.»

**Por qué.** Una búsqueda por palabras no entiende paráfrasis ni otro idioma; el modelo sí puede dar sinónimos y traducción. Con ellos el banco pasa de 62 % a 90 % (optimista, ver Context). Hacerlo en una llamada ahorra vueltas del bucle (cada una son segundos con Copilot). Tres cadenas de 64 mantienen todos los argumentos acotados (`free_argument` = None), así que la búsqueda sigue corriendo por regla. Son tres de 64 **en lugar de una de 192** solo por esa regla (una lectura corre sin caja cuando ningún argumento pasa de 64 caracteres). El riesgo de tener tres es bajo: los argumentos no salen del equipo (la búsqueda es local; lo que vuelve al proveedor son las filas, con sus topes), y la fila de auditoría de la llamada (`tool_calls`) guarda solo `args_hmac` y `args_bytes`, nunca el texto.

**La frase, con los topes** (revisión de #81): pedía «la pregunta … en terms», pero una pregunta de más de 64 caracteres o 24 palabras se rechaza con `bad_arguments` y cuesta una vuelta. Ahora dice los topes y qué hacer entonces: «En una sola búsqueda (64 caracteres por campo, 24 palabras en total): la pregunta, o sus palabras clave si no cabe, en terms, sinónimos en synonyms y su traducción (inglés o español) en translation.» Un test ata los números del texto a las constantes.

**Alternativas consideradas y rechazadas.** *Subir `BOUNDED_STRING_MAX_LENGTH`*: afloja la regla para todas las herramientas de la lista local. *Una lista de cadenas*: `lines` es texto libre para la regla. *Dejar el texto solo en la descripción*: la descripción tiene un tope de 120 caracteres y la regla de «una sola llamada» no cabe con lo demás.

**Impacto.** Spec `memory-tools`: «Buscar en la segunda memoria» (escenarios «Términos de más» y «La traducción en la misma llamada»). Instrucciones: **2 734 → 3 054 bytes** por pregunta (+320: dos argumentos en la línea del catálogo, 116 bytes, y la frase, 204; los topes de la frase son 61 de ellos).

### D3. Las capturas cuentan tres cuartos, y van detrás a igual puntuación

**Qué.** `CAPTURE_WEIGHT = 0,75` multiplica la puntuación de una nota que `capture.is_capture` reconoce. El orden es: puntuación (redondeada a 9 decimales) desc, una captura después de una nota que no lo es, `updated` desc, ruta asc; ordenaciones estables.

**Por qué.** Una captura es material bruto de una conversación: puede nombrar las palabras de una lección sin su respuesta (el vault `hard` tiene un tercio así). La regla es pequeña y explícita: una captura tiene que ser un tercio más relevante que una nota curada para pasarla, y si no, va detrás; una captura que tiene claramente más de lo buscado sigue ganando (las preguntas cuya respuesta está en una captura siguen en 2/2). Medido (recall@5 / MRR, `terms`): con 1,0, vault 0,62/0,511 y hard 0,58/0,470; con **0,75**, 0,62/0,512 y 0,62/0,522; con 0,5, igual que 0,75 (0,62/0,513 y 0,62/0,523). Se elige el valor más suave que ya da toda la ganancia. Sin el desempate de la fecha por delante, una captura nueva ya no gana a una lección vieja a igual texto.

**Alternativas consideradas y rechazadas.** *Solo el desempate*: las puntuaciones casi nunca empatan, no arregla la captura larga (el test de la captura larga falla con peso 1,0). *0,5*: misma cifra que 0,75 en el banco, pero esconde más una captura buena. *Excluir capturas*: tres preguntas del banco solo las responde una captura.

**Impacto.** Spec `memory-tools`: «Capturas detrás y empates estables».

### D4. Lo oculto se quita antes de contar nada

**Qué.** El recorrido deja fuera, **antes** de contar palabras, lo que la búsqueda no puede mostrar: nombres que nunca se leen (`denied_name` y la lista de la carpeta de trabajo), lo que el lector salta (`Memoria/Archivo/`, enlaces, ocultos, demasiado grande), las preferencias comprobadas con `/recall prefs off` y las capturas de la sesión en curso. N, el largo medio y cuántas notas tienen cada palabra salen solo de las notas visibles; también el peso que elige la línea del fragmento.

**Por qué.** En BM25 el peso de una palabra baja con cada nota que la tiene. Si una preferencia oculta contara, buscar `zorvex quilmar` con y sin ella daría otro orden, y el orden diría si alguna preferencia oculta tiene `zorvex`: la cifra «N preference(s) omitted» se haría un oráculo a través del orden (la revisión de #73, N2, ya cerró el de la cifra). Contando solo lo visible, las filas son idénticas byte a byte con la nota oculta y sin ella.

**La excepción: los topes del recorrido** (revisión de #81; ya existía antes de este change). El recorrido elige qué ficheros lee antes de abrir ninguno: las 2 000 capturas más recientes por nombre (`CAPTURE_WALK_MAX`) y como mucho 20 000 ficheros (`WALK_MAX_FILES`). Cualquier nota que el recorrido acepta y la búsqueda luego oculta (una captura de la sesión en curso, un nombre de secreto, un nombre de la lista cerrada de la carpeta de trabajo o una preferencia comprobada con `/recall prefs off`; la sesión de una captura solo está en su frontmatter) ocupa una de esas plazas, así que en el tope puede dejar fuera una nota visible más antigua; la cola lo dice («N older capture(s) left out», «the vault walk stopped at …»). Dentro de lo que se recorre, lo oculto no mueve nada. Los tests `test_at_the_capture_cap_a_hidden_capture_still_takes_a_slot` y `test_at_the_file_cap_a_hidden_note_still_takes_a_slot` (nombre de secreto, lista cerrada de la carpeta de trabajo, preferencia con `/recall prefs off`) fijan esta conducta; un fichero con más de un enlace duro lo salta el recorrido y no ocupa plaza. **No se cambia:** que los topes cuenten solo lo visible obligaría a abrir y leer el frontmatter de capturas que el recorrido nunca abre, sin tope de coste; lo que revela es poco (que hay al menos una captura oculta más reciente, cosa que la cabecera ya cuenta) y solo en un vault que llega al tope.

**Alternativas consideradas y rechazadas.** *Contar todo el vault y ocultar al mostrar*: la fuga descrita. *Añadir ruido al orden*: no determinista y no la cierra. *Que los topes cuenten solo lo visible*: ver la excepción.

**Impacto.** Spec `memory-tools`: «Lo oculto no mueve lo visible»; `SECURITY.md`.

### D5. Coste: lineal, sin índice, y su disparador

**Qué.** Cada búsqueda lee y cuenta todas las notas que recorre (como antes) más el plegado, una cuenta de palabras (`re.findall` y `Counter`, en C) y, por identificador buscado, una búsqueda literal. Las expresiones son lineales: palabras con `[^\W_]+`; los términos de la consulta con un *look-behind* que solo empieza donde empieza una palabra y repeticiones posesivas (sin ese *look-behind*, una línea de un megabyte sin separadores sería cuadrática: es el fallo que tuvo el detector de credenciales).

**Medido** (Mac de desarrollo, una búsqueda tras otra, mediana de 5 consultas, notas que no son capturas para que el tope de 2 000 capturas no recorte): 3 000 notas, **0,29 s** (antes 0,24 s); 20 000 notas, **2,43 s** (antes 1,84 s): lineal, +25 % sobre la búsqueda anterior. El vault del estudio de 23 287 notas lee solo unas 2 600 más las 2 000 capturas más recientes: mediana 0,76 s (antes 0,64 s) en el banco. Con 23 000 notas que no son capturas el recorrido para en 20 000 y lo dice. **El fragmento** (revisión de #81): 20 notas de 330 000 líneas cada una tardaban 14,7 s (4,7 s antes del change) porque se pesaba cada línea; con la parada y el tope de D1, 5,4 s, y 5,6 s cuando la mejor línea es la última (4,7 s antes); 4 notas con 24 términos, 4,6 s → 1,2 s. Test `test_a_search_over_notes_of_many_lines_stays_within_its_bound`.

**Por qué no un índice.** El dueño lo excluyó; con miles de notas medio segundo es poco frente a una vuelta de Copilot (7–15 s). **Disparador** de la caché FTS5 (fuera de alcance): hacia 10 000 notas leídas por búsqueda (≈1,2 s). Anotado en `known-debt.md` §24.

**Impacto.** Spec `memory-tools`: «Una búsqueda acotada en tiempo».

### D6. Forma de la consulta y peso del título (revisión con datos de otro banco)

**Qué.** El coordinador trajo una medida de otro motor BM25/OR sobre el mismo banco: 0,56 con 2–3 palabras clave y 0,72 con la pregunta entera. Medido aquí (la pregunta cortada a 64 caracteres, palabras vacías quitadas): vault `terms` 0,62/0,512 frente a `question` 0,64/0,532; hard 0,62/0,522 frente a 0,62/0,538. La pregunta entera mejora los sinónimos (7/9 frente a 5/9) y pierde inglés→español (1/4 frente a 2/4). Por eso la frase de D2 dice «la pregunta o sus palabras clave» en `terms`: la pregunta cabe en 64 caracteres en 46 de 50 casos del banco. **El título (`# …`) con peso propio, medido y rechazado:** contarlo 1 vez más sube el MRR una centésima (vault `terms` 0,512 → 0,520, hard 0,522 → 0,532, `question` 0,532 → 0,541 y 0,538 → 0,549) y el recall@5 solo en hard `question` (0,62 → 0,64, una pregunta); contarlo 2 veces más baja el recall@5 con `terms` (0,62 → 0,58). Con 50 preguntas eso es el puesto de una o dos: no justifica una regla más. La ruta, que en Obsidian es el título, ya pesa (D1). El texto entero de la nota (frontmatter incluido) y la ruta se siguen comparando, como antes. **Plegar antes de partir:** otro motor partía las palabras en las letras que no son ASCII (`configuración` en tres trozos); aquí se pliega primero y se parte solo en lo que no es letra ni dígito (test `test_accents_are_folded_before_the_text_is_split_into_words`, que también encontró el guion blando y el espacio de ancho cero, ahora quitados al plegar).

**Impacto.** La frase de la línea de memoria (D2).

### D7. El detector de credenciales mira la línea también plegada (revisión de #81)

**Qué.** El plegado vive en `harness/text/fold.py` y lo usan la búsqueda y el detector. `credential_line` mira una línea que no es ASCII tal como está escrita y, si no la retiene, también plegada (NFKC, sin marcas ni caracteres de formato; con las mayúsculas, y además sin ellas cuando eso crea letras nuevas, como `ß` → `ss`). Se retiene si parece una credencial escrita **o** plegada.

**Por qué.** Al plegar, una búsqueda corta (`contraseña`, `password`) encontraba líneas que el detector leía solo tal como están: `contraseña` con la `ñ` en dos puntos de código, `ｐａｓｓｗｏｒｄ` en ancho completo, `pássword` con un acento combinado. La fila mostraba la línea entera con «0 credential(s) withheld». `memory.read` ya las mostraba antes de este change. Arreglarlo en el detector cubre a todos los que lo usan: búsqueda, lectura, captura, `/remember` y la salida de `/run`.

**Solo añade.** El detector de antes se llama primero y su «sí» gana siempre, y una línea ASCII nunca se pliega, así que plegar no puede sacar a la luz una línea que antes se retenía. **Comparado** con el detector de `origin/develop` sobre las 89 684 líneas distintas de los ficheros del repo y seis variantes de cada una (NFD, ancho completo, acentos sobre las vocales, guiones blandos, espacio de ancho cero junto a `:` y `=`, `ss` como `ß`): 448 607 líneas, **0** retenidas antes y mostradas ahora. Retenidas de nuevo: 7 líneas originales (de 17 250 que no son ASCII) y 1 475 variantes. Las 7 son documentación con un ejemplo (`PGPASSWORD=…`, `Secretos: contraseñas, …`, `**Qué:** … (\`paraphrase-multilingual-MiniLM-L12-v2\`…`), y el detector de antes ya retiene el mismo texto escrito en ASCII (`PGPASSWORD=...`, `Secrets: passwords, …`, `**What:** …`): son las reglas de siempre, ahora también con acentos, no un fallo nuevo del plegado. La prosa corriente con acentos no se retiene (test `test_ordinary_prose_with_accents_is_not_withheld`).

**Límites que quedan** (segunda revisión de #81, `known-debt.md` §24): no hay tabla de letras parecidas (una palabra clave en una forma que NFKC pliega más letras cirílicas en otra parte de la línea, una combinación artificial, pasa); una fila de tabla Markdown `| contraseña | <valor> |` no se retiene (ya pasaba antes; para su propio change del detector).

**Coste.** Lineal: cada forma es una pasada de `unicodedata` y una de las reglas, solo en líneas que no son ASCII; la constante sube hasta ≈3,7× en texto que no es ASCII (1,29 s frente a 0,35 s con una línea de 1 MiB, medido en la revisión). Los tests de 1 MiB del detector suman formas con marcas densas, ancho completo, NFD, `ß`, guiones blandos y un carácter que NFKC multiplica por 18; las nuevas tardan como mucho ≈1,1 s (por la captura), con el tope de 5 s.

## Risks / Trade-offs

- [Una búsqueda en OR devuelve muchas notas con una palabra común] → BM25 las deja abajo y la salida sigue en 20 filas y 4 KiB; la cabecera dice cuántas más hay.
- [El modelo no manda sinónimos ni traducción] → la búsqueda sigue funcionando con `terms` (62 %); la diferencia hasta 90 % depende del modelo. **Sin medir con Copilot real.**
- [Un término unido con `-` no encuentra la misma idea escrita con espacios] → límite aceptado; el modelo puede mandar las palabras sueltas en `synonyms`.
- [Sin raíces: `reintento` no encuentra `reintentos`] → límite aceptado, se dice en el runbook y en `known-debt.md` §24.
- [Chino o japonés sin espacios: una frase entera es una sola «palabra»] → `東京` ya no encuentra `東京タワー` (la búsqueda vieja buscaba subcadenas). Límite aceptado y anotado en `known-debt.md` §24; partir esas escrituras pediría un segmentador (una dependencia).
- [El orden por puntuación depende de un logaritmo] → se redondea a 9 decimales antes de ordenar y los empates van por reglas fijas: el mismo orden en macOS y Windows salvo un empate en el último decimal, que no se ha visto.
- [Una captura antigua fuera de las 2 000 más recientes no se busca] → sin cambios (memory-capture, M2): la pregunta de captura antigua del banco sigue en 0/1 por eso, no por el orden.

## Trabajo futuro (no en este change): búsqueda semántica

- **Qué:** opcional y apagada por defecto, fusionada con el orden por palabras; un modelo multilingüe pequeño en local (`paraphrase-multilingual-MiniLM-L12-v2`, ≈1 GB de RAM; `jina-embeddings-v2-base-es`, ≈2,3 GB, el mejor en español e inglés) con onnxruntime y numpy; sin base de datos vectorial (ChromaDB fue lo peor medido y no aporta con unos miles de notas).
- **Por qué no ahora:** primero las palabras. En el estudio, sobre un vault **sintético** y en **una sola máquina**, recall@5: actual 20 %, BM25 62 %, MiniLM 74 %, MiniLM fusionado con palabras 84 %, jina 90 %.
- **Disparador:** tras este change, 30 o más preguntas reales de la persona con recall@5 por debajo de ≈75 %, o más de ≈1 de cada 4 búsquedas que necesitan otra vuelta.
- **Condiciones:** el índice es una caché desechable en el directorio de datos, nunca en el vault sincronizado; se construye solo con notas que acepta el lector confinado, con las líneas de credenciales retenidas antes; cada resultado se vuelve a leer por el lector confinado; `/recall off` no lo consulta; el texto de una nota nunca va a un servicio de embeddings externo; el modelo se descarga una sola vez.

## Migration Plan

Sin migración ni datos. Revertir es revertir el commit. Este change se archiva después de `memory-recall` y `memory-capture` (su delta modifica un requisito de `memory-tools`).

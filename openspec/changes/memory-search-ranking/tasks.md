# Tasks

Leyenda: **oráculo** = qué dice SÍ; **control negativo** = la mutación con la que ese oráculo tiene que decir NO antes de marcar la tarea; **recibo** = lo que se pega aquí al marcarla. Sin recibo, no se marca `[x]`. Rama `feature/memory-search-ranking` desde `origin/develop` = `1ca159e`. Fechas en hora de Bogotá.

## 0. Diseño

- [x] 0.1 Premisas medidas (tabla «Context» del design): el AND, el plegado, el orden, el tope de 64 de los argumentos acotados, los bytes de instrucciones, el recorrido. Oráculo: líneas citadas y el guion `instr_bytes.py`. **Recibo:** tabla «Context»; 2 734 bytes antes.
- [x] 0.2 Banco «antes» con el vault sintético del estudio y sus 50 preguntas (guion `bench.py` del scratchpad, sobre una exportación de `origin/develop`). Oráculo: cifras por tipo. **Recibo:** vault `terms` recall@5 0,22, MRR 0,220 (exactas 7/7, acento 0/3, paráfrasis 0/16, sinónimo 1/9, es→en 1/8, en→es 0/4, captura 2/2, captura antigua 0/1); hard 0,20 / 0,203; `question` 0,08 / 0,080; vault20k 0,22 / 0,220.
- [x] 0.3 `openspec validate memory-search-ranking --strict`. Oráculo: código 0. **Recibo:** `Change 'memory-search-ranking' is valid` (con el aviso informativo de que el delta MODIFIED se archiva después de `memory-recall`).

## 1. Tests primero (rojo)

- [x] 1.1 `tests/unit/test_memory_search_ranking.py`: acentos en los dos lados (también NFD), una palabra desconocida, más términos ganan, la palabra rara manda, identificador entero, la captura larga contra la lección, a igual texto la curada primero, la captura claramente mejor gana, empates estables, sinónimos y traducción, tope de 24 palabras y de 64 caracteres por campo antes del recorrido, el servidor pasa los campos, todos los argumentos acotados, una nota oculta (cuatro razones) no cambia las filas, tiempo lineal con un megabyte hostil, 2 000 notas en tiempo, y la porción inventada del banco. Oráculo: fallan por lo que falta. **Recibo:** con solo `SEARCH_MAX_TERMS` añadido, `32 failed, 405 passed` (`test_memory_search_ranking.py` y `test_memory_tools.py`): `TypeError … unexpected keyword argument 'synonyms'` (10), filas vacías por el AND (unknown word, hidden, benchmark), la captura primero en «captura larga» y «a igual relevancia», `{'limit', 'terms'}` en el catálogo, `_words` inexistente. Pasaban ya (sin depender del orden nuevo): empates por fecha y ruta, la captura claramente mejor.
- [x] 1.2 `tests/unit/test_memory_tools.py`: dos tests cambian a propósito: `test_every_term_must_be_there` pasa a `test_no_term_in_the_vault_finds_nothing` (OR), y «Términos de más» pasa a 25 palabras de una letra. Oráculo: el resto del fichero sin tocar sigue en verde. **Recibo:** el diff solo toca esos dos.

## 2. Implementación

- [x] 2.1 `harness/memory/tools.py`: plegado, palabras e identificadores, BM25 sobre lo visible, peso de capturas y ruta, orden estable, `synonyms`/`translation`, fragmento por peso. `harness/memory/search.py`: `_snippet` con un peso opcional (la CLI sin cambios). `harness/memory_server.py`: los dos argumentos acotados y la descripción. `harness/memory/recall.py`: la frase. Oráculo: 1.1 y 1.2 en verde. **Recibo:** `563 passed` (antes de los tests añadidos tras los mutantes) en los ficheros de memoria (`test_memory_search_ranking.py`, `test_memory_tools.py`, `test_memory_tools_shell.py`, `test_memory_capture_shell.py`, `test_capture_walk.py`, `test_memory_recall_shell.py`, `test_memory_search.py`).
- [x] 2.1b La lista de módulos que `harness/memory/` puede importar (`tests/security/test_memory_no_writes.py`, `ALLOWED_MODULES`) se amplía **a mano** con `math` (el logaritmo de BM25: aritmética, sin entrada ni salida). Oráculo: el test de estructura. **Recibo:** la primera batería completa dio `1 failed` justo ahí (`harness/memory/tools.py:27: import math`); con `math` en la lista y su comentario, `tests/security/`: `328 passed`.
- [x] 2.2 Constantes medidas, no supuestas: `CAPTURE_WEIGHT` ∈ {1,0; 0,75; 0,5} × `PATH_EXTRA` ∈ {0; 1; 2} sobre vault y hard, `terms` y `expanded`. Oráculo: tabla en D1 y D3. **Recibo:** elegido 0,75 y 2 (D1, D3).
- [x] 2.3 Mutantes, cada uno solo en una copia del árbol (guion `mutants.py` del scratchpad), contra `test_memory_search_ranking.py`, `test_memory_tools.py`, `test_memory_tools_shell.py`, `test_memory_capture_shell.py` y `test_capture_walk.py`. Control negativo de 1.1. **Recibo** (mutante → test que lo mata):
  - M1 sin plegar acentos → `test_an_accent_is_not_needed_on_either_side` (3 casos), `test_the_snippet_keeps_the_note_as_written`.
  - M2 todos los términos (AND) → `test_one_unknown_word_does_not_empty_the_search`, `test_a_note_with_more_of_the_terms_goes_first`, `test_synonyms_and_translation_are_searched_with_the_terms` y 10 más.
  - M3 sin normalizar por largo → `test_a_long_note_does_not_win_by_repeating_a_word`, `test_a_long_capture_repeating_a_word_does_not_beat_a_short_lesson`.
  - M4 sin rareza (peso 1) → `test_a_rare_term_weighs_more_than_a_common_one`.
  - M5 captura con peso 1 → `test_a_capture_counts_three_quarters`, `test_a_long_capture_repeating_a_word_does_not_beat_a_short_lesson`.
  - M6 sin el desempate de capturas → `test_on_an_exact_tie_the_capture_goes_after`.
  - M7 las notas ocultas cuentan para N, el largo medio y la rareza (sin mostrarse) → `test_a_hidden_note_changes_neither_the_order_nor_the_rows[preferences-off]` y `[own-session-capture]` (un nombre de secreto y lo archivado se quitan antes de leerlos: no hay mutante que los cuente sin leerlos).
  - M8 identificadores partidos → `test_an_identifier_is_matched_whole`, `test_the_archive_is_never_searched`, `test_a_denied_name_is_never_searched` y 3 más.
  - M9 una expresión que retrocede (`[^\W_]+(?:[-._][^\W_]+)+` sobre el texto) → `test_the_words_of_a_huge_line_are_found_in_linear_time`: la ejecución no termina en 600 s.
  - M10 `translation` ignorado → `test_synonyms_and_translation_are_searched_with_the_terms`, `test_the_server_passes_synonyms_and_translation`, `test_bad_fields_are_refused_before_the_walk[given2]`.
  - M11 la ruta sin peso extra → `test_one_unknown_word_does_not_empty_the_search`.
  - M12 sin tope de palabras → `test_bad_fields_are_refused_before_the_walk[given0]`, `test_bad_terms_are_refused_before_the_walk[…]`.
  - M13 la línea del fragmento sin plegar → `test_the_snippet_keeps_the_note_as_written`.
  - M14 el servidor no pasa `synonyms` → `test_the_server_passes_synonyms_and_translation`.
  - M15 sin quitar los caracteres de formato → `test_accents_are_folded_before_the_text_is_split_into_words` (guion blando y espacio de ancho cero).
  - La primera pasada dejó vivos M3, M4, M5 y M6 (el peso de la ruta tapaba la captura y la rareza; un empate exacto no se da con 0,75): se añadieron `test_a_long_note_does_not_win_by_repeating_a_word` y los dos tests de `_rank`, y la ruta de las notas de esos tests dejó de llevar la palabra buscada; segunda pasada, los quince muertos.
- [x] 2.4 Sin código condicionado por plataforma. Oráculo: `grep -n "sys.platform\|os.name" harness/memory/tools.py harness/memory/search.py harness/memory_server.py` vacío y `tests/unit/test_portability.py` en verde. **Recibo:** `grep` con código 1 (nada); `test_portability.py` en verde dentro de 4.1.

## 3. Medidas

- [x] 3.1 Banco «después». Oráculo: mismas preguntas y vaults que 0.2. **Recibo:** vault `terms` 0,62 / 0,512 (acento 3/3, exactas 7/7, paráfrasis 8/16, sinónimo 5/9, es→en 4/8, en→es 2/4, captura 2/2, captura antigua 0/1: fuera de las 2 000 capturas que se recorren); hard `terms` 0,62 / 0,522; vault `question` 0,64 / 0,532, hard 0,62 / 0,538; `expanded` (optimista) vault 0,90 / 0,863, hard 0,90 / 0,847; vault20k `terms` 0,56 / 0,496.
- [x] 3.2 Tiempo. Oráculo: mediana de 5 búsquedas sobre notas que no son capturas (guion `scale.py`). **Recibo:** 3 000 notas 0,29 s (antes 0,24 s); 20 000 notas 2,43 s (antes 1,84 s): lineal. Banco vault p50 0,46 s (antes 0,37 s), vault20k p50 0,76 s (antes 0,64 s). Disparador de la caché FTS5 en `known-debt.md` §24.
- [x] 3.3 Bytes de instrucciones. Oráculo: `instr_bytes.py`. **Recibo:** 2 734 → 2 993 (+259); con los topes en la frase (5.5), 3 054 (+320).

## 4. Cierre

- [x] 4.1 La batería sin Edge: `uv run pytest -m "not edge" -q -p no:cacheprovider`. Oráculo: la última línea del resumen. **Recibo:** primera pasada `1 failed, 5145 passed` (la lista de módulos, 2.1b); tras arreglarlo, `5146 passed, 3 skipped, 301 deselected in 838.44s (0:13:58)`. Tras fusionar `origin/develop` (`34b8b1b`): `5283 passed, 3 skipped, 301 deselected in 933.67s (0:15:33)`. Tras la revisión de #81 (sección 5): `5360 passed, 3 skipped, 301 deselected in 945.45s (0:15:45)`. Tras la segunda revisión y la fusión de #80 (sección 6): `5409 passed, 3 skipped, 301 deselected in 981.15s (0:16:21)`.
- [x] 4.2 Documentación: runbook («Buscar en la segunda memoria»), `SECURITY.md` (topes; lo oculto no cuenta para el orden), `known-debt.md` (§22 bytes, §24 nueva con la búsqueda semántica futura). Oráculo: `uv run python scripts/check_public_safety.py <ficheros>` con código 0. **Recibo:** `public-safety: PASS` sobre los 15 ficheros del cambio, código 0.
- [ ] 4.3 Demo del corte (la reproduce Wilson): con Copilot real y su vault, la receta de 5 pasos del runbook («Buscar en la segunda memoria»), mirando en `/detail N` que el plan de `memory.search` lleva `synonyms` y `translation` en la misma llamada y que la nota sale primera. Evidencia: la línea del plan y la respuesta, con sus palabras. Estado: **NOT RUN**.

## 5. Revisión independiente de #81 (en `7c655cd`, tras fusionar `origin/develop` en `34b8b1b`)

- [x] 5.1 Credencial plegada (debería arreglarse, seguridad). Tests primero (`tests/unit/test_credential_lines_folded.py`: las tres reproducciones en el detector, la búsqueda, la lectura, la captura y `/remember`; vistos fallar, 24), después `harness/text/fold.py` compartido y `credential_line` = escrita **o** plegada (design D7). Oráculo: diferencial contra el detector de `origin/develop`. **Recibo:** 448 607 líneas (89 684 distintas del repo y seis variantes de cada una): 0 retenidas antes y mostradas ahora; nuevas retenidas, 7 líneas del repo (de 17 250 no ASCII), todas con el mismo veredicto que el detector viejo da a su forma ASCII, y 1 475 variantes. Formas de 1 MiB plegadas en `test_credential_lines_linear.py`: todas bajo 5 s (la más lenta ≈1,1 s).
- [x] 5.2 Lo oculto en los topes del recorrido (nota). Oráculo: tests que fijan la conducta. **Recibo:** `test_at_the_capture_cap_a_hidden_capture_still_takes_a_slot` y `test_at_the_file_cap_a_secret_named_note_still_takes_a_slot`; excepción escrita en `SECURITY.md`, design D4, el requisito «Lo oculto ocupa plaza en los topes del recorrido» y `known-debt.md` §24.
- [x] 5.3 Coste del fragmento (nota). Oráculo: guion de la revisión (`timing.py`) y uno propio con la mejor línea al final. **Recibo:** 20 notas de 330 000 líneas, 14,7 s → 5,4 s (4,7 s en develop); con la mejor línea al final, 5,6 s (4,7 s en develop); 4 notas con 24 términos, 4,6 s → 1,2 s. Tests: parada, tope de líneas y 4 notas en menos de 5 s.
- [x] 5.4 Mutantes vivos de la revisión. **Recibo:** M14 (`test_stop_words_are_dropped_from_a_search_with_other_words`), M17 (`test_the_snippet_is_the_line_that_weighs_most`), M18 (`test_an_identifier_is_not_found_inside_a_longer_word`), M20 (`test_the_matches_of_a_row_do_not_count_the_path_extra`): muertos.
- [x] 5.5 Topes en la frase y documentación (`SECURITY.md`: tres de 64 en lugar de uno de 192; la cota superior de 0,90; el «antes» de `question` con 9 de 50 rechazadas por el tope viejo; el hueco CJK). **Recibo:** `test_the_instructions_state_the_caps_the_search_refuses_past`; 3 054 bytes.
- [x] 5.6 `memory-curator` D13 y «Lo curado va antes que lo crudo» sobre el orden BM25 (captura 0,75; resumen 1,0 propuesto, a medir en su rebanada D2). **Recibo:** `openspec validate memory-curator --strict` válido.
- [x] 5.7 Mutantes de los arreglos (guion `mutants2.py` del scratchpad, cada uno solo). **Recibo:** N1 sin plegar en el detector, N2 sin la forma con mayúsculas, N3 sin la forma sin mayúsculas, N4 plegado con Cf, N5 sin NFKC (vivo al principio; muerto con `ℌello`), N6 plegado con marcas, N7 sin parada, N8 sin tope de líneas, N9 `most = 0`, N11 frase sin topes: muertos. N10 (sin la prueba de subcadena) es equivalente: solo cambia el tiempo, nunca el resultado.

## 6. Segunda revisión de #81 (en `7dd6627`: aprobada con arreglos pequeños)

- [x] 6.0 Fusionar `origin/develop` (#80) en `20c24f5`. **Recibo:** un conflicto en `known-debt.md`: el §23 de develop se queda, el de este change pasa a §24 y sus referencias se renumeran.
- [x] 6.1 La excepción de los topes, dicha en general («cualquier nota que el recorrido acepta y la búsqueda luego oculta») en `SECURITY.md`, el requisito, el design D4 y `known-debt.md` §24. **Recibo:** `test_at_the_file_cap_a_hidden_note_still_takes_a_slot` con nombre de secreto, lista cerrada de la carpeta de trabajo (`A/credentials.md`) y preferencia con `/recall prefs off`: 3 filas → 2.
- [x] 6.2 El runbook dice el tope de 1 000 líneas del fragmento.
- [x] 6.3 Mutante vivo `any` → `all` en la prueba de subcadena. **Recibo:** `test_a_line_with_only_one_of_the_terms_is_a_snippet` lo mata (N12 en `mutants2.py`).
- [x] 6.4 Deuda sin código (`known-debt.md` §24, design D7): sin tabla de letras parecidas; filas de tabla Markdown sin retener; constante del detector hasta ≈3,7× en texto no ASCII.


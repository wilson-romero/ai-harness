# Tasks

Leyenda: **oráculo** = qué dice SÍ; **control negativo** = la mutación con la que ese oráculo tiene que decir NO antes de marcar la tarea; **recibo** = lo que se pega aquí al marcarla. Sin recibo, no se marca `[x]`. Cada grupo empieza por sus tests, en rojo, antes del código. Rama `feature/memory-capture` desde `develop` = `ad4d3c7`.

## 0. Diseño

- [ ] 0.1 Premisas medidas (tabla «Context» del design): el `memoria-capture.sh` del dueño en `92b19ea`, el escritor del vault, la lista blanca, el fin de un turno, el bloque del proyecto. Oráculo: líneas citadas y `grep`.
- [ ] 0.2 `openspec validate memory-capture --strict`. Oráculo: código 0.

## 1. Lo puro: nombre, carpeta y nota (`harness/memory/capture.py`)

- [ ] 1.1 Tests primero (rojo): `tests/unit/test_memory_capture.py`: forma del nombre y de la carpeta (D1), frontmatter y secciones (D2), limpieza y retención (D3), topes medidos tras escapar (D5), CRLF, texto hostil (frontmatter, `---`, `#`, `[[`, rutas). Oráculo: fallan por lo que falta.
- [ ] 1.2 `capture.py`. Oráculo: 1.1 en verde. **Control negativo:** sin retención por línea; sin escapar; tope medido antes de escapar.

## 2. El camino de escritura (`write_capture`)

- [ ] 2.1 Tests primero (rojo): `tests/unit/test_capture_writer.py`: escribe en `projects/P/sessions/` y `daily/`, crea solo `sessions/`/`daily/`, rechaza un enlace en cada parte, otra mayúscula, un proyecto que no existe, un nombre que no es de captura, un nombre ocupado (`conflict`, sin cambiar el existente), un vault de solo lectura; dos escritores a la vez. Oráculo: rojo por lo que falta.
- [ ] 2.2 `decisions.write_capture` y `_publish` con la carpeta esperada. Oráculo: 2.1 en verde y los tests del escritor de siempre (`test_decision_writer.py`) en verde.
- [ ] 2.3 Estructura: `tests/security/test_memory_no_writes.py` estrechado a mano (tablas de primitivas por función con `write_capture`) y `tests/security/test_memory_capture_structure.py` nuevo (solo `capture_flow` llama a `write_capture`, una vez; solo `conversation._capture` llama a `capture_flow`; la carpeta solo sale de `capture_folder`). **Control negativo:** un segundo `os.mkdir` en `write_capture`, una llamada a `write_capture` desde otro módulo, una carpeta tercera en `capture_folder`.

## 3. El flujo (`harness/capture_flow.py`) y la migración 023

- [ ] 3.1 Tests primero (rojo): interruptores (entorno, sesión, máquina, sin vault), topes por sesión y día, fila sin texto, nunca lanza, un código por fallo. Oráculo: rojo por lo que falta.
- [ ] 3.2 `023_memory_captures.sql`, `capture_flow.py`, la columna en `Session` y el repositorio. Oráculo: 3.1 en verde; los recuentos de migraciones al día.

## 4. La conversación

- [ ] 4.1 Tests primero (rojo): `tests/unit/test_memory_capture_shell.py`: un turno de chat y uno del agente capturados, traza (lectura, escritura, orden con su código), solo completados (caja rechazada, incierto, Ctrl+C), `/workspace send off`, adjunto, `/capture`, línea al abrir, `/status`, `/context`, vault de solo lectura con un aviso, enlace en `sessions`, eco en el bloque del proyecto, ataque de preferencia, búsqueda desde otra sesión y desde la misma. Oráculo: rojo por lo que falta.
- [ ] 4.2 `loop_flow` devuelve respuesta y traza; `conversation._capture`, `/capture`, panel, `/status`, `/context`, la línea `memory:`; `commands.py` y `completion.py`; `context.py` y `tools.py` (eco y capa), `memory_server.py`. Oráculo: 4.1 en verde.
- [ ] 4.3 Mutantes sobre las líneas de seguridad (al menos 10), cada uno solo, con el test que lo mata. Oráculo: ninguno sobrevive.

## 5. Documentación y comprobaciones

- [ ] 5.1 `SECURITY.md` (la excepción nueva), `docs/runbook/harness-funcional.md` (prueba de 5 pasos), README (memoria). Oráculo: `uv run python scripts/check_public_safety.py <ficheros>` con código 0.
- [ ] 5.2 Sin código condicionado por plataforma. Oráculo: `tests/unit/test_portability.py` en verde y `grep -n "sys.platform\|os.name\|fcntl\|msvcrt" harness/memory/capture.py harness/capture_flow.py` vacío.
- [ ] 5.3 Ningún código de proveedor ni de navegador cambia. Oráculo: `git diff --stat origin/develop -- harness/providers harness/browser` vacío.

## 6. Puerta y demo

- [ ] 6.1 Puerta rápida: `uv run pytest -m "not edge" -q -p no:cacheprovider`. Oráculo: la línea de resumen.
- [ ] 6.2 Windows: el mismo código. **NOT RUN** (enlaces duros en NTFS, nombres, CRLF).
- [ ] 6.3 **Demo del corte con Copilot real (dueño):** en una sesión de un proyecto sintético, dos preguntas; `/status` dice 2 turnos escritos; en una sesión nueva, «busca en segunda memoria <palabra de la primera>» encuentra la captura con la capa `captura`. Evidencia: las líneas de `/status`, la ruta y la fila de la búsqueda, en el SHA del merge. Estado: PASS, FAIL, NOT RUN o BLOCKED.

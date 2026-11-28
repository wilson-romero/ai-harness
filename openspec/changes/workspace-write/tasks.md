# Tasks

Leyenda: **oráculo** = qué dice SÍ; **control negativo** = la mutación con la que ese oráculo tiene que decir NO antes de marcar la tarea; **recibo** = lo que se pega aquí al marcarla. Sin recibo, no se marca `[x]`.

## 1. Premisas

- [ ] 1.1 Medir lo que el diseño da por hecho sobre `origin/develop` = `1f8b275`: herramientas de `TOOLS`, `string_refusal` de `\t`, U+2028 y U+202E, `MAX_CONTENT_BYTES` y `FILE_MAX_BYTES`. Hecho: las cifras de `proposal.md` con su recibo.
- [ ] 1.2 Comprobar que la migración 012 está libre. Oráculo: `ls harness/storage/migrations/` y `git ls-tree` de las ramas remotas sin ninguna `012_*`.

## 2. Núcleo: preparar y aplicar (`harness/workspace/write.py`)

- [ ] 2.1 Tests que fallan primero (`tests/unit/test_workspace_write.py`, `tests/security/test_workspace_write_confinement.py`): crear, `exists`, `name_collision`, `parent_missing`, `edit` único, `no_match`, `ambiguous_match`, `no_change`, `not_read`, `changed_since_read`, `hidden_target`, nombres prohibidos, `..`, enlace, enlace duro, contenido con tabulador, bidi, credencial, `too_large`, `diff_too_large`, CRLF, BOM, sin salto final, `read_only`, modo, `changed_since_prepare` (con la caja abierta y para un `write` cuyo nombre aparece), `target_busy` sin temporales, relectura `uncertain`, hash por campo. Oráculo: salida de pytest con los fallos antes de la implementación.
- [ ] 2.2 Implementación hasta que pasan. Oráculo: pytest de los dos ficheros en verde.
- [ ] 2.3 Copia previa (`harness/workspace/undo.py`): fichero privado con el contenido anterior, las 20 últimas. Oráculo: test con el modo 0600 (omitido por capacidad donde no hay bits POSIX) y el tope.

## 3. Plan y conversación

- [ ] 3.1 Tipo `lines` (solo en la tabla interna), `mixed_plan`, pasos de escritura del servidor interno, catálogo de `/plan`. Oráculo: tests del lector del plan y de la lista local (`lines` rechazado al cargar; escritura MCP sigue `write_not_allowed`).
- [ ] 3.2 `/plan` con `workspace.write` y `workspace.edit`: una caja por fichero, aprobar escribe, rechazar no, caducada no, Ctrl+C no, `auto_read` nunca, registro de lecturas. Oráculo: tests de `tests/unit/test_workspace_write_shell.py`.
- [ ] 3.3 `/agent`: un plan con escrituras no escribe nada y para el bucle. Oráculo: test con el Mock y `HARNESS_AUTO_READ` activo.

## 4. CLI

- [ ] 4.1 `main.py workspace write|edit` con la caja y el código tecleado. Oráculo: tests de integración (salidas 0/1/2, sin terminal no se escribe, `--read-sha256` obligatorio y comprobado).

## 5. Auditoría

- [ ] 5.1 Migración 012 `workspace_writes` y las filas de `tool_calls`. Oráculo: `SELECT` tras un `write` aplicado, uno rechazado y uno refusado; ninguna columna de texto con la ruta ni la línea centinela; el `CHECK` igual a la lista de códigos; recuperación de una fila `applying` sin dueño a `uncertain`.

## 6. Decisiones del dueño

- [ ] 6.1 Confirmar o cambiar las decisiones 1–10 de `design.md` («Decisiones del dueño»). Hecho: cada una dice «tomada por el dueño el …».

## 7. Verificación, documentación y demo

- [ ] 7.1 Mutaciones: una por propiedad de seguridad (ruta que sale, enlace o enlace duro, nombre prohibido, escribir sin aprobar, mostrado ≠ escrito, editar sin leer o cambiado, pisar con `write`, aprobación por regla o en `/agent`). Recibo: tabla con el test que mata cada una.
- [ ] 7.2 Portabilidad: `tests/unit/test_portability.py` pasa (sin `sys.platform` ni `os.name` en `harness/workspace`, todo `os.open` con `O_BINARY`).
- [ ] 7.3 Documentación: `SECURITY.md`, fila SEC-16 en `sec-matrix.md` y `sec-states.json`, `scripts/check_sec_matrix.py`, `known-debt.md`, runbook «Probar escribir y editar», plan por cortes y plan por hitos. Oráculo: `check_sec_matrix.py` y `check_public_safety.py` pasan.
- [ ] 7.4 Tanda sin Edge sobre el SHA final, `openspec validate --all --strict` y las comprobaciones de `scripts/verify.sh` salvo la batería de Edge. Recibo: las líneas de resultado.
- [ ] 7.5 Windows (confirmación opcional, no puerta). Estado: NOT RUN.
- [ ] 7.6 Demo del tramo: `uv run python scripts/demo_workspace_write.py` en una carpeta temporal con datos sintéticos: crea, lee, edita con la caja aprobada y comprueba el SHA-256; rechaza `..`, el enlace, `.env`, `.github/…`, editar sin leer, el fichero cambiado con la caja abierta, el `write` sobre un fichero que existe, la caja rechazada y la caducada. Termina en `demo: PASS`. Estado: PASS, FAIL, NOT RUN o BLOCKED, con el SHA.

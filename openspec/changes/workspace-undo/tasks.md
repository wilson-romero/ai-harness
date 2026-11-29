# Tasks

Leyenda: **oráculo** = qué dice SÍ; **control negativo** = la mutación con la que ese oráculo tiene que decir NO antes de marcar la tarea; **recibo** = lo que se pega aquí al marcarla. Sin recibo, no se marca `[x]`.

## 1. Premisas

- [ ] 1.1 Medir lo que el diseño da por hecho sobre `origin/develop` = `96bb8b7`: 0 comandos de deshacer en `commands.TABLE`; ningún lector de `workspace-undo/` en `harness/`; campos de la copia previa; la sesión de una escritura por `tool_calls.plan_id` → `plan_runs.session_id`. Oráculo: `grep` y lectura de `undo.py`, `012`, `009`.
- [ ] 1.2 Comprobar que la migración 015 está libre. Oráculo: `ls harness/storage/migrations/` y `git ls-tree` de las ramas remotas de la carpeta de trabajo, sin ninguna `015_*`.

## 2. Núcleo: elegir, validar y preparar (`undo.py`, `undo_flow.py`)

- [ ] 2.1 Tests que fallan primero (`tests/unit/test_workspace_undo.py`): deshacer una edición, solo el último fichero, `nothing_to_undo`, `last_write_uncertain`, `created_file`, `pre_image_missing`, `pre_image_invalid` (ruta que no da el HMAC de la fila, SHA-256 de `before`), `other_folder`, `no_workspace`, `workspace_changed`, `changed_since_apply` (cambiado y borrado), `read_only`, enlace en la carpeta, ruta oculta, segundo `/undo`, deshacer tras una escritura nueva, hash de dominio propio, CRLF/BOM/sin salto final restaurados. Oráculo: salida de pytest con los fallos antes de la implementación.
- [ ] 2.2 Implementación hasta que pasan. Oráculo: pytest del fichero en verde.

## 3. La caja y la conversación

- [ ] 3.1 `write_flow.ask`: la decisión de la caja sacada de `_run_change`, sin cambiar su conducta. Oráculo: `tests/unit/test_workspace_write*.py` en verde sin tocar ningún test.
- [ ] 3.2 `/undo` en la conversación (modo plano): caja, aprobar, rechazar, caducada, Ctrl+C, sin terminal interactiva; ayuda y autocompletado; `/u` no lo ejecuta; `workspace.undo` en un plan de `/plan` y de `/agent` es `tool_not_allowed`. Oráculo: `tests/unit/test_workspace_undo_shell.py`.
- [ ] 3.3 Pantalla completa: la caja de `/undo` con sus botones. Oráculo: test en `tests/unit/test_workspace_undo_shell.py` con el terminal de botones.

## 4. Auditoría

- [ ] 4.1 Migración 015 `workspace_undos`: el `CHECK` de `code` igual a `UNDO_RESULT_CODES`; el índice único impide un segundo `applied` de la misma escritura; ninguna columna con la ruta ni la línea centinela; una fila `applying` sin dueño pasa a `uncertain`; 015 entra sobre una base que ya tiene la 014. Oráculo: `tests/unit/test_workspace_undo_audit.py`.

## 5. Verificación

- [ ] 5.1 Mutaciones: «cambiado desde la escritura → rechazo», «aprobación obligatoria», confinamiento (reglas de la ruta y camino real), «un nivel», «el modelo no puede pedirlo». Recibo: tabla con el test que mata cada una.
- [ ] 5.2 Portabilidad: `tests/unit/test_portability.py` en verde; `grep -rn "sys.platform\|os.name" harness/workspace/` vacío.
- [ ] 5.3 Tanda rápida sin Edge sobre el SHA final (`verify-fast.sh`). Recibo: sus últimas líneas.

## 6. Documentación

- [ ] 6.1 Runbook «Probar deshacer (tramo B4)» en `docs/runbook/workspace-tools.md`; SEC-16 con los requisitos, tests y mutaciones de este change; `SECURITY.md`; plan por hitos (paso 2.3) y por cortes (Corte 12). Oráculo: `scripts/check_sec_matrix.py`, `scripts/check_public_safety.py` y `openspec validate workspace-undo --strict` pasan.

## 7. Decisiones del dueño

- [ ] 7.1 Confirmar o cambiar las decisiones 1–9 de `design.md` («Decisiones del dueño»). Hecho: cada una dice «tomada por el dueño el …». Estado: **pendientes del dueño**; implementadas con la opción por defecto.

## 8. Demo

- [ ] 8.1 Demo del tramo: `uv run python scripts/demo_workspace_undo.py` con el Mock y una carpeta temporal sintética: edita con su caja y la deshace con la suya (SHA-256 de vuelta al original); NO a `/undo` sin nada, a la caja rechazada, al segundo `/undo`, al fichero cambiado después, al fichero creado, a `workspace.undo` pedido por el modelo y a `/u`. Termina en `demo: PASS`. Estado: PASS, FAIL, NOT RUN o BLOCKED, con el SHA.
- [ ] 8.2 Windows (confirmación opcional, no puerta). Estado: NOT RUN.

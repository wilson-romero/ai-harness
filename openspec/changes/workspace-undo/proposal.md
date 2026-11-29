# Proposal

## Why

Hoy un cambio aprobado por error en la carpeta de trabajo no tiene vuelta atrás desde el harness. Medido el 2026-11-28 en macOS sobre `origin/develop` = `96bb8b7`:

- `/workspace`, `/plan` y `/agent` son los únicos comandos de la carpeta (`harness/shell/commands.py`, `TABLE`): **0** comandos deshacen nada;
- cada escritura aplicada ya deja su copia previa en `HARNESS_DATA_DIR/workspace-undo/<call_id>.json` (`harness/workspace/undo.py`, `keep`), se guardan las **20** últimas (`KEEP_LAST`), y **ningún** código del producto la lee: `grep -rn "workspace-undo\|undo_dir" harness/` solo encuentra `undo.py` y el comentario de la migración 012;
- `workspace_writes` (migración 012) guarda el estado de cada escritura (`applied`, `uncertain`…) y su `call_id`, que es el nombre de la copia previa; la sesión se alcanza por `tool_calls.plan_id` → `plan_runs.session_id` (migración 009).

Es el paso **2.3** del Hito 2 del plan por hitos (`docs/plan/2026-11-27-plan-por-hitos.md`, «`/undo` de un nivel»), el tramo **B4** del diseño de `workspace-tools` (D12, decisión abierta 5: «un nivel, aprobado como cualquier escritura») y lo último que `workspace-write` dejó preparado (su D9).

## What Changes

- **Un comando nuevo de la conversación, `/undo`**, sin argumentos, solo tecleado entero (sin forma corta, como `/plan`). Deshace la **última escritura aplicada por `/plan` en esta sesión**, y solo esa:
  - muestra una caja con el **diff exacto** de lo que hay ahora a la copia previa, con la misma cabecera, el mismo hash de aprobación y la misma decisión (`approvals.decide`: botones en la pantalla completa, código de 8 caracteres en el modo plano) que `workspace.write`/`workspace.edit`;
  - escribe solo si la persona aprueba antes de la caducidad, con el mismo camino de escritura (`write.apply_change`: confinamiento de nuevo, temporal, identidad antes de publicar, `os.replace`, relectura);
  - restaura los bytes exactos de la copia previa: fin de línea, BOM, salto final; conserva los bits de permiso actuales.
- **Rechazos con códigos cerrados y sin escribir nada:** `no_workspace`, `nothing_to_undo`, `last_write_uncertain`, `created_file`, `pre_image_missing`, `pre_image_invalid`, `other_folder`, `changed_since_apply`, y los que ya existen para la carpeta (`workspace_changed`, los de `check_root`), para la ruta (`hidden_target`, `denied_name`, `auto_run_target`, `link`, `hard_link`…) y para la escritura (`read_only`, `changed_since_prepare`, `target_busy`, `write_failed`).
- **Un nivel:** tras un `/undo` aplicado, otro `/undo` dice `nothing_to_undo` hasta que `/plan` aplique una escritura nueva. No hay rehacer: un `/undo` no se deshace.
- **Un fichero creado no se borra:** su `/undo` se rechaza con `created_file` y el mensaje dice que se borre a mano (decisión del dueño por defecto; ver `design.md` D3).
- **Solo la persona lo pide:** `undo` no es una herramienta de la tabla interna `workspace`, así que ni un plan de `/plan` ni uno de `/agent` pueden nombrarla (`tool_not_allowed`).
- **Auditoría:** fila en `tool_calls` (`server = 'workspace'`, `tool = 'undo'`, `operation = 'write'`) y fila en una tabla nueva `workspace_undos` (migración **015**: la más alta en `develop` es la 014) con la sesión, la escritura deshecha, el código, la decisión, el hash de la aprobación, el HMAC de la ruta y los tamaños; ninguna ruta ni texto. Un índice único parcial impide, también en la base de datos, dos deshacer aplicados de la misma escritura.
- **Documentación:** runbook (`docs/runbook/workspace-tools.md`, «Probar deshacer»), fila SEC-16 ampliada (sus requisitos, tests y mutaciones), `SECURITY.md`, el plan por hitos y el de cortes, y una demo `scripts/demo_workspace_undo.py` (Mock) que termina en `demo: PASS`.

## Qué NO entra en el alcance

- **No hay borrado:** deshacer un `write` (fichero creado) se rechaza. `workspace-tools` (decisión 3) dejaba abierto borrar **ese** fichero; aquí no se implementa y queda como decisión del dueño.
- No hay varios niveles, ni rehacer, ni elegir qué escritura deshacer, ni deshacer un plan entero de varios ficheros de una vez: solo la última escritura aplicada, que en un plan de varios ficheros es la del último paso escrito.
- No hay `/undo` de lo que escribió la CLI (`main.py workspace write|edit`): esas escrituras no tienen sesión de conversación. Tampoco `main.py workspace undo`.
- No se deshace en otra carpeta que la de trabajo actual: si la escritura fue en otra, `other_folder`.
- No se añade caducidad por días a las copias previas (siguen siendo las 20 últimas, de `workspace-write` D9), ni se reconcilia una escritura `uncertain` (su `/undo` se rechaza).
- No hay `grep` ni `glob` (los añade otro change, `workspace-search`).
- No se modifica ninguna capacidad vigente. Grep del 2026-11-28 sobre `openspec/specs/` (`grep -rln -i "undo\|deshacer\|workspace" openspec/specs/`): **3** ficheros, los tres por la subcadena «undo» dentro de «segundo» (`request-recovery`, `session-management`, `secret-redaction`); ninguno trata de la carpeta de trabajo. `workspace-write` vive en un change sin archivar; este change añade su propia capacidad y no edita su delta.

## Corte, riesgo, SEC y plataformas

- **Corte:** Corte 12 · Herramientas de la carpeta de trabajo (`docs/plan/2026-11-24-ai-harness-cortes.md`), tramo B4. Hito 2, paso 2.3 del plan por hitos.
- **Riesgo:** **N2**: escribe en ficheros de la persona.
- **SEC que cubre:** 03 (ni el modelo ni `/agent` pueden pedirlo), 04 (el confinamiento de la escritura, otra vez al deshacer), 07 (un deshacer interrumpido queda `uncertain` y nunca se reaplica), 12 (diff y hash exactos, caducidad) y **SEC-16** (escritura en la carpeta de trabajo), que se amplía con los requisitos y tests de este change; no se abre una fila nueva.
- **Plataformas:** la puerta es macOS. El mismo código corre en Windows, sin `sys.platform` ni `os.name` en `harness/workspace`; en Windows queda **NOT RUN**.

## Capabilities

### New Capabilities

- `workspace-undo`: deshacer, con el diff exacto y una aprobación, la última escritura aplicada por `/plan` en la sesión, un solo nivel, con el mismo confinamiento y la misma escritura atómica, y con auditoría sin contenido.

### Modified Capabilities

Ninguna en `openspec/specs/` (grep de arriba).

## Impact

- **Código nuevo:** `harness/workspace/undo_flow.py` (elegir la escritura, la caja, aplicar, auditar), la migración `015_workspace_undos.sql`.
- **Código que cambia:** `harness/workspace/undo.py` (leer y validar una copia previa, preparar el cambio de vuelta), `codes.py` (los códigos de deshacer, aparte), `write_flow.py` (la decisión de la caja, compartida), `harness/shell/commands.py` (una fila de la tabla: ayuda y autocompletado salen de ahí), `harness/shell/conversation.py` (`_cmd_undo`).
- **Dependencias:** ninguna nueva.

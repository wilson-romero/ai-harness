## REMOVED Requirements

### Requirement: Escrituras solo desde /plan y nunca mezcladas
**Reason**: decisión del dueño del 2026-11-29 (agent-by-default): escribe el agente (un mensaje normal o `/agent`), no `/plan`, que pasa a ser el modo plan; «/agent no escribe» queda sustituida.
**Migration**: lo que sigue valiendo pasa a «Escrituras solo desde el agente y nunca mezcladas».

## ADDED Requirements

### Requirement: Escrituras solo desde el agente y nunca mezcladas

Las escrituras de la carpeta de trabajo SHALL ofrecerse solo al agente (un mensaje normal o `/agent`), nunca a `/plan` ni a la CLI. Un plan con escrituras SHALL contener solo escrituras del servidor interno `workspace` (si mezcla lecturas, `mixed_plan`, decidido de nuevo en agent-by-default D3); una escritura de un servidor MCP SHALL seguir rechazándose (`write_not_allowed`); un argumento de tipo `lines` SHALL rechazarse en la lista MCP local.

#### Scenario: Un plan que mezcla lecturas y escrituras se rechaza
- **WHEN** un plan tiene un `read` y un `edit`
- **THEN** se rechaza con `mixed_plan` y no se ejecuta ningún paso

#### Scenario: En el agente una escritura se aplica solo tras su caja
- **WHEN** dentro de `/agent` el modelo lee `src/app.py`, propone editarlo y la persona aprueba su caja
- **THEN** se abre una sola caja, el fichero cambia y la vuelta siguiente le dice al modelo que se escribió

#### Scenario: En /plan una escritura no se aplica
- **WHEN** dentro de `/plan` el modelo propone un plan con `workspace.edit`
- **THEN** no se abre ninguna caja de escritura, el plan se rechaza con `tool_not_allowed` y el fichero no cambia

#### Scenario: La lista local no puede declarar el tipo lines
- **WHEN** la lista MCP local declara un argumento de tipo `lines`
- **THEN** la lista se rechaza al cargarla

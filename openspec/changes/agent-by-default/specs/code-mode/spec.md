## MODIFIED Requirements

### Requirement: El resultado es para la persona
El resultado de cada paso SHALL mostrarse como texto ajeno, literal, saneado y con las credenciales enmascaradas. SHALL NOT enviarse al modelo salvo dentro de un bucle (un mensaje normal, `/agent` o `/plan` en modo plan, agent-by-default) con el consentimiento de «Consentimiento del bucle»; cada turno cuenta como un envío. Con el agente apagado para el proveedor, un `/plan` SHALL ser una sola pregunta cuyos resultados solo se muestran.

#### Scenario: Sin vuelta a Copilot
- **WHEN** con `HARNESS_LOOP_PROVIDERS=none` termina un plan aprobado de `/plan`
- **THEN** el proveedor no recibe ninguna pregunta nueva

### Requirement: Consentimiento del bucle
Un bucle SHALL empezar con un mensaje normal, con `/agent PREGUNTA` o con `/plan PREGUNTA` (escritos enteros) solo si `HARNESS_LOOP_PROVIDERS` permite al proveedor: sin definir, todos (agent-by-default, decisión del dueño del 2026-11-29); definida en blanco, o `none`, ninguno; una lista, los nombrados. Con el proveedor no permitido, `/agent` SHALL rechazarse sin registrar ni enviar nada, y un mensaje normal SHALL ir como una pregunta sin herramientas.

#### Scenario: Sin consentimiento
- **WHEN** la persona escribe `/agent` y `HARNESS_LOOP_PROVIDERS` no permite al proveedor (`none`, u otra lista)
- **THEN** no hay ninguna solicitud ni ningún bucle registrado, y el mensaje dice qué variable poner

#### Scenario: Sin variable el bucle corre con cualquier proveedor
- **WHEN** `HARNESS_LOOP_PROVIDERS` no está definida y la persona escribe `/agent`
- **THEN** el bucle corre y queda registrado

#### Scenario: `/plan` con el agente apagado
- **WHEN** `HARNESS_LOOP_PROVIDERS=none` y la persona usa `/plan`
- **THEN** se envía una sola pregunta y los resultados solo se muestran

#### Scenario: `/plan` con el agente permitido es el modo plan
- **WHEN** el agente está permitido y la persona usa `/plan` con un plan de lecturas
- **THEN** la primera vuelta dice que es el modo plan y los resultados vuelven al modelo en la vuelta siguiente

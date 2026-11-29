# Proposal

## Why

El dueño preguntó el 2026-11-29: «¿podemos hacer que instale MCPs?», como `claude mcp add` en Claude Code o la configuración `mcp` de OpenCode. Quiere que el harness se sienta como esas herramientas y que pida aprobación solo donde ellas la piden.

Hoy, para usar un servidor MCP, la persona escribe a mano un JSON de esquema cerrado (`ai-harness/mcp/1`), fuera del repo, con la ruta absoluta del programa, cada herramienta y **cada argumento con su tipo y sus límites** (`harness/mcp/config.py`, `ServerEntry`, `ToolEntry`), y lo nombra con `HARNESS_MCP_CONFIG`. El ejemplo del runbook, para **una** herramienta de un argumento, es una línea de 520 caracteres de Python que genera ese JSON (`docs/runbook/harness-funcional.md`, línea 226, leído el 2026-11-29). No hay ningún comando para añadir, quitar, apagar o revisar un servidor.

Además, instalar un servidor real hoy no serviría en la práctica, por el coste del catálogo. Medido el 2026-11-29 con `harness/mcp/plan_prompt.py` sobre `develop` `7d6a7f1` (script en la tarea 1.2):

- la parte fija de las instrucciones de `/plan` ocupa **1 541** caracteres y la de cada vuelta siguiente de `/agent`, **1 183** (`loop_rules` sin catálogo, que se repite en **cada** vuelta con el catálogo detrás);
- una línea del catálogo ocupa **93** caracteres para la herramienta sintética de un argumento, **267–384** para las cuatro de la carpeta de trabajo (1 251 en total) y **207** para una herramienta de tres argumentos de texto con una descripción de 80;
- un servidor de 40 herramientas así son **~8 300** caracteres: ya pasa `MAX_CATALOGUE_CHARS = 8 000`, y `/plan` se niega a enviar («nothing was sent»). Cinco servidores de 40 serían **~41 600**, más que los 32 000 que acepta la página (`copilot-web-provider` 3.2) y que los 28 000 de un turno del bucle (`TURN_SEND_MAX_CHARS`).

Cada envío a Copilot cuesta unos 11 s (`copilot-web-provider` D3, medido el 2026-11-26), y una llamada MCP al servidor sintético, 0,5 s dentro del harness (estudio de code mode §2.1, medido el 2026-11-27). Por eso este change se construye sobre **code mode** y no al lado: el índice del prompt lleva solo nombres, los detalles se piden con un paso de lectura propio del harness y un plan de varios pasos pasa resultados entre pasos sin volver al modelo.

## What Changes

- **Comandos de conversación** `/mcp add NAME [--scope folder|user] [--env NAME]... -- ARGV...`, `/mcp list`, `/mcp remove NAME`, `/mcp tools NAME [ask|allow|off TOOL...]`, `/mcp off NAME`, `/mcp on NAME` y `/mcp review NAME`, con sus equivalentes en la CLI (`main.py mcp add|installed|remove|tools|off|on|review`). Solo stdio en el primer corte.
- **Un registro de servidores instalados que escribe el harness**, `HARNESS_DATA_DIR/mcp/installed.json` (formato `ai-harness/mcp-installed/1`, solo del dueño), además de la lista escrita a mano de `HARNESS_MCP_CONFIG`, que no cambia. Un `.mcp.json` dentro de una carpeta de trabajo **nunca** arranca nada; en el primer corte se ignora y el harness lo dice en una línea.
- **Dos cajas al añadir**, con los botones y las reglas de `approval-buttons`, en el formato de la caja de `code-run`:
  1. la **orden**: argv exacto, programa resuelto con su ruta absoluta y su SHA-256, carpeta, nombres de las variables de entorno (nunca sus valores) y si existen, alcance, y el aviso fijo de que corre con el usuario de la persona y sin aislamiento; si el programa es un lanzador que descarga código (`npx`, `uvx`, `pipx run`, `bunx`, `pnpm dlx`, `docker run`), se exige una versión fijada y la caja lo dice;
  2. las **herramientas**: tras arrancar el servidor una vez (lo aprobado en la caja 1) y leer su lista, cada herramienta con su nombre, su descripción saneada y sus argumentos, y el **hash de la lista** que queda aprobado.
- **Ninguna herramienta instalada corre sin preguntar por defecto.** Cada una empieza en `ask`: un plan que la usa pasa por la caja con los argumentos ya resueltos. La persona puede marcar herramientas concretas como `allow` (lectura por regla, como `auto_read`) u `off`. Lo que el servidor dice de sí mismo (`readOnlyHint`, la descripción) nunca decide eso.
- **Lista vigilada («rug pull»):** en cada arranque, el harness compara el hash de cada herramienta (nombre, descripción, esquema de entrada y anotaciones) con el aprobado. Si una herramienta habilitada cambia, esa herramienta no se llama (`tool_list_changed`) hasta que la persona la revise con `/mcp review`. Una herramienta nueva no se ofrece hasta entonces.
- **Índice de solo nombres y descubrimiento bajo demanda (eje del diseño).** El catálogo de un servidor instalado deja de ir entero en cada envío: va una línea por servidor con los nombres de sus herramientas habilitadas, dentro de un presupuesto fijo, y un servidor interno nuevo, `mcp`, ofrece la lectura `mcp.describe` (y `mcp.search` en el corte B), que contesta el harness con la lista aprobada. Un servidor pequeño cuyas líneas caben en un presupuesto bajo sigue yendo entero, para no gastar una vuelta.
- **Menos vueltas (corte C): referencias entre pasos**, el formato `ai-harness/plan/2` que el plan por hitos ya anuncia (V2, punto 4). Un argumento puede ser `{"$ref": "paso.campo"}` (solo selección de campos, sin expresiones), y el plan dice qué vuelve al modelo con `return`. Lo que no está en `return` se queda en el harness y no se envía. Una herramienta `ask` cuyos argumentos dependen de un resultado se aprueba **con los argumentos ya resueltos**, nunca con una plantilla.
- **Secretos por nombre.** `--env NAME` declara una variable que el servidor recibe del entorno del harness. Su valor nunca se escribe en el registro, ni en la auditoría, ni en el repo, ni en lo que va al modelo. Un argv con una credencial de formato conocido se rechaza.
- **Auditoría** sin contenido en una migración nueva (la siguiente libre al implementar; hoy sería la **018**, ver design D17), con códigos de error cerrados.
- **Fila nueva de la matriz SEC propuesta: SEC-18, «servidor de terceros instalado desde la conversación»** (decisión del dueño, design D18).

## Qué NO entra en el alcance

Lo que un lector daría por supuesto y no está:

- **Servidores HTTP/SSE y OAuth.** Fuera del primer corte y de este change (design D12): abren una superficie de red del propio harness y, con OAuth, un puerto de escucha para la redirección, que rompe la garantía «ninguna superficie de entrada» de `SECURITY.md`.
- **Aislamiento.** Un servidor instalado corre con el usuario de la persona, como hoy los de la lista a mano. El harness no lo encierra y no dice que lo encierre.
- **Ejecución de código escrito por el modelo** (Python o JavaScript en un sandbox, el «code mode» de Cloudflare en sentido estricto). Fuera, con lo que haría falta para reconsiderarlo (design D11).
- **Que el modelo instale, quite, encienda o habilite nada.** Solo la persona escribe `/mcp`. Un plan no puede nombrar el servidor `mcp` para cambiar el registro: solo tiene lecturas.
- **Reparar o ampliar la política de la lista a mano** (`HARNESS_MCP_CONFIG`): sigue igual, con sus tipos de argumento y su `auto_read`.
- **Un servidor que vive toda la sesión.** Se mantiene un proceso por llamada, como hoy (design D9).
- **Argumentos de tipo objeto o lista** en las herramientas instaladas en el primer corte: una herramienta que los exige se lista como `schema_unsupported` y no se ofrece (design D7).
- **Importar el `.mcp.json` de una carpeta** (corte C, con caja) y **guardar secretos** en un fichero del harness (abierta, design D13).
- **Copilot real.** La demo del corte A es con el Mock y el servidor sintético. Lo que Copilot hace con un índice de solo nombres se mide en el corte B.

## Corte, riesgo, SEC y plataformas

- **Corte:** **14 · Instalar servidores MCP** (nuevo; hay que añadirlo a `docs/plan/2026-11-24-ai-harness-cortes.md` con la aprobación del dueño, tarea 1.3). En el plan por hitos va en el **Hito 2, después del paso 2.4** (`code-run`), como paso 2.4b; la línea se añade en este change.
- **Riesgo: N2.** Añadir un servidor es ejecutar un programa de terceros con la cuenta de la persona, y los lanzadores descargan código en cada arranque.
- **SEC que cubre:** 01 (secretos por nombre, nunca en claro), 03 (descripciones y resultados como texto ajeno), 05 (solo servidores y herramientas aprobados, lista vigilada), 07 (una llamada `ask` que vence tras enviarse queda `uncertain`), 12 (aprobación ligada al hash, de un uso y con caducidad), 14 (el registro no admite código del modelo), 15 (presupuestos del índice, del plan y de los resultados) y la nueva **18**.
- **Plataformas:** la puerta es macOS. En Windows el mismo código queda **NOT RUN** hasta correrlo en el PC de pruebas: resolución por `PATHEXT`, los envoltorios `.cmd` de `npx`, la terminación del árbol de `node` por el Job Object y la lectura del registro con ACL heredadas.

## Capabilities

### New Capabilities
- `mcp-install`: añadir, listar, quitar, apagar, encender y revisar servidores MCP stdio desde la conversación y la CLI; qué se muestra y se aprueba al añadir; dónde vive el registro; alcance; lanzadores con versión fijada; secretos por nombre; lista de herramientas vigilada por hash; estado `ask`/`allow`/`off` por herramienta.
- `mcp-discovery`: el índice de solo nombres del prompt, sus presupuestos, el servidor interno `mcp` con `mcp.describe` y `mcp.search`, y cuándo un servidor pequeño va entero.
- `plan-references`: el formato `ai-harness/plan/2`, con referencias de solo selección de campos, `return`, los topes y la aprobación de una llamada `ask` con argumentos resueltos.

### Modified Capabilities
Ninguna. Grep del 2026-11-29 sobre `openspec/specs/` (`grep -rn -i "mcp\|servidor\|herramienta"`): un solo acierto, `\\servidor\recurso` en un escenario de `memory-vault`, que no trata de MCP. Las capacidades `mcp-client`, `tool-policy` y `code-mode` viven en changes sin archivar (`mcp-gateway`, `code-mode`). Este change **reutiliza** su conducta (pasarela, política, caja, bucle) y dice en el design dónde la amplía; cuando se archiven, sus deltas se reescribirán como MODIFIED contra la spec archivada (tarea 1.4).

## Impact

- **Código nuevo (en la implementación, no en esta propuesta):** `harness/mcp/install.py` (registro, resolución del programa, lanzadores, propuesta y su hash), `harness/mcp/snapshot.py` (hash de la lista, estados por herramienta, derivación de argumentos), `harness/mcp/discovery.py` (índice y servidor interno `mcp`), `/mcp` en `harness/shell/commands.py` y `conversation.py`, los subcomandos en `harness/mcp/commands.py`, y la migración numerada. En el corte C, `plan/2` en `harness/mcp/plan.py` y `plan_run.py`.
- **Código que cambia:** `config.py` (`RESERVED_SERVER_NAMES` gana `mcp`; `LoadedConfig` junta las dos listas), `plan_prompt.py` (índice), `policy.py` (estado `ask` y comprobación del hash de la lista en `decide_offered`), `client.py` (sin cambios en `build_server_env`).
- **Fixtures:** el servidor sintético `tests/fixtures/mcp/synthetic_server.py` gana modos para la lista cambiada, las herramientas parecidas, una descripción con una inyección y 40 herramientas. Ningún servidor real ni nada que descargue código.
- **Dependencias:** ninguna nueva.
- **Documentación:** `SECURITY.md` (sección «Servidores instalados»), `docs/security/sec-matrix.md` (SEC-18), `docs/security/known-debt.md`, `docs/runbook/mcp-install.md`, el plan por cortes y el plan por hitos.
- **Depende de:** `code-mode` A2 y A3 (lecturas por regla y bucle, en `develop`), `code-run` (la caja con argv y entorno, y el módulo compartido de procesos; sin fusionar) y `agent-by-default` (una pregunta normal entra en el bucle; sin fusionar). El corte A no espera a ninguno de los dos últimos (design D16).

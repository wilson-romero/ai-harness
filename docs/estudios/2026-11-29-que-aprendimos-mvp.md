# Qué aprendimos al cerrar el MVP

Estudio para estudiantes y compañeros. Fecha: 2026-11-29. Rama base: `develop` en `5c92ffc`.

Cómo funciona un harness en general, comparado con OpenCode, Codex y Claude Code: [`2026-11-29-como-funciona-un-arnes.md`](2026-11-29-como-funciona-un-arnes.md). La arquitectura de este, en diagramas C4: [`docs/arquitectura/c4.md`](../arquitectura/c4.md). Para verlo funcionar en cinco minutos: [`docs/demo/mvp-5-minutos.md`](../demo/mvp-5-minutos.md).

## La tesis

La página web de Microsoft 365 Copilot **solo habla**: contesta con texto, pero no puede abrir un fichero, cambiarlo ni ejecutar una prueba. `ai-harness` le da **manos**: un programa en tu máquina que maneja esa página con Edge y Playwright, le ofrece herramientas (leer, buscar, editar, ejecutar) y ejecuta él lo que el modelo propone, siempre con tus reglas y tu aprobación.

Es un proyecto **educativo**. No pretende ser tan rápido como un agente que habla con un modelo por API: cada vuelta pasa por una página web y cuesta segundos. Lo que demuestra es que las herramientas que nos dan (aquí, un chat en el navegador) se pueden llevar bastante más lejos de lo que parece, y que al construirlo se entiende cómo funciona de verdad un agente de IA generativa.

## Qué funciona hoy

Con un mensaje normal, sin ninguna orden especial, en la carpeta donde arrancas `chat`:

- **Leer y buscar** ficheros de la carpeta (`read`, `list`, `glob`, `grep`), por regla y sin preguntar, confinado a la carpeta y sin abrir lo que nunca se lee (`.env`, claves, `.git`…).
- **Crear y editar** ficheros, cada cambio con su diff exacto en una caja que apruebas o rechazas.
- **Ejecutar una orden** (las pruebas, por ejemplo), con una caja que enseña cada palabra, el programa real, la carpeta y los nombres del entorno; la salida vuelve al modelo como datos. También `/run` para teclearla tú.
- **Deshacer** la última edición con `/undo`, con su propia caja.
- `/plan` (modo plan: lee y propone, no escribe ni ejecuta), `/remember` (una nota de memoria que dictas tú y apruebas), `/output concise|normal|explain` (cuánto se ve del trabajo) y `/mode` (el modo de respuesta de la página; el selector real sigue sin medir).

El proveedor de Copilot se ha probado contra la página real solo en macOS. El dueño hizo una prueba real de 10 minutos con todo esto el 2026-11-29 («todo bien», y más rápido que antes). Los tests automáticos usan el Mock (el proveedor sintético) y una página de chat sintética; nunca la página real.

## Cómo funciona, en una página

```text
  tú: "corre las pruebas"
        |
        v
  HARNESS arma el mensaje: tu pregunta + reglas del plan + catálogo de herramientas
        |
        v
  COPILOT (la página) contesta con un PLAN en JSON:
     {"format": "ai-harness/plan/1", "nonce": "...",
      "steps": [{"id": "t", "server": "workspace", "tool": "run",
                 "args": {"argv": ["python3", "-m", "unittest"]}}]}
        |
        v
  HARNESS valida el plan (un solo bloque, JSON estricto, el nonce de esta pregunta,
  esquema cerrado, herramienta del catálogo, argumentos dentro de sus límites)
        |
        +-- una lectura ............ corre por regla, sin caja
        +-- una escritura o una orden  caja con el contenido EXACTO; solo si apruebas
        |
        v
  el resultado vuelve a Copilot como DATOS (entre marcas, nunca como órdenes)
        |
        v
  Copilot responde con texto (fin) o con otro plan (otra vuelta; 5 por defecto)
```

Cuatro ideas que sostienen todo:

1. **El modelo propone y el harness ejecuta.** Un texto del modelo nunca es una orden ni una aprobación. El modelo no toca tu disco: escribe un plan, y el harness decide si lo ejecuta.
2. **Leer va por regla; escribir y ejecutar, solo con tu aprobación del contenido exacto.** La caja enseña el diff o cada palabra de la orden, y la aprobación queda atada a su hash: si algo cambia, ya no vale.
3. **Nunca se reenvía.** Si una pregunta sale y la respuesta no termina, queda `uncertain`. Repetirla es una decisión tuya, porque un reenvío dejaría dos turnos en la conversación de Copilot.
4. **Un nivel de deshacer.** Antes de cada cambio se guarda una copia; `/undo` vuelve a ella con su caja. No hay rehacer ni varios niveles.

## Lo medido

Solo cifras con recibo en el repo (o la medición del propietario que se cita como tal). Todas, en macOS y en la página real salvo donde se dice.

| Qué | Cifra | De dónde sale |
|---|---|---|
| Una pregunta corta en una conversación abierta, antes de optimizar | unos 11 s (14,2 s la primera) | 2026-11-26, plan por hitos, «El problema de la velocidad» |
| Pregunta en la misma pestaña, sin recargar | 12 056 → 6909 ms por pregunta | 2026-11-28, `openspec/changes/copilot-turn-speed/design.md`, «Medido» |
| Lo mismo, repetido por el dueño | 11 520 → 6967 ms por pregunta | 2026-11-29, `copilot-turn-speed/tasks.md`, vuelta C |
| Pestaña reutilizada y fin por la señal de la página (`stop_hidden + 500 ms`) | unos 12,2 s → 6,2 s por pregunta | medición del propietario, 2026-11-29 |
| ¿Copilot escribe planes válidos? | `/plan` válido a la primera en todos los casos probados; `/agent` en 2 envíos, 14 s con la pestaña reutilizada (36 s sin ella) | 2026-11-28/29, a mano, `openspec/changes/code-mode/tasks.md` 5.4 |
| Caracteres enviados por el bucle de la demo, sin repetir reglas y catálogo en las vueltas 2 y siguientes | 6 865 → 4 435 | 2026-11-29, Mock, `loop-prompt-economy` (plan por hitos, V2) |

Lo que enseñan esas cifras: **la mayor parte del tiempo era espera del propio harness**, no de Copilot (recargar la página, esperar 4 s «sin cambios» para saber que la respuesta terminó). Quitar esa espera propia es lo que más rindió. Y el fin por señal no se dio por bueno hasta medirlo: en la primera medida real ninguna regla valió, porque la sonda no leía bien las respuestas largas al final de una conversación, y hubo que arreglar la sonda (PR #64) antes de volver a medir.

## Lo que cazaron las revisiones independientes

Cada cambio importante pasó por una revisión independiente antes de fusionarse, y casi siempre encontró algo que los tests no veían. Algunos ejemplos, con su registro:

- **Una respuesta cortada que parecía completa.** Con una página que oculta el botón de parar un momento entre dos fases, el fin rápido devolvía 65 de 122 caracteres como `completed`. Desde entonces el harness vuelve a leer tras el fin por señal y la sonda rechaza una regla que se adelanta (`copilot-turn-speed`, D7).
- **Leer la respuesta por su posición.** En una conversación larga la página quita los turnos antiguos, y un índice recordado pasaba a señalar otra cosa (o nada): la pregunta podía acabar `uncertain`. Ahora la respuesta se lee por su elemento (`copilot-turn-speed`, D12; PR #64).
- **El mismo cambio, otra vez.** El modelo podía volver a proponer un cambio que rechazaste añadiendo una línea de contexto, y salía otra caja. Ahora se reconoce por su efecto (el mismo fichero con los mismos bytes) y hay un tope de rechazos por mensaje (`agent-by-default`, R1).
- **Ejecutar órdenes** (`code-run`, tres revisiones, PR #63 y #65): en Windows la búsqueda del programa miraba también la carpeta actual; una clave privada cortada entre el principio y el final de la salida no se ocultaba; el texto decía «se terminó el árbol de procesos» con un proceso que seguía vivo; el botón Approve se habilitaba con la cabecera de la caja cortada; una orden del modelo podía leer `.env` y su salida, solo redactada, volvía al modelo. Todo se corrigió o se dijo en claro, cada arreglo con un test que se vio fallar primero (`openspec/changes/code-run/design.md`, las tres «Revisión independiente»).

Por qué importa: **quien escribe el código lo lee con sus propias suposiciones**, y los tests comprueban lo que su autor pensó. Una segunda lectura sin esas suposiciones busca lo que nadie pensó. Por la misma razón cada control tiene que haber dicho **NO** alguna vez (un test que falla antes del arreglo, o un mutante que el test caza): un control que nunca rechazó nada es un control que nadie ha comprobado.

## Límites, dichos en claro

- **No hay sandbox.** Una orden aprobada corre con tu cuenta: puede leer, cambiar y borrar tus ficheros y usar la red. El harness enseña exactamente qué va a correr y espera tu aprobación; no aísla nada.
- **Varios segundos por vuelta.** Aun optimizado, cada envío a Copilot cuesta unos 6 s, y una tarea de varias vueltas, decenas de segundos. Nunca será tan rápido como un agente con API.
- **Microsoft puede cambiar la página o limitar la cuenta.** Un cambio de la interfaz rompe la medida y hay que volver a pasar la sonda. Por eso se envía lo justo y nunca en paralelo.
- **No enseñar credenciales al modelo es de mejor esfuerzo.** El harness no abre `.env` ni ficheros de claves, rechaza una orden del modelo que los nombre y retiene las líneas de salida que parecen una credencial. Pero un programa puede leerlos por su cuenta (`grep -r password .`) o un secreto puede tener una forma desconocida: la barrera de verdad es la caja.
- **Windows, en parte sin probar.** El código es el mismo en las dos plataformas, sin ramas por sistema, pero varias pruebas de Windows siguen en NOT RUN (`docs/runbook/workspace-tools.md`, «Windows»).
- **El harness no sabe cuánto ocupa la conversación** en el lado de Copilot: todavía no resume ni abre otra conversación cuando se alarga.

## Lo que viene

Decisión del dueño del 2026-11-29: **cerrar el MVP antes de abrir frentes nuevos**. Después, en este orden:

1. **Memoria:** que el harness proponga notas al cerrar la sesión y las cure contigo, siempre con aprobación (Hito 3).
2. **Instalar servidores MCP con code mode:** añadir un servidor sin escribir JSON a mano, y que sus herramientas entren en el plan (`mcp-install`).
3. **Resumir el contexto, `AGENTS.md` y «permitir siempre»:** abrir otra conversación con un resumen cuando la actual se alarga; leer las instrucciones de la carpeta como datos; menos cajas en tareas largas con reglas estrechas que nacen de tu aprobación.
4. **Subagentes en pestañas:** otra conversación de Copilot, en serie, para explorar sin llenar la principal.
5. **Rutina diaria:** Outlook, Teams y Planner por la web (Hito 4).

El plan completo, con el estado de cada paso: [`docs/plan/2026-11-27-plan-por-hitos.md`](../plan/2026-11-27-plan-por-hitos.md).

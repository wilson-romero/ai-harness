# plan-references

## ADDED Requirements

### Requirement: Formato de la versión 2
El harness SHALL aceptar planes `ai-harness/plan/2`, que admiten todo lo de la versión 1 y además, en `args`, valores `{"$ref": "PASO.CAMPO"}` y un campo opcional `return`. Una referencia SHALL nombrar un paso anterior y de 1 a 4 claves de objeto o índices de lista. SHALL NOT admitirse expresiones, operadores, concatenaciones, condiciones, bucles ni funciones.

#### Scenario: Una expresión
- **WHEN** un plan lleva `{"$ref": "a.count + 1"}` o `{"$ref": "a.items[*].id"}`
- **THEN** se rechaza al leerlo y no arranca ningún servidor

#### Scenario: Un paso posterior
- **WHEN** el paso `a` referencia al paso `b`, que va después
- **THEN** se rechaza al leerlo

#### Scenario: Versión 1
- **WHEN** un plan `ai-harness/plan/1` lleva un `$ref`
- **THEN** se sigue rechazando como hoy

### Requirement: Resolución de una referencia
Una referencia SHALL resolverse sobre el resultado estructurado del paso si casa con su esquema de salida por forma, o sobre su único bloque de texto si es JSON estricto. Si no hay JSON, SHALL fallar con `ref_not_json`; si falta el campo, con `ref_missing`. En `args`, el valor resuelto SHALL ser una cadena, un entero o un booleano y SHALL pasar las comprobaciones del argumento en el momento de la llamada; si no, el plan SHALL fallar en ese paso y los siguientes SHALL NOT correr.

#### Scenario: Pasar un valor
- **WHEN** el paso `a` lee `demo-alpha` y el paso `b` lleva `{"project": {"$ref": "a.project"}}`
- **THEN** el servidor sintético recibe en `b` el valor `demo-alpha` y el modelo no recibe el resultado de `a` salvo que esté en `return`

#### Scenario: Un valor que no cumple el argumento
- **WHEN** el valor resuelto es más largo que el `max_length` del argumento
- **THEN** el plan falla en ese paso con `argument_invalid` y el servidor no recibe esa llamada

### Requirement: Topes de las referencias
Un plan SHALL tener como mucho 16 referencias; un valor resuelto, como mucho 4 096 bytes; `return`, como mucho 16 claves, 4 096 bytes por paso y 12 288 por plan. Por encima, SHALL rechazarse o fallar con `ref_limit`.

#### Scenario: Diecisiete referencias
- **WHEN** un plan lleva 17 referencias
- **THEN** se rechaza al leerlo con `ref_limit`

### Requirement: Los pasos ask son terminales
Una referencia SHALL apuntar solo a un paso de lectura. Una referencia a un paso de una herramienta `ask` SHALL rechazarse al leer el plan con `ref_to_ask_step`. El resultado de un paso `ask` SHALL poder ir en `return`.

#### Scenario: Encadenar un efecto
- **WHEN** el paso `c` referencia el resultado del paso `b`, que es `ask`
- **THEN** el plan se rechaza al leerlo con `ref_to_ask_step`

### Requirement: Aprobación con argumentos resueltos
Antes del primer paso `ask` de un plan con referencias, el harness SHALL resolver los argumentos de todos sus pasos `ask` y SHALL mostrar en la caja la lista exacta de llamadas con sus argumentos canónicos ya resueltos, ligada a su hash. Lo enviado SHALL ser exactamente lo aprobado. La caja SHALL NOT mostrar nunca una plantilla con referencias como lo que se aprueba.

#### Scenario: Un efecto que depende de una lectura
- **WHEN** un plan lee un proyecto y llama a una herramienta `ask` con un argumento tomado de esa lectura
- **THEN** la caja muestra el valor leído en el argumento, y el servidor recibe esos mismos bytes

#### Scenario: Un resultado hostil
- **WHEN** la lectura devuelve un valor que intenta parecer una línea del harness o una aprobación
- **THEN** la caja lo muestra como texto ajeno dentro del argumento y nada se envía sin aprobarla

#### Scenario: Rechazo
- **WHEN** la persona rechaza la caja de efectos
- **THEN** ningún paso `ask` se envía y las lecturas ya hechas quedan registradas

### Requirement: Solo return vuelve al modelo
En `/agent`, tras un plan `plan/2` con `return`, la vuelta siguiente SHALL llevar solo los valores de `return` y el estado de cada paso. Los demás resultados SHALL mostrarse a la persona y SHALL NOT enviarse al proveedor, y el harness SHALL decir cuántos se mostraron sin enviarse.

#### Scenario: Minimización
- **WHEN** un plan de tres lecturas devuelve en `return` un solo campo de la tercera
- **THEN** el texto enviado en la vuelta siguiente contiene ese campo y ningún otro dato de las tres lecturas

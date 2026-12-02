## MODIFIED Requirements

### Requirement: Buscar en la segunda memoria
Con vault configurado y la memoria encendida, el catálogo del agente y de `/plan` SHALL ofrecer `memory.search` con `terms` (obligatorio), `synonyms` y `translation` (opcionales), cada uno de hasta 64 caracteres y entre los tres hasta 24 palabras, y `limit` (1 a 20, 10 por defecto). SHALL devolver, una por línea y de la más a la menos relevante, las notas que tienen **alguna** de esas palabras en su ruta, frontmatter o texto: capa, ruta, id corto, `type`, `updated`, coincidencias y un fragmento redactado de 160 caracteres, cuántas quedaron fuera, y en 4 KiB como mucho.

#### Scenario: Una búsqueda encuentra una lección
- **WHEN** el Mock propone `memory.search` con `terms` `reintentos` sobre el vault sintético
- **THEN** el resultado contiene `Lecciones/2026-11-10-reintentos-idempotentes.md` con la capa `lección`

#### Scenario: Buscar por nombre y por frontmatter
- **WHEN** el Mock busca una palabra que solo está en el nombre de un fichero, o solo en las etiquetas de una nota
- **THEN** el resultado contiene esa nota

#### Scenario: Términos de más
- **WHEN** el Mock propone `memory.search` con 25 palabras entre `terms`, `synonyms` y `translation`, o con más de 64 caracteres en uno de ellos
- **THEN** la llamada se rechaza con `bad_arguments` y no se recorre el vault

#### Scenario: Una palabra que el vault no tiene no vacía la búsqueda
- **WHEN** el Mock busca `reintentos inexistente-xyz` sobre el vault sintético
- **THEN** el resultado contiene `Lecciones/2026-11-10-reintentos-idempotentes.md` en el primer puesto

#### Scenario: La traducción en la misma llamada
- **WHEN** una lección dice «una ruta demasiado larga falla en Windows» y el Mock busca `terms` `path too long` sin `translation`, y después con `translation` `ruta demasiado larga`
- **THEN** la primera búsqueda no la encuentra y la segunda la pone primera

## ADDED Requirements

### Requirement: Mayúsculas y acentos no cuentan
`memory.search` SHALL comparar las palabras sin mayúsculas ni acentos, igual en la nota y en lo buscado (NFKC, sin mayúsculas, y cada carácter en NFKD sin sus marcas ni caracteres invisibles de formato), antes de partir el texto en palabras, y SHALL mostrar la línea de la nota tal como está escrita. Una palabra unida con `-`, `.` o `_` (`uv.lock`, `journal_mode`) SHALL buscarse entera.

#### Scenario: Sin tilde encuentra con tilde, y al revés
- **WHEN** una nota dice `configuración` (también escrita en NFD) y el Mock busca `configuracion`, o una nota dice `configuracion` y el Mock busca `CONFIGURACIÓN`
- **THEN** esa nota sale primera y su fragmento muestra la línea con el acento que tiene en la nota

#### Scenario: Una palabra con acento es una sola palabra
- **WHEN** una nota dice `configuración` en NFD, o con un guion blando o un espacio de ancho cero dentro
- **THEN** cuenta como una sola palabra, `configuracion`, y no como trozos

#### Scenario: Un identificador se busca entero
- **WHEN** una nota dice `uv.lock`, otra dice `uv` y `lock` por separado y otra `xuv.lockfile`, y el Mock busca `uv.lock`
- **THEN** solo sale la primera; buscar `lock` encuentra también la primera

#### Scenario: Una credencial plegada se retiene
- **WHEN** una nota tiene la línea `contraseña: <valor>` con la `ñ` en NFD, o `ｐａｓｓｗｏｒｄ: <valor>`, o `pássword: <valor>` con un acento combinado, y el Mock busca `contraseña` o `password`, o lee la nota
- **THEN** la línea sale retenida (`[withheld: looked like a credential]`) y el valor no aparece; lo mismo en una captura de un turno con esa línea

### Requirement: El orden de los resultados
`memory.search` SHALL ordenar por BM25 calculado en cada llamada sobre las notas que la búsqueda puede mostrar: una palabra que tienen pocas notas pesa más que una que tienen muchas, una nota con más de las palabras buscadas pesa más, y una nota larga no gana solo por repetir una palabra. Las palabras de la ruta de la nota SHALL contar tres veces.

#### Scenario: La palabra rara manda
- **WHEN** seis notas tienen `zorvex` y una sola tiene `quilmar`, todas del mismo largo, y el Mock busca `zorvex quilmar`
- **THEN** la nota con `quilmar` sale primera

#### Scenario: Una nota larga no gana por repetir
- **WHEN** una nota corta tiene `zorvex` una vez y otra cuarenta veces más larga lo tiene dos veces
- **THEN** la nota corta sale primera

### Requirement: Capturas detrás y empates estables
La puntuación de una captura del harness SHALL contar tres cuartos, y a igual puntuación una nota que no es captura SHALL ir antes; después, `updated` de la más reciente a la más antigua y la ruta en orden alfabético. El mismo vault y la misma búsqueda SHALL dar siempre el mismo orden.

#### Scenario: Una captura larga no entierra la lección
- **WHEN** una lección corta nombra `zorvex` una vez y una captura más nueva y larga lo repite diez veces
- **THEN** la lección sale primera

#### Scenario: A igual relevancia, la nota curada primero
- **WHEN** una nota curada antigua y una captura nueva tienen el mismo texto
- **THEN** la nota curada sale antes que la captura

#### Scenario: Una captura claramente mejor sigue ganando
- **WHEN** una captura tiene las cuatro palabras buscadas y una nota curada solo una
- **THEN** la captura sale primera

#### Scenario: Empates estables
- **WHEN** tres notas tienen el mismo texto con `updated` distintos o iguales
- **THEN** salen de la más reciente a la más antigua y, a igual fecha, por ruta, en cada llamada

### Requirement: Lo oculto no mueve lo visible
`memory.search` SHALL dejar fuera lo que no puede mostrar (un nombre que nunca se lee, `Memoria/Archivo/`, una preferencia comprobada con `/recall prefs off`, las capturas de la sesión en curso) **antes** de contar nada para el orden: cuántas notas tienen una palabra y su largo medio se cuentan solo sobre las visibles, de modo que las filas con esa nota y sin ella son idénticas byte a byte y solo los contadores de la cabecera dicen que estaba.

#### Scenario: Una nota oculta no cambia el orden
- **WHEN** dos notas visibles empatan, una con `zorvex` y otra con `quilmar`, y se añade una nota oculta (por cualquiera de las cuatro razones) que repite `zorvex`
- **THEN** las filas de `memory.search` `zorvex quilmar` son idénticas a las de antes, en el mismo orden

### Requirement: Lo oculto ocupa plaza en los topes del recorrido
El recorrido elige las 2 000 capturas más recientes y como mucho 20 000 ficheros antes de abrir ninguno; cualquier nota que el recorrido acepta y la búsqueda luego oculta (una captura de la sesión en curso, un nombre de secreto, un nombre de la lista cerrada de la carpeta de trabajo o una preferencia comprobada con `/recall prefs off`) SHALL ocupar una de esas plazas, y la cola de `memory.search` SHALL decir que el recorrido dejó notas fuera.

#### Scenario: Una captura de la sesión en curso en el tope
- **WHEN** el tope de capturas es 3, hay tres capturas visibles con `quilmar` y se añade una captura más nueva de la sesión en curso
- **THEN** la búsqueda de `quilmar` lista dos capturas y su cola dice `1 older capture(s) left out`

### Requirement: Una búsqueda acotada en tiempo
`memory.search` SHALL leer el vault en tiempo lineal en su tamaño, sin índice ni estado en disco y sin expresiones que retrocedan sobre una línea larga.

#### Scenario: Un megabyte hostil
- **WHEN** una nota tiene un megabyte de una sola palabra sin fin, o de `a-a-a-…` sin cerrar
- **THEN** sus palabras se cuentan en menos de 5 s

#### Scenario: Dos mil notas
- **WHEN** el vault tiene 2 000 notas
- **THEN** una búsqueda termina en menos de 20 s

#### Scenario: Notas de muchas líneas
- **WHEN** cuatro notas tienen 330 000 líneas con la palabra buscada cada una y la mejor línea es la última
- **THEN** la búsqueda termina en menos de 5 s, porque el fragmento deja de pesar líneas tras la primera que reúne todos los términos de la nota o tras 1 000 líneas con algún término

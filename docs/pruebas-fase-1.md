# Pruebas de fase 1: cómo lanzarlas y entenderlas

Una sola orden ejecuta las pruebas de la fase 1, escribe un informe en
español sencillo y pide a un agente que explique los fallos. La nota la
pone siempre un programa; el agente solo explica y su salida nunca cambia
el resultado.

## Las dos órdenes

```sh
# Rápida: estática + puerta sin servicios + 10.000 documentos + defectos.
# Nunca usa Skynet, ni LLM, ni llama al explicador.
scripts/phase1-agent.sh quick

# Completa: todas las etapas (Skynet, GPU) y después el explicador.
scripts/phase1-agent.sh full
```

El código de salida es el de las pruebas (0, 1, 2 o 3), nunca el del
explicador. Si el explicador cae o dice «todo aprobado» con fallos, se
ignora y el código no cambia.

## Lanzar sin estar delante

El script ya impide que el equipo se suspenda mientras trabaja. Para
dejarlo de fondo y marcharse:

```sh
nohup scripts/phase1-agent.sh full > ~/.local/share/ragmur/fase1.log 2>&1 &
```

## Mirar cómo va

- `quick`: trabaja en `eval/results/phase1/per_query/quick-<fecha>/`. Al
  acabar deja `quick.json`, `informe.md` y `fallos-publicos.json`.
- `full`: primero imprime un `run_id`. Con ese identificador:
  - `uv run python -m eval.phase1 status <run_id>` — estado y latido.
  - `uv run python -m eval.phase1 report <run_id>` — resumen JSON y código.
  - Los logs de cada etapa están en el mismo directorio (`static.log`,
    `suite.log`, `nli.log`, `search.log`, `service.log`).
- Repetir `status` cada minuto es suficiente; la shell corta a los 120 s,
  así que conviene un `status` por llamada, sin prisas.

## Parar

```sh
uv run python -m eval.phase1 cancel <run_id>
```

`cancel` mata al trabajador, cierra túneles y retira solo los recursos de
esa ejecución (etiquetados con su `run_id`). Nunca toca el despliegue.

## Entender el resultado

`informe.md` tiene cinco partes, en español sencillo:

1. **Lo que está verde**: etapas que pasaron.
2. **Lo que está rojo**: etapas que fallaron, con el motivo.
3. **No probado**: etapas que no llegaron a ejecutarse.
4. **Fallos ya conocidos**: defectos D1-D8, reproducidos a propósito. Que
   salgan es lo esperado; no bloquean.
5. **Siguiente decisión**: qué hacer según el código.

Códigos: 0 es todo bien. 1 es fallo duro (hay que parar y mirar). 2 es
fallo de infraestructura (hay que reintentar; no dice nada de la
calidad). 3 es fallo de calidad publicado en rojo (se decide en U01).

`fallos-publicos.json` lleva hasta 50 fallos elegidos con semilla fija
(repetible). Solo contiene motivos y detalles sintéticos: nunca texto de
consultas, citas, sellados, secretos ni datos privados.

`explicacion.md` (solo en `full`) es la salida del agente `critica`,
llamado en solo lectura y con plazo. Empieza avisando de que **no cambia
la nota**. Si el agente no responde, el fichero lo dice y la nota sigue
igual.

## Elegir el verificador con `nli_select` (ciclo V)

`eval/phase1/nli_select.py` no mide nada: aplica las reglas congeladas del
plan a filas ya medidas y escribe la tabla con la que se decide el ganador.
Toda comparación usa valores redondeados a 4 decimales.

Entradas:

- `--base RUTA`: salida del cálculo NLI de la base
  (`{"model", "revision", "rows": [...]}` con filas `id, y, kind, e, c`;
  filas EU opcionales en `eu_rows` con los mismos campos).
- `--candidate NOMBRE=RUTA` (repetible): otro modelo NLI con el mismo formato
  y los mismos ids que la base.
- `--llm NOMBRE=RUTA` (repetible): `llm-rows.jsonl` de V05, una fila por par
  con `id, y, kind, set` (`inferes` o `eu`) y `v`.
- `--binary NOMBRE`: el candidato es binario (como C4: nunca contradice).
  Solo no puede ganar; su combinación AND sí.
- `--llm-unstable NOMBRE`: el LLM tuvo formato inestable en el piloto.
- `--costs RUTA`: JSON `{nombre: {ms_per_pair, fits}}` con la sonda de V03
  (`fits` dice si cabe en VRAM junto a los otros dos modelos).
- `--hardware TEXTO`: se publica con cada cifra.

```sh
uv run python -m eval.phase1.nli_select \
  --base eval/results/per_query/<run-base>/nli-rows.json \
  --candidate c2=eval/results/per_query/<run-c2>/nli-rows.json \
  --costs eval/results/costs-2026-11-26.json \
  --hardware "RTX 5080" \
  --out-md eval/results/nli-select-2026-11-26.md \
  --out-json eval/results/nli-select-2026-11-26.json
```

Qué hace, en este orden: valida que no falten ni sobren ids y que las
mitades cuadren con `half_of` (si no, sale con 2 sin escribir tabla);
barre el umbral 0,50–0,95 en selección (menor FS con recall ≥ 0,50; empate:
mayor recall, después menor umbral); publica selección, confirmación y
global con n e intervalo de Wilson del FS; aplica R1 (confirmación), R2
(EU dev contra la base de V03) y R3 (coste, solo NLI); combina
AND(base, X) con rejilla 10×10; y elige ganador (elegible + R1 + R2
(+ R3 si es NLI solo); desempate: menor FS, mayor recall, menor coste).
Sin filas EU de la base ningún candidato es elegible. Si nadie gana, el
resultado es «se mantiene el modelo actual».

## Segunda prueba EU y sonda de coste (V03)

Cada ejecución `nli` mide, además de la práctica InferES, los 233 pares EU
de desarrollo y el coste del modelo. La nota de la etapa sigue saliendo
solo de InferES: EU y coste solo informan.

### Generar `eu_dev.json`

El portátil lee `eval/eu_nli_dev.yaml` (revisado a mano) y escribe una fila
por afirmación en `eval/.datasets/phase1/prepared/eu_dev.json`:

- `id` une caso y posición: `<caso>#<n>`.
- Cada fila trae `premise`, `hypothesis` (el texto de la afirmación),
  `label` (`supported`, `contradicted` o `unsupported`) y `document_id`.

Falla cerrado si algún caso trae otro `split`, si no hay 233 afirmaciones
o si se intenta abrir el sellado `eval/eu_nli_test.yaml` (se rechaza por
su nombre antes de tocar el disco). El fichero viaja al contenedor junto a
`nli.json`, como parte de la lista cerrada `TRAVEL_FILES` (solo ficheros
nombrados, nunca el directorio entero). Regenerarlo es repetir `prepare`:
no hay orden separada.

### Leer la sonda

La salida del cálculo trae `eu_rows` (una fila por par EU con `id`, `y`,
`kind`, `e` y `c`, puntuada con el mismo verificador y un solo texto) y
`probe`:

- `pairs`: 64 (los primeros pares principales), `batch_size`: 8 (el del
  servicio), `warmup_batches`: 1 y `repeats`: 3.
- `ms_per_pair`: mediana de las tres repeticiones.
- `peak_mb`: pico de `torch.cuda.max_memory_allocated` en MB (`None` sin
  CUDA); `cuda_available` lo confirma.
- `load_s` y `download_s` siguen a nivel superior: segundos de carga del
  modelo y de descarga de pesos (0,0 si salió de la caché).

El resumen `nli.json` añade `eu` (FS y recall EU con intervalo de Wilson,
calculados con los umbrales medidos) y `host_probe`:

- `ollama_models`: modelos cargados en Ollama antes de medir (vacío es
  descargado; `None`, que la comprobación falló).
- `deploy_api_on`: si el despliegue propio seguía encendido (su VRAM
  cuenta al leer el pico).

## Medir otro candidato NLI (ciclo V)

La etapa `nli` mide por defecto el modelo del servicio. Con
`RAGMUR_NLI_CANDIDATE=<id>` mide un candidato del registro cerrado
(`eval/phase1/candidates.py`: `base`, `mdeberta`, `C2`, `C4`, todos MIT):

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
RAGMUR_NLI_CANDIDATE=C2 uv run python -m eval.phase1 start --only static nli
```

Qué pasa: el portátil traduce el `id` a `NLI_MODEL` y `NLI_REVISION`, y los
pasa al contenedor. Un `id` fuera del registro falla en el portátil antes
de tocar Skynet. Sin candidato, `RAGMUR_NLI_MODEL` (N02) sigue funcionando
igual.

Un candidato distinto de `base` se descarga dentro del contenedor
desechable (`HF_HUB_OFFLINE=0` con caché en `/tmp/candidates`, que muere
con él; solo pesos `safetensors`); el volumen de modelos sigue montado de
solo lectura. C1 y C3 cargan el tokenizador de
`FacebookAI/xlm-roberta-large`, porque sus repositorios solo traen
`sentencepiece.bpe.model` y esa librería no está instalada. C4 es binario
(`entailment` frente a `not_entailment`): nunca contradice y su
contradicción vale 0,0.

El cálculo escribe su PID al arrancar y, si la descarga, la carga o la
puntuación fallan, un marcador de error con el motivo. La etapa sale con
error al ver ese marcador, o si el proceso del cálculo ya no vive sin
dejar salida: ningún fallo espera al plazo de 5.400 s.

La salida completa del cálculo queda en `nli-rows.json` del directorio de
la ejecución (`eval/results/phase1/per_query/<run_id>/`, ignorado por Git).
`nli.json` publica el resumen con candidato, modelo, revisión,
tokenizador, tipo de etiquetas (`three-way` o `binary`) y segundos de
descarga y de carga.

Nota de la noche: si C2 falla dos veces por descarga o red, se usa C4
(1,1 GB) como prueba de la vía de descarga y la comprobación de cifras de
C2 queda anotada como no hecha. Si C2 carga pero da otras cifras, la fase
queda Blocked (fallo real).

## Medir un LLM como verificador (V05)

Un LLM (modelo de lenguaje grande: una IA que escribe) puede actuar como
verificador bajo prueba: lee cada texto y dice si apoya, contradice o no dice
nada sobre la afirmación. La orden `llm_verify` lo mide sobre los mismos pares
que el NLI, sin cambiar ningún valor por defecto del servicio.

```sh
export LLM_MODEL=ollama_chat/gemma4:12b
export LLM_API_BASE=http://100.92.24.54:11434
export LLM_TIMEOUT_SECONDS=120
uv run python -m eval.phase1.llm_verify \
  --prepared eval/.datasets/phase1/prepared/nli.json \
  --eu-prepared eval/.datasets/phase1/prepared/eu_dev.json \
  --prompt eval/phase1/prompts/verify_llm_v1.md \
  --out /tmp/llm/llm-rows.jsonl
```

Qué hace, en este orden:

- Comprueba `GET /api/tags`: si el modelo no está listado, sale con 2 sin
  medir. Nunca descarga modelos.
- Mide en orden fijo: mitad de confirmación, EU dev y mitad de selección,
  con `temperature=0`, `seed=7` y 4 peticiones a la vez. El tope de respuesta
  (`max_tokens`) va por modelo: `gemma4:12b` y `gpt-oss:20b` usan 1024 y el
  resto usa `LLM_MAX_TOKENS` o 256. El motivo: los modelos que piensan
  (`thinking`) gastan el presupuesto en el razonamiento interno y con pares
  reales agotan 256 dejando la respuesta vacía; con 1024 cabe el pensamiento
  y la respuesta. El flag `--max-tokens` manda sobre el mapa, y el mapa manda
  sobre el entorno. El valor usado queda en el resumen (`settings.max_tokens`).
- El razonamiento interno (`think`) también va por modelo: `gemma4:12b` mide
  con `think=False` y el resto no envía nada (el modelo decide). El motivo:
  `gemma4:12b` piensa en campo aparte y con pares reales no termina nunca
  (ni 1024 tokens bastan y el contenido llega vacío); con `think=False`
  responde en 12 tokens. El flag `--think on|off|auto` manda sobre el mapa
  (`auto` es el mapa) y el mapa manda sobre no enviar nada. El valor usado
  queda en el resumen (`settings.think`).
- Ante una respuesta ilegible, reintenta una vez con un recordatorio de
  formato. Si sigue ilegible, cuenta como `unsupported` y queda marcada como
  inválida. Nunca cuenta como apoyo.
- Escribe `llm-rows.jsonl` fila a fila y un latido cada 30 s. Al reanudar,
  salta los ids ya hechos.
- Para al agotar `--budget-min` (120 por defecto) y conserva lo medido.
- Guarda junto a las filas un resumen con modelo, id de Ollama, SHA-256 del
  prompt, ajustes, ms por par (p50 y p95) y la foto de `ollama ps` y
  `nvidia-smi` al principio y al final.
- La foto de máquina se toma donde corre la orden; como Ollama y la GPU están
  en Skynet, el orquestador pasa `--ssh-host skynet-ts` para ejecutar esas dos
  órdenes por SSH en ese anfitrión (sin pedir clave, con 10 s de límite; vacío
  significa en local). Por SSH, `ollama ps` corre dentro del contenedor
  (`docker exec ollama-general ollama ps`) porque el programa no existe en el
  anfitrión; en local sigue siendo `ollama ps`. Si
  el SSH falla, se registra el motivo sin tumbar la medida.

El piloto solo mira formato y tiempo sobre 100 pares fijos de selección:

```sh
# ... mismas variables y ficheros ...
uv run python -m eval.phase1.llm_verify ... --out /tmp/llm/piloto.jsonl --pilot 100
```

Si menos del 95 % sale legible a la primera, se permite un único ajuste de
formato (texto de formato del prompt, `max_tokens` o nivel de razonamiento),
nunca de criterio, y se anota en el informe. Si el segundo piloto también
falla, el modelo queda como «formato inestable» y no se mide entero
(`nli_select` lo marca con `--llm-unstable` y deja de ser elegible).

La nota final la pone `nli_select` contra las etiquetas del conjunto: el LLM
nunca etiqueta ni decide la aceptación.

## Reglas que no se rompen

- Estas etapas no usan el Docker del portátil: salen con
  `DOCKER_HOST=unix:///nonexistent` para que todo corra en Skynet, que solo crea
  recursos `ragmur-p1-<run_id>-*`. Para otras pruebas, el Docker del portátil sí se puede usar.
- El `quick` nunca llama a `opencode`. El `full` sí, una vez, con plazo, y
  el runner no depende de su éxito.
- Los sellados (conjuntos reservados de evaluación) no se descargan ni se
  evalúan; el paquete público falla cerrado si aparece uno.

## Piloto de coste (etapa `pilot`, R00c)

El piloto mide cuánto cuesta cada examen largo antes de lanzarlo, con los
modelos reales (bge-m3, BM25, reordenador y NLI) en contenedores
desechables de Skynet. El portátil prepara ficheros pequeños (5.000
pasajes y 100 consultas de MIRACL-es, 300 documentos de MLDR-es y 50 PDF
reales de UniDoc-Bench del dominio `finance`, que viajan al contenedor
como el resto de preparados) y el contenedor hace el trabajo (extraer,
trocear, incrustar, guardar, buscar y verificar). La salida vuelve como
JSON y la etapa escribe `eval/results/pilot-<fecha>.md` y `.json` con la
tabla de medidas y los tamaños fijos propuestos para R03, R04 y R05b.

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
uv run python -m eval.phase1 start --only static pilot
```

Mide: minutos por 1.000 pasajes y por 1.000 chunks, segundos por PDF,
latencia p50/p95 con reordenador, tiempo de 100 pares NLI, pico de VRAM
(`nvidia-smi` antes y durante, más el pico del proceso), disco libre en
portátil y Skynet, y bytes de Qdrant por millar. Limpia siempre sus
recursos (éxito, fallo o cancelación) y nunca toca `ragmur_deploy*`.

## Etapa fuzz (R02): Schemathesis contra la API real

El fuzzing prueba con entradas raras generadas por un programa, en lugar
de casos escritos a mano. Schemathesis lee `/openapi.json` y genera
peticiones válidas e inválidas contra cada operación de la API desechable
de Skynet (la misma que levanta la etapa `service`: PostgreSQL, Qdrant y
modelos reales aislados con el código del commit).

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
uv run python -m eval.phase1 start --only static fuzz
```

Qué hace, en este orden:

- Crea dos tenants con su clave y un documento con marcador único en cada
  uno (un texto inventado que solo vive ahí), más un segundo dueño dentro
  del primer tenant. Si alguna respuesta ajena contiene ese texto, hay fuga.
- Descarga `/openapi.json` por el túnel y lo fija en la ejecución: es el
  contrato que se prueba.
- Pasa Schemathesis con clave (semilla fija `20261204`, 200 ejemplos por
  operación) y comprueba en cada respuesta: que el código esté en la lista
  cerrada de `ARCHITECTURE.md` (401, 404, 409, 413, 415, 422, 429 con
  `Retry-After`, 503, más 2xx; el 408 solo vale en la subida), que el cuerpo
  cumpla el esquema declarado, que el tipo de contenido sea el esperado,
  que ningún 5xx salga del contrato 503, que todo error traiga su código
  estable (`code` + `detail`) y que el 429 traiga `Retry-After`.
- Repite la pasada sin clave: en `/v1/*` solo vale el 401 (los límites que
  actúan antes de la autenticación, como el 413 por cuerpo gigante, también
  se aceptan; un 2xx sin clave sería un defecto grave).
- Vuelve a pedir los 503 de búsqueda y verificación que salgan: si se
  repiten con la misma entrada, hay un error enmascarado (la desviación
  conocida A5 convierte cualquier excepción en 503).
- Termina con sondas explícitas de aislamiento: con la clave de un tenant
  no debe aparecer ni el texto ni el id del documento del otro, y lo mismo
  entre dos dueños del mismo tenant. 0 fugas es exigible.

El túnel es el punto débil conocido: cada pasada se reintenta con un túnel
nuevo hasta 3 veces antes de rendirse. Schemathesis se lanza con `uvx`
(fijado a `schemathesis@4.33.4`, la última estable con al menos 2 semanas
el día de la medida; ver `DECISIONS.md` §3.43) para no tocar las
dependencias del proyecto. La API desechable arranca con la cuota subida a
1200 peticiones por minuto (el producto sigue en 60): sin ella, cada 429
duerme un minuto entero y el run no termina en plazo; el camino 429 se
cubre igual con una ráfaga final de lecturas baratas hasta ver tres 429,
que comprueba `Retry-After` y el código estable. Las claves de prueba nunca
quedan registradas: la etapa tacha la cabecera `X-API-Key` del tráfico
guardado y del repro antes de analizarlos. Las desviaciones ya aceptadas
(F10, A5, A8) viven en `eval/phase1/fuzz_known.yaml`: la etapa las cita pero no
las cuenta como fallos. El informe versionable queda en
`eval/results/fuzz-2026-12-04.md` y `.json`, con cada hallazgo, su entrada
mínima, su gravedad (alta, media o baja) y su veredicto (defecto del
servicio, defecto del esquema, límite aceptado o decisión para el usuario).

## Verificador frente a conjuntos externos (etapa `nli_ext`, R07)

La etapa `nli_ext` mide cómo responde el NLI actual (mismo modelo y mismo
umbral 0,90, sin cambios) ante documentos largos y otros dominios en inglés:
LLM-AggreFact (`test` y `dev`, este último como diagnóstico aparte) y
AttributionBench (`merged_dev`, `merged_test` y `test_ood`). Las etiquetas
salen de cada conjunto (`attributable` es apoyo; en LLM-AggreFact la etiqueta
1 es apoyo). Las filas sin referencias se saltan y se cuentan. Ningún umbral
se ajusta con estos datos y ningún LLM interviene en nada.

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
uv run python -m eval.phase1 start --only static nli_ext
```

Qué hace, en este orden:

- El portátil convierte cada grupo en un preparado compacto (documento,
  afirmación, etiqueta, fuente y mitad) y lo envía al contenedor desechable
  de Skynet con el código, como en la etapa `nli`. Sin Skynet no hay GPU y
  la etapa queda como error de infraestructura.
- El contenedor puntúa con el verificador real del servicio (con sus
  ventanas sobre el documento largo) y escribe una salida por grupo con el
  máximo de apoyo, la decisión a 0,90, el número de ventanas y las hipótesis
  rechazadas por longitud (en el servicio serían un 422: se cuentan aparte).
- La etapa recoge cada grupo al terminarlo (punto de control): si se
  reanuda, los grupos ya recogidos no se vuelven a calcular. Si el plazo
  corta, vale lo cubierto en el orden de prioridad: AggreFact `test`,
  AttributionBench `test`, `test_ood` y `dev`, AggreFact `dev`.
- El portátil une, calcula el respaldo falso (FS) y el recall de apoyo por
  fuente, por mitad (`selection`/`confirmation`) y por cajones de ventanas
  (1, 2-3, 4-8, 9+), con intervalo de Wilson, y escribe
  `eval/results/nli-ext-<fecha>.md` y `.json` en español sencillo, aparte
  de las cifras de español. Las fuentes con FS por encima del 5 % se listan
  con su causa probable solo si los datos la sostienen.

Aislamiento: no aplica a esta etapa (no usa tenants: solo mide pares
documento-afirmación, sin Qdrant ni claves). Contaminación: la ficha pública
del NLI dice que se entrenó con MultiNLI, Fever-NLI, ANLI, LingNLI y WANLI
traducidos, más el `dev` de XNLI; para AttributionBench y LLM-AggreFact no
consta que los viera. Cada resumen lo repite.

## Verificador de principio a fin (etapa `verify_e2e`, R08)

La etapa `verify_e2e` mide `/v1/verify` como lo usa el servicio, con varios
fragmentos por caso y por la API real, no por pares sueltos. La respuesta
correcta sale de la etiqueta humana de InferES (práctica, temas 1-5) y de
cómo se construyó cada caso. Ningún LLM interviene en nada.

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
uv run python -m eval.phase1 start --only static verify_e2e
```

Qué hace, en este orden:

- El portátil construye los casos con `eval/phase1/verify_cases.py`
  (semilla fija `20261204`): K1 es una frase verdadera (`ent`) con su
  premisa y 2 distractoras de otros temas; K2 es la misma frase solo con 3
  distractoras (nunca su premisa ni su tema); K3 es una frase contradicha
  (`cnt`) con su premisa y 2 distractoras; K4 es una frase neutral con su
  premisa y 2 distractoras. Usa todos los pares `ent` (1.343) y una muestra
  de `cnt` y `neutral` (650 y 650), así cada clase ronda al menos 600 casos.
- Cada caso cae en selección o en confirmación por el hash de su id. Las
  distractoras salen de la misma mitad que el caso y la evidencia propia de
  una mitad nunca distrae en la otra: ningún par aparece en las dos mitades
  (las premisas sí se repiten entre pares por diseño del conjunto; el
  informe dice cuántos textos salen en ambas mitades).
- La etapa levanta la API desechable de Skynet, ingiere cada premisa única
  una vez como TXT pequeño, relee sus chunks desde Qdrant y verifica cada
  hipótesis contra sus 3 fragmentos por el túnel (punto de control cada 100
  casos, con reenlace del túnel hasta 3 veces). Una hipótesis de varias
  frases solo cuenta como apoyada si TODAS apoyan.
- Calcula por programa el respaldo falso (FS: K2+K4+K3 contestados como
  apoyo), el recall de apoyo (K1) y el recall de contradicción (K3), en
  total y por mitad, con intervalo de Wilson, más la tabla contra la medida
  por pares de la etapa `nli` sobre las mismas parejas.
- Termina con sondas de aislamiento: con la clave de otro tenant (o de otro
  dueño) y chunks ajenos debe salir exactamente lo mismo que con ids
  inexistentes (todo `unsupported`, sin evidencia, score 0). 0 fugas es
  exigible.

El informe versionable queda en `eval/results/verify-e2e-2026-12-04.md` y
`.json`, con el modelo, la revisión, el hardware (RTX 5080 de Skynet), el
commit, la nota de contaminación (mDeBERTa se entrenó con el `dev` de XNLI;
InferES no está en su lista) y el idioma (español).

## Resistencia a cortes (etapa `resilience`, R09a)

La etapa `resilience` corta una dependencia (pausa o parada) en plena ingesta,
la reabre y comprueba que cada documento termina `indexed` o en un estado
final documentado (`failed` o `unsupported` con motivo), sin huérfanos entre
PostgreSQL y Qdrant. *Pausar* congela el contenedor (`docker pause`); *parar*
lo apaga (`docker stop`, la conexión se rechaza). Sin Skynet no hay
dependencias que cortar y la etapa queda como error de infraestructura.

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
uv run python -m eval.phase1 start --only static resilience
```

Qué hace, en este orden:

- Levanta PostgreSQL y Qdrant desechables con volúmenes nombrados (para que
  `stop` + `start` conserve los datos) y la API aislada con el código del
  commit, con dos tenants y su clave. Solo crea recursos
  `ragmur-p1-<run_id>-*` con la etiqueta del run y nunca toca
  `ragmur_deploy*` (lo comprueba antes y después).
- Ingiere una base pequeña por la API real (3 PDF de la UE de
  `eval/.pdf_cache/` y TXT con marcador único): deben quedar `indexed`.
- Pausa Qdrant 20 s en plena ingesta de 5 documentos y pausa PostgreSQL 20 s
  en plena ingesta de otros 2 (más un reinicio de la API, que dispara la
  reconciliación documentada del arranque). Después espera terminales:
  `indexed` o `failed`/`unsupported` con motivo, nunca a medias en silencio.
- Para y rearranca Qdrant y PostgreSQL con el volumen intacto: parado, la
  búsqueda responde 503 (nunca 500); rearrancado, lo indexado sigue visible.
  Durante la pausa de Qdrant, búsqueda y verificación responden 503 con su
  latencia anotada; tras reanudar, vuelven a 200.
- Borra un documento (204, detalle 404, 0 fragmentos en Qdrant, repetir 404) y
  repite el borrado con Qdrant pausado (503 con `deleting` conservado, luego
  204 y 404 tras reanudar).
- Sube ficheros malos: bytes aleatorios con extensión PDF (415), PDF
  truncado (202 y luego `failed` con motivo), TXT vacío (`unsupported`),
  fichero de un byte más que `max_upload_bytes` (413) y PDF en blanco de una
  página sin texto (`unsupported`). Ninguno da 500 ni cuelga.
- Termina con la sonda de aislamiento: el tenant B nunca ve fragmentos del
  tenant A (0 fugas).
- Cruza cada documento (filas: id, tenant, estado) con sus puntos de Qdrant
  (leídos solo por `retrieval/store.py`) en el comprobador puro de
  `eval/phase1/coherence.py`: 0 huérfanos, 0 restos, 0 cruzados y 0
  duplicados. Sus unitarios viven en `tests/eval/phase1/test_coherence.py`
  con entradas falsas para cada caso.

Cada escenario informa esperado frente a observado con su veredicto; la etapa
falla ante cualquier 500, huérfano, resto, fuga o cuelgue (plazo de cliente
agotado). El informe versionable queda en
`eval/results/resilience-2026-12-04.md` y `.json`, en español sencillo, con
una fila por escenario (códigos observados, tiempos y conteos de
coherencia).

## Carga y concurrencia (etapa `load`, R09b)

Carga son muchas peticiones a la vez; concurrencia, varias escrituras a
la vez sobre el mismo documento. La etapa `load` mide cuánta carga
aguanta la API desechable de Skynet sin mezclar datos entre espacios.

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
uv run python -m eval.phase1 start --only static load
```

Qué hace, en este orden:

- Levanta PostgreSQL, Qdrant y la API aislados con el código del
  commit, con cuatro tenants (`p1load-a`..`d`), dos dueños por tenant y
  dos documentos pequeños por dueño, cada uno con un marcador único.
- Pasa Locust sin cabeza por el túnel en tres peldaños (5, 25 y 50
  usuarios, aguantando 3-4 minutos cada uno; 11 minutos en total), con
  mezcla fija por usuario (buscar 60 %, verificar 15 %, listar/detalle
  15 %, subir 10 %) y semilla `20261204`. Cada peldaño se reintenta con
  un túnel nuevo hasta 3 veces ante cortes, como en `fuzz`.
- La cuota por clave (6000/min) y por IP (60000/min) de la API desechable
  se suben (el producto sigue en 60 y 120): sin ellas, los limitadores taparía la capacidad de
  inferencia e ingesta y la medida solo diría «el limitador salta», que
  ya se sabe y que `fuzz` cubre con su ráfaga. Los 429/503 con
  `Retry-After` están permitidos y se cuentan; el 500 es fallo duro.
- Tres escenarios concurrentes con hilos: el mismo documento 10 veces a
  la vez (una sola fila por deduplicación, sin fragmentos duplicados);
  20 documentos distintos a la vez entre los 4 tenants (todos
  `indexed`); los mismos bytes en dos tenants a la vez (dos documentos
  sin visibilidad cruzada).
- Termina con sondas explícitas de aislamiento (buscar y leer cruzando
  tenants) y comprueba por programa: 0 respuestas 500, 0 fugas,
  latencias p50/p95/p99 por punto y peldaño, peticiones por segundo,
  parte de 429/503 y el punto de ruptura (primer peldaño con más del
  5 % de errores o p95 doble de la base).

El informe versionable queda en `eval/results/load-2026-12-04.md` y
`.json`, en español sencillo, con una tabla por peldaño, los límites
encontrados («la API aguanta N usuarios con p95 X ms») y el veredicto
de cada escenario concurrente. La cuota subida solo existe en la API
desechable y queda anotada en el informe.

## Conjuntos externos del ciclo R

Un conjunto externo es un grupo de preguntas y respuestas ya hechas por
otras personas, con la respuesta correcta anotada. Sirven para medir la
fase 1 sin inventar casos a mano y sin usar un LLM como juez: la nota la
calcula un programa comparando con la respuesta anotada.

Los datos viven en `~/.local/share/ragmur/external-benchmarks/` (una
carpeta por conjunto, más `_status.tsv` y `_status2.tsv` con el estado de
cada descarga). Esa raíz es de solo lectura: ningún programa del proyecto
escribe en ella. Las copias de trabajo van a `eval/.datasets/external/`
(ignorado por Git). En Git solo entran manifiestos con hashes.

El inventario exacto está en `eval/external/registry.py`: una entrada por
fichero que entra en el ciclo, con su conjunto, su ruta relativa, su
idioma, su origen y su SHA-256 (una huella del contenido: si cambia un
solo byte, la huella cambia). `verify()` devuelve la lista de problemas
(fichero que falta o huella distinta) y `ensure()` falla con
`RegistryError` si hay alguno. La raíz se elige con la variable
`RAGMUR_EXTERNAL_BENCHMARKS` o con la ruta local de arriba.

### Qué entra y qué no entra

Cada fila es una carpeta descargada. Ninguna queda sin fila.

| Carpeta | Entra | Motivo |
|---|---|---|
| `miracl_es_qrels` | Sí (solo `dev`) | Preguntas y juicios en español para el examen de búsqueda R03. El `train` no se usa: bge-m3 ya lo vio al entrenarse. `test-b` no trae etiquetas públicas. |
| `miracl_es_corpus` | Sí | Los 21 ficheros de pasajes donde hay que buscar (`docs-0` a `docs-20`). |
| `mldr_es` | Sí (corpus, `dev` y `test`) | Documentos largos en español para el examen R04. Las preguntas de `train` no se miden: bge-m3 también las vio al entrenarse. |
| `unidoc_bench` | Sí | Preguntas sobre PDF reales por dominio, para ingesta robusta (R05b) y búsqueda sobre PDF (R06). |
| `attributionbench` | Sí (`merged_dev`, `merged_test`, `test_ood`) | Pares (documento, afirmación) en inglés para el verificador (R07). Los ficheros de entrenamiento no se usan: solo se evalúa. |
| `llm_aggrefact` | Sí (`dev` y `test`) | Pares (documento, afirmación) en inglés para el verificador (R07). Su licencia solo permite evaluar, nunca entrenar. |
| `messirve` | No | Preguntas y qrels por país en español, pero sin corpus propio descargado: cuelga de `eswiki_corpus`. No aporta nada sobre MIRACL-es. |
| `messirve_trec` | No | Otra vista de los mismos juicios de MessIRve (formato TREC, por país). Redundante con lo anterior. |
| `eswiki_corpus` | No | 14 millones de artículos de la Wikipedia en español. Es el corpus de MessIRve; sin sus preguntas no mide nada nuevo. |
| `miracl_es_jina` | No | Reformato de MIRACL-es para reordenación, de una sola línea gigante. Son las mismas preguntas que ya cubre `miracl_es_qrels`. |
| `ragquas` | No | 201 ejemplos de RAG en español con contextos ya recortados: no ejercita ni la búsqueda en un corpus grande ni la ingesta de PDF. |
| `boe_rag_evalset` | No | 20 preguntas de oro + 1.749 generadas sobre el BOE, con el corpus en otro repositorio no descargado. Sin corpus no hay examen de búsqueda. |
| `alce_data` | No | Evaluaciones de citas en inglés ya resueltas por otros sistemas (ficheros `*_top100*.json`). No mide nuestro buscador ni nuestro verificador. |
| `xnli_es` | No | NLI (inferencia: decir si un texto apoya, contradice o ignora una frase) en español. Es material de un plan B de reentrenamiento, que solo se abre con orden expresa. |
| `esxnli` | No | Lo mismo que el anterior, en formato TSV. Plan B, no este ciclo. |
| `open_ragbench` | Sí, desde el ciclo M (M04): `queries.json`, `qrels.json` y `corpus/` | 3.045 preguntas en inglés sobre 1.000 artículos de arXiv con el texto ya extraído en JSON. En el ciclo R quedó fuera porque no ejercita la ingesta de PDF (eso lo cubre UniDoc-Bench). Entra ahora justo por eso: mide la búsqueda de TEXTO en inglés, por artículo y por sección (etapa `search_ragbench`). Ojo: las preguntas las generó un LLM a partir de una sección (preguntas «de plata», no humanas); la etiqueta sale de esa construcción. Licencia CC BY-NC 4.0: solo evaluación. No se usan los PDF ni `answers.json`. |
| `ir_relevance_annot` | No | 100 juicios de relevancia para anotar, no un examen con respuesta conocida. |

### Formato real de cada conjunto (medido el 2026-12-04)

`split` es la partición oficial (cada parte se usa para una cosa: entrenar,
ajustar o medir al final). `qrels` son los juicios de relevancia: qué
documento responde a cada pregunta.

| Conjunto | Campos | Particiones y tamaños medidos | Idioma |
|---|---|---|---|
| MIRACL-es | temas: `id, pregunta`; qrels: `pregunta, _, pasaje, 1`; corpus: `docid, title, text` | `dev`: 648 preguntas (todas con al menos 1 positivo; 2.987 positivos en 6.443 juicios); corpus: 10.373.953 pasajes en 21 `docs-N.jsonl.gz` | es |
| MLDR-es | consultas: `query_id, query, positive_passages(docid, text)`; corpus: `docid, text`; qrels: `pregunta, _, doc, 1` | `dev`: 200, `test`: 200, `train`: 2.254 preguntas; 1 positivo por pregunta; corpus: 9.551 documentos (media de 5.933 palabras por documento, muestra de 2.000 con semilla 7) | es |
| UniDoc-Bench | `question, answer, gt_image_paths, question_type, answer_type, domain, longdoc_image_paths` | 200 preguntas por dominio × 8 dominios = 1.600 filas descargadas; 8 `*_pdfs.tar.gz` (1.242–2.196 PDF por dominio). Ojo: `dataset_info.json` dice 1.742 muestras; valen las 1.600 descargadas. | en |
| AttributionBench | `question, claim, response, references, attribution_label, src_dataset, id` (`attribution_label`: `attributable` o `not attributable`) | `merged_dev`: 2.162, `merged_test`: 2.672, `test_ood` (fuera de dominio): 3.276; fuentes: AttributedQA, Stanford-GenSearch, ExpertQA, LFQA (+ AttrScore-GenSearch, HAGRID, BEGIN en `test_ood`) | en |
| LLM-AggreFact | `dataset, doc, claim, label, contamination_identifier` (`label`: 1 apoyada, 0 no apoyada) | `dev`: 30.420, `test`: 29.320; 11 fuentes (RAGTruth aporta la mitad aprox.) | en |
| MessIRve | `id, query, docid, docid_text, ...` (parquet por país) | `es`: 7.148 test + 23.476 train; `full`: 159.384 test | es |
| MessIRve-TREC | qrels por país (`pregunta, _, doc, nota`) | `es` test: 7.509 juicios; `full` test: 160.099 | es |
| eswiki_corpus | `docid, title, text` | 11 parquet × 1.277.069 = 14.047.759 artículos | es |
| miracl_es_jina | `query, positive [...]` en un solo bloque sin saltos de línea | 1 fichero de 4 MB | es |
| RAGQuAS | `topic, question, answer, variant, context_1-5, text_1-5, link_1-5` | `test`: 201 ejemplos | es |
| BOE RAG | `example_id, question, relevant_chunk_ids, answer, category, difficulty` | `seed`: 20 de oro; `generated`: 1.749 de plata (hechas con LLM y filtradas) | es |
| ALCE-data | `qampari/asqa/eli5_*_top100*.json` ya puntuados por otros sistemas | 8 ficheros en un tar de 431 MB | en |
| XNLI-es | `premise, hypothesis, label` | `train`: 392.702, `validation`: 2.490, `test`: 5.010 | es |
| esXNLI | TSV con `sentence1, sentence2` y etiquetas | `esxnli.tsv`: 4.981 filas; `esxnli.mt.tsv`: 2.491 | es |
| Open RAGBench | `queries.json` (3.045), `qrels.json`, `answers.json`, `pdf_urls.json`, `corpus/` (1.000 JSON) | 400 documentos con pregunta + 600 de ruido; 1.793 abstractivas y 1.252 extractivas | en |
| ir_relevance_annot | `id, fields(query, text), responses(clarity, ...), status` | `train`: 100 filas | es (conjunto de anotación) |

### Contaminación: ¿vio el modelo estos datos al entrenarse?

Contaminación significa que el modelo ya vio las preguntas de entrenamiento
del examen durante su propio entrenamiento: entonces su nota no mide lo que
aprendió a buscar, sino lo que recuerda. Si la ficha pública del modelo
dice que usó el `train` de un conjunto, de ese conjunto solo medimos con
`dev` o `test`, nunca con `train`. Una fila por modelo y conjunto, con su
fuente. «No consta» significa que la fuente revisada no lo menciona (no que
sea imposible).

| Modelo | Conjunto | ¿Vio su `train`? | Fuente |
|---|---|---|---|
| bge-m3 | MIRACL (16 lenguas) | Sí: está en sus datos de ajuste | https://huggingface.co/datasets/Shitao/bge-m3-data |
| bge-m3 | MLDR (13 lenguas) | Sí: «usamos el `train` de MLDR» | https://huggingface.co/BAAI/bge-m3 |
| bge-m3 | UniDoc-Bench | No consta (el conjunto es de 2025; el modelo, de 2024-02) | https://huggingface.co/BAAI/bge-m3 y https://arxiv.org/abs/2510.03663 |
| bge-m3 | AttributionBench | No consta (no está en su lista de datos de ajuste) | https://huggingface.co/datasets/Shitao/bge-m3-data |
| bge-m3 | LLM-AggreFact | No consta (ídem) | https://huggingface.co/datasets/Shitao/bge-m3-data |
| bge-reranker-v2-m3 | MIRACL / MLDR `train` | Se asume que sí: parte de bge-m3 y su ficha no publica mezcla propia | https://huggingface.co/BAAI/bge-reranker-v2-m3 |
| bge-reranker-v2-m3 | UniDoc-Bench | No consta | https://huggingface.co/BAAI/bge-reranker-v2-m3 |
| bge-m3 | Open RAGBench | No consta (artículos de arXiv de enero de 2024 a marzo de 2025, solo 31 anteriores al modelo, de 2024-02; no está en su lista de datos de ajuste) | https://huggingface.co/datasets/Shitao/bge-m3-data y https://huggingface.co/datasets/vectara/open_ragbench |
| bge-reranker-v2-m3 | Open RAGBench | No consta | https://huggingface.co/BAAI/bge-reranker-v2-m3 |
| bge-reranker-v2-m3 | AttributionBench / LLM-AggreFact | No consta | https://huggingface.co/BAAI/bge-reranker-v2-m3 |
| mDeBERTa NLI 2mil7 | MIRACL / MLDR / UniDoc | No aplica: es verificador de frases, no buscador | https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7 |
| mDeBERTa NLI 2mil7 | AttributionBench | No consta (se entrenó con MultiNLI, Fever-NLI, ANLI, LingNLI y WANLI traducidos, más el `dev` de XNLI) | https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7 |
| mDeBERTa NLI 2mil7 | LLM-AggreFact | No consta (ídem) | https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7 |
| mDeBERTa NLI 2mil7 | XNLI-es | Sí vio su `dev` (2.490 textos × 15 lenguas) | https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7 |

Aviso: XNLI-es queda fuera de este ciclo también por esto. Cada resumen de
medida del ciclo R repite la advertencia que le toque.

### Decisión: UniDoc-Bench se mide a nivel de página

Cada pregunta trae `gt_image_paths`: de 1 a 9 imágenes de páginas de
evidencia (el 77 % trae 1 o 2), con nombres como
`images/commerce_manufacturing/0355944/0355944_page_0004.png`. El número
de documento (`0355944`) coincide con el PDF del mismo nombre dentro del
tar del dominio (`commerce_manufacturing/0355944.pdf`), y
`longdoc_image_paths` lista todas las páginas del documento. La evidencia
es, por tanto, de nivel de página, no solo de documento: un fragmento
cuenta como acierto si sale de una página de `gt_image_paths`. El nivel de
documento se deriva gratis del prefijo de la ruta, pero la medida oficial
es por página.

Convención de páginas: `page_0004` es la página 4 del extractor (1-based, no
0-based). Se comprobó comparando `longdoc_image_paths` (siempre `1..N`) con
el número real de páginas de 4 PDF de `finance` leídos con pypdfium2 (la
librería del proyecto): coinciden. El extractor numera `start = índice + 1`,
así que `page_0014` equivale al localizador `{"type": "page", "start": 14,
"end": 14}` (ver `page_id` y `locator_page` en
`eval/external/unidoc_sample.py`, con test).

Muestra fija por dominio: los PDF que piden sus 200 preguntas (107–159 por
dominio, medidos) más relleno del mismo tar hasta 200 PDF por dominio (si hay
menos, se toman todos), con la semilla fija `20261204` (ver
`eval/external/unidoc_sample.py`). Los tar traen por cada PDF un gemelo
`._*.pdf` de macOS que no es un documento: se excluye del sorteo. La
extracción solo acepta miembros regulares `.pdf` con nombre validado (sin
rutas absolutas, sin `..`, sin enlaces) a un directorio nuevo y vacío bajo
`eval/.datasets/external/unidoc_pdfs/` (ignorado por Git), con
`filter="data"` de Python 3.12. Nada de dentro se ejecuta: los PDF solo los
lee el extractor propio en el contenedor.

### Cargadores y control anti-fuga externo

Un cargador (loader) lee un fichero de datos y lo convierte en casos con
respuesta conocida: cada caso trae su pregunta, su respuesta anotada y su
mitad (`selection` o `confirmation`, por el hash de su id, igual que
`nli_data.half_of`). Todo el código vive en `eval/external/loaders.py` y solo
abre ficheros del registro: nunca toca sellados ni particiones de
entrenamiento (MIRACL-es solo `dev`; MLDR-es solo `dev` y `test`).

Hay tres formas de caso, según lo que se mida:

- `RetrievalCase` (búsqueda): pregunta, `relevant_ids` (documentos que la
  responden según los juicios humanos) y `dataset`. Para MIRACL-es y MLDR-es.
- `PdfCase` (PDF reales): pregunta, respuesta, `gt_pages` (páginas de
  evidencia, p. ej. `finance/3152577/3152577_page_0014`), `doc_id`
  (`dominio/documento`) y `question_type` (p. ej. `comparison`). Para
  UniDoc-Bench. Como el parquet no trae id único,
  el `case_id` es el SHA-256 del dominio más la pregunta: estable entre
  ejecuciones.
- `ClaimCase` (verificador): documento, afirmación (`claim`), si está
  apoyada (`supported`) y fuente (`source`). Para AttributionBench
  (`attributable` = apoyada) y LLM-AggreFact (etiqueta 1 = apoyada).

Todo caso trae `half`, `official_test` (cierto en particiones oficiales de
test, que no sirven para ajustar nada) e idioma (`language`). `by_half` filtra
por mitad. Los corpus (`iter_miracl_corpus`, `iter_mldr_corpus`) se leen de uno
en uno (streaming): el de MIRACL-es tiene más de diez millones de pasajes y
nunca se carga entero en memoria.

```python
from eval.external import loaders

for case in loaders.iter_miracl_cases():  # 648 preguntas de dev
    ...case.query, case.relevant_ids, case.half...

for case in loaders.iter_mldr_cases("test"):  # official_test=True
    ...case.query, case.relevant_ids...

for case in loaders.iter_unidoc_cases():  # 1.600 preguntas sobre PDF
    pdf = loaders.unidoc_required_pdfs(case)  # p. ej. ("finance/3152577.pdf",)

for case in loaders.iter_attributionbench_cases("test_ood"):
    ...case.claim, case.document, case.supported...
```

Notas: 89 filas HAGRID de `test_ood` no traen citas y se saltan (se cuentan en
el aviso). Para leer los parquet se usa `pyarrow`, añadido solo al grupo `dev`
(no es dependencia de ejecución: los cargadores solo se usan en evaluación).

El control anti-fuga (`eval/external/leak_check.py`) compara cada caso y
pasaje externo contra lo sellado de dos formas: por identificador exacto y por
huella SHA-256 del texto normalizado (minúsculas, NFKC —una forma que unifica
variantes del mismo carácter—, sin puntuación, espacios colapsados). Los
sellados revisados: `test.csv` de InferES (si está descargado), las filas de
temas 6 y 10 de `train.csv` (reserva que nunca se usa), `eval/eu_nli_test.yaml`,
las reservas quemadas de `eval/check_nli_leak.py` y la partición `reserve` de
XQuAD-es. Los sellados solo se leen para calcular huellas: nunca se imprime ni
se escribe su contenido, solo conteos e identificadores externos.

Un texto normalizado de menos de 40 caracteres no cuenta como coincidencia:
cadenas como «1» o «Charles Darwin» aparecen por azar en cualquier corpus y no
prueban ninguna fuga. Sin ese umbral, la primera pasada marcó 4 falsos
positivos de este tipo.

```sh
uv run python -m eval.external.leak_check --fast  # puerta: sin corpus, ~7 s
uv run python -m eval.external.leak_check          # completa: con corpus
```

En verde imprime `anti-fuga externa en verde: N casos revisados` y sale con 0;
con solape sale con 1 y lista los ids ofensores. El resumen con conteos (sin
contenido sellado) queda en `eval/results/external-leak-<fecha>.md`. La
llamada `--fast` es la que debe añadirse a la puerta compartida (llamada 1 de
`TASKS.md` §5, que edita el orquestador).

## Ingesta robusta de PDF (R05a)

Los 24 PDF reales de la UE (`eval/eu_manifest.yaml`, fuera de Git en
`eval/.pdf_cache/`) deben pasar por la API real sin romperla y sin
perderse en silencio. Esta regla se escribió antes de medir y no se
cambia con los resultados.

Qué cuenta como fallo (basta uno para marcar el PDF como `fail`):

- La API devuelve cualquier `5xx` al subir, consultar o buscar ese PDF.
- El texto extraído queda vacío sin un estado `unsupported` con motivo.
- Algún fragmento (chunk) trae un localizador que no es de tipo `page`,
  o con página fuera de `1..pages` del manifiesto.
- Reingestar el mismo fichero (mismo tenant y mismo dueño) crea otro
  documento: debe devolver `200` con el mismo `document_id` y
  `duplicate: true`, como dice el contrato de `POST /v1/documents`.
- El SHA-256 local del PDF no coincide con el `sha256` del manifiesto
  (fichero corrupto o cambiado). La API no expone el hash guardado en
  `GET /v1/documents` (solo `id`, `filename`, `status`, `page_count`,
  `chunk_count`, `error` y `diagnostic`), así que el hash del servidor
  no se puede comprobar por la API: se deja constancia y se usa la
  deduplicación como prueba indirecta.
- Algún chunk contiene texto roto de verdad (mojibake) o demasiados
  caracteres de control (ver umbrales abajo).
- Los caracteres indexados (suma de los textos de los chunks guardados
  en Qdrant) quedan por debajo del 80 % de `extracted_chars` del
  manifiesto sin un motivo registrado en `error` o `diagnostic`.

Límite aceptable: `unsupported` con motivo estable. Vale para PDF
escaneados (sin capa de texto) o cifrados/protegidos, con mensajes como
«El PDF no contiene suficiente texto extraíble» o «El fichero PDF no es
válido o está protegido». Un `unsupported` sin `error` ni `diagnostic`
cuenta como fallo. Los avisos por páginas con poco texto
(`diagnostic`) no son fallo si el resto pasa.

Umbrales fijados antes de la medida:

- `CONTROL_RATIO_MAX = 0.01` (1 %): en cada chunk, los caracteres de
  control sobre el total. No cuentan el formato legítimo: `\n`, `\r`,
  `\t`, salto de página (`U+000C`, separador habitual en PDF), glifos
  de uso privado (viñetas y símbolos que la fuente sí dibuja, `U+E000`
  a `U+F8FF` y planos 15–16) ni invisibles legítimos (guion blando
  `U+00AD`, espacios de ancho cero `U+200B`–`U+200D` y marca de orden
  `U+FEFF`). Sí cuentan los controles C0 y C1, los sustitutos sin mapa
  (como `U+FFFE`) y demás sin asignar: indican codificación rota, no
  contenido. Por encima, fallo.
- Mojibake: las secuencias de latin-1 mal decodificado (`Ã©`, `Ã¡`,
  `Ã³`, `Ã±`, `Ã­`, `Ã¼` y `ðŸ`) fallan al verse. La `Â` suelta no es
  marcador: es una letra francesa normal («CÂBLAGE»). El `�` (U+FFFD)
  aislado de un adorno no falla: solo cuenta por encima del 1 % por
  chunk, igual que los controles.
- `EXTRACTED_FRACTION_MIN = 0.80` (80 %): `indexados / manifiesto`.
  `indexados` es la suma de longitudes de los chunks en Qdrant (el solape
  de troceado la hincha un poco, así que quedarse corto es significativo).

Calibración tras la primera medida (2026-12-04): `Europa, mejor juntos`
(`7eee7159`) trae «¡B����M!» (4 `�` en chunks de ~800) de un adorno,
con 189 chunks por lo demás sanos. La primera versión de la regla
fallaba con cualquier `�` y lo marcaba como fallo; era demasiado
estricta para glifos decorativos sin mapa en el PDF. Desde entonces el
`�` aislado (≤ 1 %) pasa y solo falla por encima, como los controles.
Ningún cambio en el servicio: solo en la comprobación.

Segunda calibración (R06c, humo UniDoc de 480 PDF): 37 de los 83
fallos eran viñetas de uso privado, saltos de página e invisibles
legítimos, y uno más era un falso positivo de la `Â` (el francés
«CÂBLAGE»). Esos caracteres ya no cuentan y esos 38 PDF pasan; los 45
restantes traen basura real de decodificación (regiones de controles
C0/C1, `U+FFFE` en mitad de palabra, `�` por ligaduras sin mapa) y
siguen fallando sin tocar el servicio. La regla solo se estrecha en lo
legítimo: ningún PDF que pasaba deja de pasar (los 24 de la UE pasan
igual, comprobados con el extractor real).

Cada PDF termina `indexed` (listo) o `unsupported` con motivo. Cualquier
otro estado final (`pending`, `processing`, `extracted`, `failed`,
`deleting`) cuenta como fallo. La sonda de aislamiento exige que una
búsqueda con la clave del tenant B nunca devuelva fragmentos del tenant
A (0 fugas). La tabla por PDF publica: páginas, chunks, segundos,
caracteres indexados frente a manifiesto, veredicto y motivo.

### Recordatorios del ciclo

- Las cifras en inglés (UniDoc-Bench, AttributionBench, LLM-AggreFact) se
  publican aparte de las de español. No se mezclan.
- Las particiones oficiales de `test` (MLDR `test`, UniDoc-Bench,
  LLM-AggreFact `test`, AttributionBench `test`) no sirven para ajustar
  nada: ni barridos de parámetros ni elección de umbrales. Solo para la
  medida final.

## Examen de búsqueda MIRACL-es (etapa `search_miracl`, R03)

La etapa `search_miracl` mide si el buscador encuentra el pasaje correcto
entre 333.333 candidatos, con preguntas y juicios en español hechos por
personas (MIRACL-es `dev`: solo `dev`, porque bge-m3 ya vio el `train` al
entrenarse). El motor (`eval/phase1/search_ext*.py`: métricas puras, cálculo
con GPU y orquestación) es reutilizable: R04 (MLDR-es) y R06 (UniDoc-Bench)
añadirán su adaptador sobre él, así que lo específico de MIRACL-es vive en
`prepare_miracl`.

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
uv run python -m eval.phase1 start --only static search_miracl
```

Qué hace, en este orden:

- El portátil prepara un fichero comprimido (consultas con sus notas de
  relevancia + subcorpus): todas las consultas de `dev` (648) y los 2.976
  pasajes juzgados relevantes más 330.357 distractores muestreados con la
  semilla fija `20261204` (total 333.333). Cada pasaje es un documento propio
  con UUID determinista (sale del docid).
- El contenedor desechable de Skynet ingiere por el pipeline real (troceador,
  bge-m3, BM25, Qdrant) y puntúa cada consulta en cuatro etapas (densa, BM25,
  fusión RRF y reordenador), guardando los ids ordenados por etapa.
- El aislamiento exige 0 fugas: el examen vive en el tenant A con el dueño
  `o1`; 200 copias marcadas más ruido viven en el tenant B y en A/`o2`. Todo
  corre como A/`o1` y ningún resultado puede traer puntos ajenos (se comprueba
  por tenant, dueño y marcador); además 50 consultas corren como B y B nunca
  ve pasajes de A.
- El informe versionable queda en `eval/results/search-miracl-<fecha>.md` y
  `.json`, con métricas por etapa y mitad (recall@5/10/30 con Wilson, MRR@10 y
  nDCG@10), comparación con XQuAD/SQAC, aviso de contaminación y coste. La
  etapa borra su índice al terminar.

Opciones por entorno (sin ellas es el examen COMPLETO):

- `RAGMUR_SEARCH_EXT_DISTRACTORS=3000`: recorta los distractores.
- `RAGMUR_SEARCH_EXT_QUERIES=60`: recorta a las 60 primeras consultas.

Con recorte es un humo (smoke): su informe se llama
`search-miracl-smoke-<fecha>.*` y Git lo ignora (ver `.gitignore`); nunca es
el resultado final.

## Examen de búsqueda MLDR-es (etapa `search_mldr`, R04)

La etapa `search_mldr` mide si el buscador encuentra el DOCUMENTO correcto
cuando los documentos son largos (MLDR-es: media de unas 5.933 palabras por
documento). Reutiliza el motor de `search_miracl` (mismo cálculo con GPU y
misma orquestación); lo específico de MLDR-es vive en `prepare_mldr`
(`eval/phase1/search_mldr.py`).

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
uv run python -m eval.phase1 start --only static search_mldr
```

Qué hace, en este orden:

- El portátil prepara un fichero comprimido (consultas con sus notas de
  relevancia + corpus): las 200 consultas de `dev` y las 200 de `test` (cada
  una con un solo documento positivo) sobre los 9.551 documentos ENTEROS
  (falla cerrado si falta alguno). `dev` informa por mitad (selección y
  confirmación); `test` es la medida oficial y va aparte, sin barridos ni
  ajustes sobre ella.
- El contenedor desechable de Skynet ingiere cada documento entero por el
  pipeline real (troceador de 800/120, bge-m3, BM25, Qdrant): salen unos 25
  fragmentos por documento, y cada fragmento se incrusta desde SU propio
  texto (denso más BM25 disperso por fragmento, como `Indexer.index`; ver
  `chunk_and_embed`). Cada etapa (densa, BM25, fusión RRF y reordenador)
  ordena fragmentos y el puesto del documento es el de su MEJOR fragmento
  (agrupación por documento: se quitan duplicados conservando la primera
  aparición; un documento ausente no puntúa).
- Límite de subida: Qdrant rechaza el JSON por encima de 32 MiB y un
  documento largo lo supera (cientos de fragmentos, cada uno con sus
  vectores denso y disperso propios; un humo vio 38 MB en una petición).
  El cálculo parte cada documento en sublotes de como mucho 100 puntos y
  16 MiB estimados (ver `split_points_for_upsert`): con un punto por
  documento (pasajes cortos) el lote queda intacto.
- La métrica es hit@1/5/10/30 por documento (con un positivo por pregunta
  equivale al recall@k), MRR@10 y nDCG@10, con n e intervalo de Wilson al
  95 % para las proporciones.
- El aislamiento exige 0 fugas, igual que en `search_miracl`: el examen vive
  en el tenant A con el dueño `o1`; las copias marcadas viven en el tenant B
  y en A/`o2`; además varias consultas corren como B y B nunca ve documentos
  de A. En el examen completo no hay ruido exterior (todo el corpus está
  dentro); en el humo el relleno sale del propio corpus.
- El informe versionable queda en `eval/results/search-mldr-<fecha>.md` y
  `.json`, con métricas por partición, etapa y mitad, aviso de contaminación
  (bge-m3 vio el `train` de MLDR al entrenarse; el examen usa solo `dev` y
  `test`) y coste (tiempo de ingesta y tamaño del índice). La etapa borra su
  índice al terminar.

Opciones por entorno (sin ellas es el examen COMPLETO):

- `RAGMUR_SEARCH_EXT_DISTRACTORS=280`: relleno hasta unos 300 documentos.
- `RAGMUR_SEARCH_EXT_QUERIES=10`: 10 consultas de `dev` más 10 de `test`.

Con recorte es un humo (smoke): su informe se llama
`search-mldr-smoke-<fecha>.*`; nunca es el resultado final.

## Examen UniDoc-Bench sobre PDF (etapa `search_unidoc`, R05b+R06)

La etapa `search_unidoc` mide la ingesta robusta (R05b) y la búsqueda por
página (R06) sobre los PDF reales de UniDoc-Bench, con el mismo motor de
`search_miracl`/`search_mldr` adaptado a páginas. Las preguntas y los PDF son
en inglés: sus cifras van aparte de las de español.

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
uv run python -m eval.phase1 start --only static search_unidoc
```

Qué hace, en este orden:

- El portátil prepara la muestra fija por dominio (los PDF de sus preguntas
  más relleno hasta 200, semilla `20261204`) y la extrae de forma segura a un
  directorio nuevo y vacío; el preparado (casos con páginas de evidencia) y
  los PDF viajan al contenedor de cálculo de Skynet con el código.
- El contenedor ingiere cada PDF por el pipeline real (mismo `extract_pdf` y
  mismo `Indexer.index` del servicio, sin cambiar límites) y aplica por PDF
  la regla R05a: `ready` o `unsupported` con motivo, localizadores de página
  válidos, reingesta sin duplicados, texto indexado de al menos el 80 % del
  extraído, y mojibake y controles como en R05a. Sin HTTP en este camino, el
  «sin 5xx» equivale a «sin excepciones en extraer e indexar».
- Después puntúa cada pregunta en cuatro etapas (densa, BM25, fusión RRF y
  reordenador) a nivel de PÁGINA (el fragmento acierta si su página está en
  la evidencia del documento correcto) y a nivel de documento (el documento
  del mejor fragmento).
- El aislamiento exige 0 fugas: el examen vive en el tenant A con el dueño
  `o1`; copias marcadas de páginas de evidencia viven en el tenant B y en
  A/`o2`; además varias preguntas corren como B y B nunca ve páginas de A.
- Los informes versionables quedan en `eval/results/pdf-ingest-unidoc-<fecha>.*`
  (tabla R05b por dominio con veredictos y motivos) y
  `eval/results/search-unidoc-<fecha>.*` (métricas R06 por dominio, tipo de
  pregunta y mitad, con hit@1/5/10/30, MRR@10 y Wilson). La etapa borra su
  índice al terminar.
- Desglose M04 (bloque `breakdown` del JSON y su sección del informe): todos
  los dominios juntos, por tipo de respuesta (`answer_type`: `text_only`,
  `table_required`, `image_only`, `image_plus_text_as_answer`) y por tipo de
  pregunta (`question_type`), a nivel de página y de documento, solo para la
  fusión (hit@1/5/10 y su techo @30) y el reordenador (hit@1/5/10: solo
  devuelve 10, así que su @30 es igual a su @10). Las claves y cifras de
  `metrics` no cambian. Desde M04 los informes llevan fecha `2026-12-10`
  para no pisar los del 2026-12-04.
- Antes de repetir el examen completo hay que borrar la muestra anterior
  (`eval/.datasets/external/unidoc_pdfs/8x200`): la etapa la regenera y
  falla cerrada si la carpeta ya existe con datos.

Opciones por entorno (sin ellas es el examen COMPLETO):

- `RAGMUR_UNIDOC_DOMAINS=finance`: solo esos dominios (coma).
- `RAGMUR_UNIDOC_PDFS=20`: PDF por dominio.
- `RAGMUR_UNIDOC_QUESTIONS=20`: preguntas por dominio para elegir requeridos
  (el examen trae todas las preguntas cuyo PDF quedó en la muestra).
- Examen completo reducido (disco justo en Skynet): 8 dominios con 60 PDF y
  40 preguntas por dominio (`RAGMUR_UNIDOC_PDFS=60
  RAGMUR_UNIDOC_QUESTIONS=40`): requeridos de las 40 elegidas primero y
  relleno hasta 60.

Reparación R06b: el primer humo colgó 17 min porque el tar no llevaba
`eval/external` y el cálculo murió al importar sin dejar rastro (ni log ni
marcador). Ahora el tar lo incluye, el portátil comprueba las importaciones
en el contenedor antes de lanzar, y la espera falla alto: sin señales de
vida en 60 s el cálculo nunca arrancó, y si su proceso muere la etapa cae
en 10 s (el parcial guarda el avance para reanudar con el mismo `run_id`).
Al terminar se paran los contenedores desechables (los PDF copiados y el
índice mueren con ellos: van en el sistema de ficheros del contenedor, sin
volúmenes) y se borra la red.

Con recorte es un humo (smoke): sus informes se llaman
`pdf-ingest-unidoc-smoke-<fecha>.*` y `search-unidoc-smoke-<fecha>.*`
(ignorados por Git); nunca son el resultado final. Contaminación: UniDoc es
de 2025, posterior a bge-m3 (2024-02): no consta que lo viera.

## Examen de búsqueda de texto en inglés Open RAGBench (etapa `search_ragbench`, M04)

La etapa `search_ragbench` mide la búsqueda de TEXTO en inglés: si el
buscador encuentra el artículo correcto y la sección de la que salió la
pregunta. Reutiliza el motor de `search_mldr` (mismo cálculo con GPU y
misma orquestación); lo específico vive en `prepare_ragbench`
(`eval/phase1/search_ragbench.py`).

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
uv run python -m eval.phase1 start --only static search_ragbench
```

Qué hace, en este orden:

- El portátil comprueba el registro (`queries.json` y `qrels.json`) y la
  huella del corpus entero (los 1.000 JSON). Si algo cambió, falla cerrado.
- Compone el texto de cada artículo: título delante de la sección 0, cada
  tabla Markdown en el sitio de su marcador, sin marcadores de imagen (un
  buscador de texto no ve imágenes) y dos saltos de línea entre secciones.
  Tres artículos de ruido no traen secciones: entra su resumen. No viaja
  ningún base64 ni ninguna respuesta.
- Examen completo: las 3.045 preguntas sobre los 1.000 artículos (unos 87
  millones de caracteres, 167.429 fragmentos medidos con el troceador real).
  Cabe en el presupuesto de MLDR-es: no hay recorte.
- El contenedor desechable de Skynet ingiere cada artículo por el pipeline
  real con una parte por sección: ningún fragmento mezcla dos secciones. El
  localizador tiene la forma del extractor Markdown real, pero los
  cortes son las secciones del conjunto (el extractor real corta en cada
  título y 1.616 secciones tienen más de uno). Cada etapa
  (densa, BM25, fusión RRF y reordenador) ordena fragmentos; el puesto del
  artículo y el de la sección es el de su MEJOR fragmento.
- Métricas a nivel de documento y de sección: hit@1/5/10/30 (con un
  positivo por pregunta equivale al recall@k), MRR@10 y nDCG@10, con n e
  intervalo de Wilson al 95 %, por mitad (selección y confirmación, por el
  hash del id). Además, desglose por origen de la pregunta (`source`) y por
  tipo (`query_type`), para fusión y reordenador.
- Comprobación de coherencia: si la sección de oro sale entre las k
  primeras, su artículo tiene que salir entre los k primeros. Lo contrario
  es un instrumento roto y la etapa falla dura.
- El aislamiento exige 0 fugas, igual que en `search_mldr`. Los señuelos son
  los 200 primeros artículos con pregunta, pero copian solo sus secciones de
  oro (como las páginas de evidencia de UniDoc), con marcador, en el tenant
  B y en A/`o2`: así la ingesta cabe en el plazo.
- Plazo: 7.000 s, por debajo de las 2 h del ciclo M. Estimación: unos
  70 min (unos 50 de ingesta y 15 de búsqueda).
- El informe versionable queda en `eval/results/search-ragbench-<fecha>.md` y
  `.json`.

Opciones por entorno (sin ellas es el examen COMPLETO):

- `RAGMUR_SEARCH_EXT_QUERIES=20`: las 20 primeras preguntas por id.
- `RAGMUR_SEARCH_EXT_DISTRACTORS=100`: 100 artículos de relleno (como mucho
  los que haya).

Con recorte es un humo (smoke): su informe se llama
`search-ragbench-smoke-<fecha>.*`; nunca es el resultado final.

Advertencias: las preguntas las generó `gpt-4o-mini` a partir de una
sección y otro paso con LLM las filtró. No son humanas: suelen repetir
palabras de su sección y pueden favorecer a BM25. Cumplen la regla 2 porque
la respuesta correcta (artículo y sección) sale de la construcción del
caso, no de un juicio del LLM. Licencia CC BY-NC 4.0: solo evaluación.

## Análisis de ajustes con las mitades de selección (R10)

R10 no mide nada nuevo ni cambia ningún valor por defecto: relee los
volcados que las etapas dejaron en `eval/results/phase1/per_query/` y
calcula qué habría pasado con otros valores. La librería pura vive en
`eval/phase1/tuning.py` (barrido de umbral 0,50–0,99 sobre la
probabilidad máxima de apoyo por par, con FS y recall por mitad e
intervalo de Wilson; tabla de aciertos por etapa, mitad y corte con
listas ordenadas; las particiones oficiales de test nunca eligen, solo
se leen) y sus pruebas con datos inventados en
`tests/eval/phase1/test_tuning.py`. El informe versionable queda en
`eval/results/tuning-2026-12-04.*`: veredicto por valor («se propone /
no se propone / no se puede medir sin reingestar»), coste en GPU, disco
y latencia, y la lista de pendientes para el usuario.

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
(`eval/phase1/candidates.py`: `base`, `C1`, `C2`, `C3`, `C4`, todos MIT):

```sh
export DOCKER_HOST=unix:///nonexistent RAGMUR_TEST_SSH_HOST=skynet-ts
RAGMUR_NLI_CANDIDATE=C3 uv run python -m eval.phase1 start --only static nli
```

Qué pasa: el portátil traduce el `id` a `NLI_MODEL`, `NLI_REVISION` y, si
el candidato lo necesita, `NLI_TOKENIZER` y `NLI_TOKENIZER_REVISION`, y los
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

- El Docker del portátil está prohibido: todo sale con
  `DOCKER_HOST=unix:///nonexistent`. Skynet solo crea recursos
  `ragmur-p1-<run_id>-*`.
- El `quick` nunca llama a `opencode`. El `full` sí, una vez, con plazo, y
  el runner no depende de su éxito.
- Los sellados (conjuntos reservados de evaluación) no se descargan ni se
  evalúan; el paquete público falla cerrado si aparece uno.

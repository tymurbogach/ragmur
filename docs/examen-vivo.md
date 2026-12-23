# Examen vivo

El examen vivo mide el Ragmur que está funcionando en Skynet. Usa preguntas cuya respuesta ya se sabe y lo puntúa un programa. Sirve para comprobar si un cambio mejora o empeora Ragmur.

## Qué hace

1. Sube al tenant `test` 140 párrafos de Wikipedia en español, de XQuAD-es `dev`, un `.txt` por párrafo. Los que ya están no se repiten.
2. Sube también 5.000 párrafos de relleno de MIRACL-es (otra parte de Wikipedia en español), juntos en 100 ficheros. Sin relleno, encontrar el párrafo correcto entre 140 era demasiado fácil.
3. Deja fuera 8 artículos a propósito. Sus preguntas no tienen respuesta en el tenant: lo correcto es abstenerse. Se quitan las preguntas cuya respuesta aparece en algún fichero subido, también en el relleno.
4. Hace 300 preguntas, una a una: 100 con respuesta y 50 sin ella en cada mitad. Cada una pasa por `POST /v1/search` de `core` y por `POST /v1/answer` de `answer`.
5. Puntúa cada caso y guarda un resumen en `eval/results/live/<fecha>/summary.json`.

## Cómo se puntúa

| Medida | Qué mira | Fase |
|---|---|---|
| Búsqueda en el top 5 | El párrafo correcto sale entre los 5 primeros de `/v1/search`. | 1, sin LLM |
| Correcta y bien citada | Una respuesta humana aparece en la respuesta, y la cita apunta al párrafo correcto. | 2, con LLM |
| Correcta, cita de otro párrafo | La respuesta acierta, pero cita otro documento. | 2 |
| Incorrecta | Responde, pero sin la respuesta humana. | 2 |
| Se abstiene teniendo la respuesta | Dice que no lo encuentra, aunque el párrafo está subido. | 2 |
| Se abstiene cuando no hay respuesta | En las preguntas de artículos no subidos, no inventa. | 2 |
| Avisa de duda | Marca `weak_evidence`, `doubtful` o alguna frase no apoyada. Se cuenta cuando acierta y cuando falla. | 2 |

Una respuesta correcta con otras palabras cuenta como fallo. El error es igual en todas las ejecuciones, así que la comparación entre ejecuciones sigue valiendo.

## El juez (opcional)

Con `--judge`, una IA en la nube pone una segunda nota a cada respuesta dada a una pregunta con respuesta: `correct`, `partial` o `incorrect`. La nota del programa no cambia: las dos salen lado a lado.

- El juez nunca es el modelo que redacta en Ragmur. Jueces disponibles: `gemini-flash`, `gpt-oss`, `gpt-oss-20b`, `deepseek-flash` y `glm-flash` (`eval/judge.py`).
- El resumen cuenta aparte dónde no coinciden: el programa dice fallo y el juez acierto, o al revés.
- Una etiqueta que el juez no devuelve bien cuenta como `invalid`. Un error del proveedor cuenta como `error`. Los dos salen como «sin nota».
- La clave del juez se lee de tu entorno, de OpenCode o del `.env` del repositorio, y nunca se muestra.
- Antes de afinar nada con el juez, hay que comprobarlo contra la nota del programa (ciclo I, fase I02).

## Las dos mitades

Los artículos se reparten en `tune` y `check`.

- Decide un cambio mirando solo `tune`.
- Confirma con `check` que el cambio también mejora allí. Si solo mejora `tune`, el cambio se ajustó a esas preguntas.
- La reserva sellada de XQuAD-es nunca se abre.

## Cómo se usa

Requisitos: Skynet encendido, Ragmur en marcha y nadie jugando. El examen usa la GPU unos 20 minutos: el límite de 60 peticiones por minuto marca el tiempo, y cada pregunta hace tres.

```bash
uv run python -m eval.live_exam --plan                      # qué se subiría y preguntaría
uv run python -m eval.live_exam --label "qué he cambiado"   # examen completo
uv run python -m eval.live_exam --judge gpt-oss             # y además nota del juez
```

Al terminar, la terminal muestra una tabla con cada medida por mitad y la diferencia frente a la ejecución anterior. El resumen también apunta los ajustes de Skynet que había en ese momento: modelo, candidatos y verificador. Nunca lee las contraseñas.

- El examen se niega a correr con cambios sin commit en `src` o `eval`. Así cada resumen apunta a un commit. `--allow-dirty` lo salta.
- `--answerable` y `--absent` cambian el número de casos por mitad (por defecto 100 y 50). `--distractors 0` quita el relleno.
- Las cifras tienen intervalos de Wilson al 95 %. Con 100 casos por mitad, una diferencia menor de unos 8 a 10 puntos puede ser ruido.
- El relleno se lee del disco del portátil (`~/.local/share/ragmur/external-benchmarks`). Licencia CC BY-SA, fuera de Git.

## Examen con tus documentos

`eval/own_exam.py` pregunta sobre los documentos de tu cuenta `tymur`. No sube ni borra nada: pasa por el proxy de la pantalla, en solo lectura.

```bash
uv run python -m eval.own_exam generate --writer gpt-oss-20b    # una IA escribe las preguntas
uv run python -m eval.own_exam run --judge gemini-flash         # Ragmur contesta y se puntúa
uv run python -m eval.own_exam regrade FECHA --judge gemini-flash  # juzga después una ejecución guardada
```

Hay dos conjuntos de preguntas. `--set base` (por defecto) pregunta por cualquier dato. `--set lists` pregunta por una fila concreta de las listas y tablas largas, y solo guarda la pregunta si su respuesta sale una vez en el documento.

```bash
uv run python -m eval.own_exam generate --writer qwen9b-local --set lists  # escritor local en Skynet
uv run python -m eval.own_exam run --set lists --judge gemini-flash
```

`qwen9b-local` escribe preguntas con el Ollama desechable de Skynet: no gasta cupo de la nube. Nunca juzga, porque los modelos locales pequeños juzgan mal (`DECISIONS.md` §3.72). Antes de usarlo, enciende el Ollama desechable y su túnel:

```bash
uv run python -c "from eval.phase1 import topk; topk.ollama()"
uv run python -c "from eval.phase1 import router_remote; router_remote.tunnel()"
```

### Probar un cambio del redactor sin desplegarlo

`eval/own_replay.py` guarda una vez los fragmentos que da la búsqueda de producción y los pasa a un redactor del Ollama desechable. Cada brazo cambia una sola cosa:

- `plain`: producción.
- `named`: cada fragmento lleva el nombre de su documento.
- `k8`: el redactor ve 8 fragmentos en vez de 5.
- `row_rule`: una regla más en el prompt sobre listas y tablas.
- `whole_lines`: los fragmentos guardados se cambian por los del troceado `whole_lines` de tus ficheros de hoy (ver abajo).

```bash
uv run python -m eval.own_replay dump --set lists
uv run python -m eval.own_replay generate --set lists --model g12b --arm named
uv run python -m eval.own_replay score --set lists    # cifras en eval/results/own-replay/
uv run python -m eval.own_replay check-lines --set lists    # sin GPU: respuestas que whole_lines saca
```

Aviso: descarga el modelo de producción antes de generar (`ollama stop`). Dos copias del redactor no caben en la GPU.

Compara brazos de la misma sesión de GPU. Para una sesión nueva, pasa `--run` con una etiqueta (por ejemplo `--run i12`) a `generate` y a `score`; así no se mezclan con las respuestas de otra sesión.

### Examen de filas

`eval/row_exam.py` mide si el redactor pega a una fila el dato de la fila anterior. Usa listas y tablas inventadas por programa, sin LLM ni datos tuyos, cortadas con el troceador real.

- Cada caso es un fragmento que abre con la cola cortada de la fila anterior. La pregunta pide un campo de la primera fila completa.
- La nota es por valor exacto: bien, fila anterior, otra fila, mezcla, abstención o mal.
- Brazos: `plain`, `whole_lines` (la continuación empieza en un inicio de línea) y `row_rule`.

```bash
uv run python -m eval.row_exam show                          # cuántos casos hay
uv run python -m eval.row_exam generate --model g12b --arm whole_lines
uv run python -m eval.row_exam score                         # cifras en eval/results/row-exam/
```

Límite: los 5 fragmentos son el del caso y sus vecinos, no lo que traería la búsqueda real.

- La IA que escribe las preguntas, el juez y el modelo que redacta en Ragmur son tres modelos distintos.
- Un programa solo guarda una pregunta si su respuesta aparece tal cual en el documento.
- `base` salta los documentos con direcciones IP, MAC o nombres de Tailscale. `lists` las tapa antes de enviar el texto. Las dos descartan respuestas con correos o teléfonos.
- Las preguntas y las respuestas de Ragmur se guardan en `~/.local/share/ragmur/own-exam/` (permisos 600). A Git solo van cifras, en `eval/results/own/`.
- `sources.json`, en esa misma carpeta, dice qué fichero de tu portátil corresponde a cada documento de Ragmur. Los del portfolio no tienen fichero original y no entran.
- Límite: la IA copia las palabras del documento, así que sus preguntas son más fáciles que las tuyas.

## Examen grande

`eval/big_exam.py` es el examen que decide si se deja de afinar. Pregunta por los documentos de `tymur`, en solo lectura, con tres tipos de pregunta: `para` (otras palabras), `multi` (varios documentos) y `absent` (sin respuesta). Las puertas y la huella de las preguntas están en `TASKS.md`.

```bash
uv run python -m eval.big_exam show                    # cuántas preguntas hay; no usa la GPU
uv run python -m eval.big_exam run --label gemma3      # pregunta a Ragmur
uv run python -m eval.big_exam run --label gemma4      # otra vez, con el otro redactor
uv run python -m eval.big_exam export FECHA1 FECHA2    # respuestas barajadas para el juez
uv run python -m eval.big_exam score FECHA1 FECHA2     # puertas y cifras
```

- `export` no dice de qué redactor es cada respuesta. Cada una la juzga un modelo que no escribió la pregunta (`author`).
- El juez deja sus notas en `big-exam/judge/verdicts.json`: `{"0": "correct", "1": "partial", "2": "incorrect"}`. En `absent`, decir que el dato no está cuenta como `correct`.
- Resultado del 2026-12-23: pasan las cuatro puertas (`DECISIONS.md` §3.105).
- `run --open-reserve` usa la reserva. Se abre una vez, para confirmar un arreglo.
- Preguntas, respuestas y notas viven en `~/.local/share/ragmur/big-exam/`. A Git solo van cifras, en `eval/results/big/`.

## La cuenta `test`

- Es un tenant permanente de Skynet, separado de `tymur`. Nada de lo que hace el examen toca tus documentos.
- Su clave está en `~/.config/ragmur/test.key` (permisos 600, fuera de Git). El examen la lee y nunca la muestra.
- La página web y el servidor MCP no la usan: el examen llama directamente a `core` (puerto 8000) y a `answer` (puerto 8100) por su propio túnel SSH.

Para crear la clave otra vez, por ejemplo tras reinstalar el portátil:

```bash
C='docker exec ragmur_deploy-api-1 /app/.venv/bin/python -m ragmur.cli'
umask 077
ssh skynet "$C issue-key $(cat ~/.config/ragmur/test.tenant)" | grep -oE 'rgm_[A-Za-z0-9_-]+' > ~/.config/ragmur/test.key
```

## Límites

- Mide preguntas de Wikipedia, no tus documentos. Un CV o un inventario del homelab pueden comportarse de otra forma.
- Las cifras de respuesta dependen del LLM desplegado. Apunta en `--label` qué modelo y qué cambio pruebas.
- Tus propios documentos se miden aparte, con `eval/own_exam.py` (sección anterior).

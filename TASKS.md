# Tareas

Aquí solo está lo que falta y las reglas para hacerlo. Lo terminado se resume en una línea y su detalle va al historial.

- **Historial:** [`docs/historial/tareas-hasta-2026-12-23.md`](docs/historial/tareas-hasta-2026-12-23.md) guarda el plan anterior completo.
- Si el código u otro documento cita `TASKS.md` con una sección (§2, §5), un ciclo (F, I, M, Q) o una fase (I06, R03, U03), busca en el historial.
- El porqué de cada decisión está en [`DECISIONS.md`](DECISIONS.md). El mapa largo del proyecto está en [`ROADMAP.md`](ROADMAP.md).

## Objetivo

Dejar de afinar Ragmur a ciegas: un último examen grande, con la nota fijada antes, y empezar a usarlo a diario.

## Estado (2026-12-23)

- **El refinado está cerrado.** El examen grande pasó sus cuatro puertas con los dos redactores (§3.105). Ahora toca usar Ragmur a diario.
- Ragmur es el RAG personal de Tymur, sin planes de producción.
- **En Skynet** corre el código del commit 6bbd25d con `gemma4:12b-it-qat` como redactor. Vuelta atrás: imágenes `:pre-big`, `.env.answer.pre-big` y `ragmur-code-pre-big.tgz`. No incluye copia de los datos; el esquema de la base no cambió.
- `main` no está subido a GitHub: su CI no ha corrido con estos commits.

## Hecho

- [x] **1. Ordenar el plan.** Lista corta aquí, historial aparte y roadmap sin casillas de ideas descartadas.
- [x] **2. Escribir las preguntas del examen grande.** 394 preguntas que pasaron todos los filtros (§3.104).
- [x] **3. Fijar la nota que basta.** Puertas abajo, escritas el 2026-12-23 antes de la primera respuesta.
- [x] **4. Desplegar en Skynet.** Imágenes nuevas, 3 documentos resubidos y listón de duda recalibrado (§3.105).
- [x] **5. Hacer el examen grande** con los dos redactores. Las 64 `absent` se comprobaron antes: ninguna se quitó.
- [x] **6. Decidir con la nota.** Pasan las cuatro puertas: se para de afinar y se queda `gemma4:12b-it-qat`.

## Lo que falta

Nada obligatorio. Se reabre solo por fallos que Tymur vea al usarlo. La reserva del examen sigue cerrada.

### El examen grande

| Tipo | Qué mide | Examen | Reserva |
|---|---|---|---|
| `para` | Un dato, preguntado con otras palabras | 193 | 88 |
| `multi` | Datos que están en varios documentos | 19 | 5 |
| `absent` | Los documentos no lo dicen | 64 | 25 |
| Total | | 276 | 118 |

Huella de `questions.jsonl`: `ec01ba2bf2e6508d00d732edbbb33d0ef5bd63a6438726a74d80eec346583191`. La reserva usa otros documentos y no se abre salvo para confirmar un arreglo.

**Puertas para dejar de afinar.** Están en `GATES` de `eval/big_exam.py`:

| Puerta | Límite |
|---|---|
| `para`: respuestas correctas | 85 % o más |
| `para`: se niega teniendo la respuesta | 10 % o menos |
| `para`: da algo falso sin avisar | 5 % o menos |
| `absent`: da algo falso sin avisar | 10 % o menos |

`multi` se informa sin puerta: 19 preguntas son pocas para decidir.

**Resultado:** `eval/results/big/` y §3.105.

**Qué redactor se queda:** `gemma4:12b-it-qat`, salvo que `gemma3:12b` gane con p < 0,05 (McNemar) en aciertos de `para` o en falsos sin aviso de las 276.

## Aparcado

Nada de esto se empieza sin una razón nueva.

| Idea | Por qué está parada | Qué la reabriría |
|---|---|---|
| Trocear por líneas enteras (`whole_lines`, I12) | Gemma 4 consigue la misma mejora en el examen de filas sin reindexar | Filas equivocadas al usarlo |
| Reentrenar el verificador | Mejora cerrada con dos límites conocidos (§3.70) | Orden de Tymur |
| Partir la pregunta en varias (router) | Medido: gana 1,3 puntos y se pedían 3 (§3.73) | Fallos repetidos en preguntas de varios documentos |
| Avisos de más: el 46 % de las respuestas buenas de `para` sale con aviso (§3.105) | No tiene puerta y el refinado está cerrado | Que a Tymur le moleste al usarlo. Primero, medir qué señal avisa |
| Escaneados y fotos (fase 3) | No hay documentos que lo pidan | Que Tymur necesite subir alguno |
| Configuración, gasto y límites por cliente | Solo hay un usuario y el modelo es local | Tener clientes o un proveedor de pago |

## Límites conocidos

- Restaurar una copia de PostgreSQL más antigua que los originales borra los originales nuevos al arrancar. El aviso está en el runbook.
- Las preguntas que juntan datos de varios documentos fallan a menudo: entre 6 y 9 de 19 bien, según el juez. Ninguna falsa salió sin aviso; una incompleta, sí (§3.105).
- Una respuesta de más de 20 frases sale sin verificar. No pasó en las 243 respuestas de los exámenes propios.
- 120 claves malas por minuto desde una IP bloquean también las claves buenas de esa IP.

## Reglas de trabajo

**Medir**
- La nota que basta y las puertas se escriben antes de ver ningún resultado.
- Un examen terminado no se repite para buscar otra nota.
- El modelo que redacta nunca se juzga a sí mismo. La nota del programa y la del juez se guardan las dos.
- Un cambio de la tubería se prueba con al menos dos familias de redactor (§3.88). No se ajusta el prompt a un solo modelo.
- Los conjuntos sellados no se abren: XQuAD `reserve`, los temas 6 y 10 de `train.csv` de InferES, `eu_nli_holdout2`, la mitad B de esXNLI, el cuarto cubo de Wikipedia, la mitad B de MEMERAG y el examen del ciclo J.

**Datos de Tymur**
- Las preguntas, las respuestas y los textos de sus documentos van a `~/.local/share/ragmur/`, nunca a Git ni a los logs. A Git solo van cifras.
- Los datos de red, correos y teléfonos se tapan antes de enviar texto a un modelo de nube.

**Skynet y Docker**
- No se toca Skynet mientras Tymur juega. Antes de usar la GPU se comprueba con `nvidia-smi`.
- Antes de cada despliegue se guarda una vuelta atrás. Las pruebas crean y borran solo recursos `ragmur-p1-<run_id>-*`.
- En el portátil se puede usar Docker para las pruebas (Tymur, 2026-12-23). Los contenedores de prueba son desechables y se borran al terminar.

**Git**
- Un commit por tarea verificada, sin atribuirlo a una IA. Subir a GitHub exige el visto bueno de Tymur.

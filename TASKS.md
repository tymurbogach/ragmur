# Tareas

Aquí solo está lo que falta y las reglas para hacerlo. Lo terminado se resume en una línea y su detalle va al historial.

- **Historial:** [`docs/historial/tareas-hasta-2026-12-23.md`](docs/historial/tareas-hasta-2026-12-23.md) guarda el plan anterior completo.
- Si el código u otro documento cita `TASKS.md` con una sección (§2, §5), un ciclo (F, I, M, Q) o una fase (I06, R03, U03), busca en el historial.
- El porqué de cada decisión está en [`DECISIONS.md`](DECISIONS.md). El mapa largo del proyecto está en [`ROADMAP.md`](ROADMAP.md).

## Objetivo

Dejar de afinar Ragmur a ciegas: un último examen grande, con la nota fijada antes, y empezar a usarlo a diario.

## Estado (2026-12-23)

- Ragmur es el RAG personal de Tymur, sin planes de producción.
- **En Skynet** está el código anterior a la revisión del 2026-12-23, con `gemma3:12b` como redactor. Los seis contenedores `ragmur_deploy-*` están parados porque Tymur juega.
- **En el portátil**, `main` tiene los arreglos de la revisión y cuatro opciones menos (§3.101). Sin subir a GitHub ni desplegar.
- **Redactor candidato:** `gemma4:12b-it-qat` pasó sus puertas y espera despliegue (§3.102).

## Lo que falta, en orden

- [x] **1. Ordenar el plan.** Lista corta aquí, historial aparte y roadmap sin casillas de ideas descartadas.
- [ ] **2. Escribir las preguntas del examen grande.** Sin GPU. Hasta 600 preguntas sobre los documentos de Tymur, escritas por Claude, Codex y Gemini. Autorizado el 2026-12-23, con los datos de red tapados antes de enviar nada.
- [ ] **3. Fijar la nota que basta.** Antes de que Ragmur conteste ninguna pregunta.
- [ ] **4. Desplegar en Skynet.** Solo cuando Tymur diga que ha terminado de jugar.
  - Arrancar los seis contenedores y apuntar la vuelta atrás.
  - Comprobar que los `.env` no definen las variables quitadas en §3.101.
  - Subir los arreglos y cambiar a `gemma4:12b-it-qat`: `LLM_MODEL`, `ANSWER_DOUBT_MODEL` y `ANSWER_DOUBT_THRESHOLD_EN` recalibrado.
- [ ] **5. Hacer el examen grande** con los dos redactores en la misma sesión de GPU.
- [ ] **6. Decidir con la nota.** Si basta, se para de afinar. Si no, se arreglan solo los fallos que se repitan.

## Aparcado

Nada de esto se empieza sin una razón nueva.

| Idea | Por qué está parada | Qué la reabriría |
|---|---|---|
| Trocear por líneas enteras (`whole_lines`, I12) | Gemma 4 consigue la misma mejora en el examen de filas sin reindexar | Que el examen grande siga dando filas equivocadas |
| Reentrenar el verificador | Mejora cerrada con dos límites conocidos (§3.70) | Orden de Tymur |
| Partir la pregunta en varias (router) | Medido: gana 1,3 puntos y se pedían 3 (§3.73) | Fallos repetidos en preguntas de varios documentos |
| Escaneados y fotos (fase 3) | No hay documentos que lo pidan | Que Tymur necesite subir alguno |
| Configuración, gasto y límites por cliente | Solo hay un usuario y el modelo es local | Tener clientes o un proveedor de pago |

## Límites conocidos

- Restaurar una copia de PostgreSQL más antigua que los originales borra los originales nuevos al arrancar. El aviso está en el runbook.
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
- En el portátil no se enciende Docker: al arrancar pone en marcha JobPilot, que entra en portales de empleo. Si ya está encendido, solo se usan contenedores desechables propios.

**Git**
- Un commit por tarea verificada, sin atribuirlo a una IA. Subir a GitHub exige el visto bueno de Tymur.

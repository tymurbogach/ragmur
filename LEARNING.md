# LEARNING.md

Índice de conceptos que han aparecido al construir Ragmur. Uno por línea, sin
duplicados. Cada línea se escribe para entenderse suelta, sin el contexto de la
conversación en que salió.

## Proyecto y herramientas

- uv — Programa que instala las librerías del proyecto y el propio Python, y las deja aisladas de las del sistema — pyproject.toml
- pyproject.toml — Fichero único donde se declara el proyecto: sus datos, sus librerías y la configuración de las herramientas — pyproject.toml
- uv.lock — Lista generada con la versión exacta de cada librería instalada, para que otra máquina instale lo mismo — uv.lock
- Layout `src/` — Poner el código en `src/ragmur/` en vez de en la raíz obliga a que los tests usen el paquete instalado y no los ficheros sueltos — src/ragmur/
- `[dependency-groups]` — Sección para las librerías que solo hacen falta al desarrollar (tests, revisores); quien use el proyecto no las recibe — pyproject.toml
- mypy — Revisor de tipos: comprueba antes de ejecutar que no se pasa un texto donde se espera un número. En modo `strict` obliga a declarar el tipo de todo — pyproject.toml
- ruff — Revisor de estilo y errores, y formateador automático del código — pyproject.toml
- Regla ASYNC de ruff — Avisa si dentro de una función `async` hay una llamada que se queda esperando y bloquea el servicio entero — pyproject.toml

## Configuración y arranque

- pydantic-settings — Lee las variables de entorno al arrancar, comprueba que están y que tienen el tipo correcto, y falla ahí si falta alguna — src/ragmur/core/config.py
- `@lru_cache` — Guarda el resultado de una función; sin argumentos, convierte a `get_settings()` en un objeto único por proceso — src/ragmur/core/config.py
- `lifespan` — Bloque de FastAPI que se ejecuta una vez al arrancar y una vez al parar; el único sitio correcto para abrir conexiones y cargar modelos — src/ragmur/main.py
- Fábrica `create_app()` — Construir la aplicación en una función, en vez de dejarla suelta, permite a los tests levantar una instancia limpia por caso — src/ragmur/main.py
- Logging estructurado en JSON — Una línea de JSON por evento, para poder filtrar por campo (`tenant_id`, nivel) con herramientas en vez de leer a ojo — src/ragmur/core/logging.py

## Base de datos

- Motor de SQLAlchemy — Objeto que mantiene un grupo de conexiones abiertas y reutilizables; se crea una vez por proceso, no por petición — src/ragmur/db/session.py
- `expire_on_commit=False` — Evita que SQLAlchemy recargue los objetos tras un `commit()`, recarga que con un motor asíncrono ocurriría fuera del `await` y fallaría — src/ragmur/db/session.py
- `naming_convention` — Fija cómo se llaman índices y restricciones; sin ello PostgreSQL los inventa y Alembic detecta cambios que no existen — src/ragmur/db/models.py
- Alembic — Herramienta de migraciones: cada cambio del esquema es un fichero con `upgrade` y `downgrade`, encadenados por `down_revision` — src/ragmur/db/migrations/
- `run_sync` en env.py — Alembic es síncrono por dentro; abre la conexión con asyncpg y le pasa una vista síncrona de ella — src/ragmur/db/migrations/env.py

## API

- `Depends()` y `Annotated` — Manera de FastAPI de darle a una función lo que necesita, resuelto en cada petición — src/ragmur/api/deps.py
- `response_model` — Declara la forma de la respuesta: FastAPI la valida al salir y la documenta sola — src/ragmur/api/routes/health.py
- `asyncio.gather` — Lanza varias esperas a la vez en lugar de una detrás de otra; dos comprobaciones de 5s tardan 5s y no 10s — src/ragmur/api/routes/health.py
- `asyncio.timeout` — Corta una espera que se alarga demasiado, para que una dependencia colgada no cuelgue también al que pregunta — src/ragmur/api/routes/health.py

## Pruebas desatendidas

- `systemd-inhibit` — Pide al sistema que no se suspenda ni apague la pantalla mientras dure una orden larga; el script lo usa para las pruebas — scripts/phase1-agent.sh
- `opencode run --agent` — Lanza un agente con un mensaje y devuelve su respuesta; `--archived` evita ensuciar la lista de sesiones en usos automáticos — eval/phase1/delivery.py
- Semilla fija — Número inicial del generador aleatorio que deja toda la prueba repetible: con la misma semilla salen los mismos fallos — eval/phase1/quick.py
- Paquete público de fallos — Hasta 50 fallos elegidos con semilla que solo llevan motivos y detalles inventados; si aparece un sellado o un secreto, no se publica — eval/phase1/delivery.py
- Plazo con `timeout` — Tiempo máximo para una orden externa; al agotarse se registra el fallo en vez de esperar para siempre — eval/phase1/delivery.py
- `xfail` estricto — Marca un test que debe fallar por un defecto conocido; si un día pasa, falla para avisar de que el defecto cambió — tests/known_defects/
- Cerrojo con latido — Un solo fichero dice qué ejecución trabaja; el latido periódico demuestra que sigue viva y otra puede tomar el relevo solo si muere — eval/phase1/runner.py

## Extractores y divisor de frases

- Bloque de código cercado — En Markdown, el texto entre dos líneas de ``` (o ~~~) es código; un `#` dentro no es un título, así que el extractor primero calcula esos rangos y descarta los títulos que caen en ellos — src/ragmur/ingestion/extractors/core.py
- Identificador de estilo de Word — Word guarda el estilo «Título 1» con el identificador `Ttulo1` (sin tilde) en español, distinto de `Heading1`; hay que reconocer ambos para detectar los títulos — src/ragmur/ingestion/extractors/core.py
- `iter_inner_content()` — Recorre el cuerpo de un DOCX en orden de documento, mezclando párrafos y tablas, para no leer todas las tablas al final — src/ragmur/ingestion/extractors/core.py
- Aviso en lugar de rechazo — Cuando parte del texto no se puede leer, el extractor devuelve lo legible con una advertencia en vez de descartar el documento entero; solo rechaza si no queda nada — src/ragmur/ingestion/extractors/core.py
- Lookbehind (`(?<=...)`) — Parte de una expresión regular que mira el texto anterior sin consumirlo; el divisor lo usa para cortar solo tras `.`, `!` o `?` — src/ragmur/verification/splitter.py
- Barrido de profundidad — Medir la misma búsqueda con 30, 50 y 100 candidatos para ver cuánto sube la cobertura antes de cambiar el ajuste, en vez de fiarse de la intuición — eval/phase1/search_compute.py
- Umbral sobre la nota del reordenador — La nota es un número crudo de un modelo concreto (puede ser negativo): solo se compara con otras notas de ese modelo, nunca con las de RRF, y si cambia el modelo hay que volver a medir el corte — services/answer/src/ragmur_answer/generation/evidence.py
- Avisar frente a abstenerse — Una señal que se equivoca a veces puede ser mala para callar respuestas y buena para marcarlas, porque una falsa alarma cuesta un aviso y no una respuesta — services/answer/src/ragmur_answer/api/routes.py
- Examen sellado — Datos que no se miran hasta tener el arreglo terminado y los mínimos escritos; si se ajusta mirándolos, la nota sale mejor de lo que es — eval/results/u-2026-12-16/plan.md
- Candidatos del reordenador — Cuántos fragmentos de la búsqueda rápida reordena el modelo lento; más candidatos encuentran más respuestas pero tardan más — services/answer/src/ragmur_answer/client/core.py
- Reductor de palabras (stemmer) — Corta las palabras a su raíz («corriendo» y «corre» coinciden); es de un solo idioma, y con el idioma equivocado pierde coincidencias — services/core/src/ragmur/retrieval/sparse.py
- Conjunto de reserva — Preguntas que no se usan para elegir nada y se leen una sola vez para dar la cifra honesta — eval/phase1/ceiling.py
- Regresión logística — Suma con pesos de varios números que se convierte en una probabilidad entre 0 y 1; los pesos se aprenden de ejemplos con su respuesta conocida — eval/phase1/answerability.py
- Lector con «sin respuesta» (SQuAD 2.0) — Modelo que busca la respuesta dentro de un párrafo y también puntúa «aquí no está»; la diferencia entre las dos notas dice cuánto contesta el párrafo — eval/phase1/reader_model.py
- Comparar a igual falsa alarma — Para saber si una señal de aviso es mejor que otra, se fijan las dos para que molesten igual a las respuestas buenas y se cuenta cuántas trampas caza cada una — eval/phase1/answerability.py
- Área bajo la curva ROC — Probabilidad de que un ejemplo positivo puntúe más que uno negativo, elegidos al azar; 0,5 es azar y 1 es perfecto — training/answerable_model.py
- Ajuste fino puntual — Entrenar con un sí o no por cada par, para que una misma nota signifique lo mismo en cualquier pregunta y sirva para un corte fijo — training/answerable_model.py
- Reparto con sal — Añadir un texto fijo antes de calcular la huella, para que un reparto nuevo no siga el mismo patrón que otro reparto por huella — eval/phase1/answerable.py
- Puerta por familia de examen — Cada conjunto de otra forma necesita su regla de trampas y de falsas alarmas; si solo se miran las falsas alarmas, puede colarse que se avisen menos trampas — eval/phase1/answerable.py
- MCP (Model Context Protocol) — Forma estándar de dar herramientas a un agente de IA: el agente pregunta qué herramientas hay y las llama con argumentos validados — clients/mcp/src/ragmur_mcp/server.py
- Transporte stdio — El agente arranca el servidor como proceso hijo y le habla por su entrada y salida estándar; por eso el servidor nunca escribe en la salida estándar, solo registra en el error estándar — clients/mcp/src/ragmur_mcp/server.py
- PR_SET_PDEATHSIG — Pide al núcleo de Linux que mate a un proceso hijo cuando muere su padre; evita túneles SSH huérfanos si el agente mata el servidor de golpe — clients/mcp/src/ragmur_mcp/tunnel.py
- Retry-After — Cabecera con la que el servidor dice cuántos segundos esperar antes de repetir; el cliente espera y reintenta en vez de fallar — deploy/upload_folder.py
- Doble de prueba (`Mock`) — Objeto falso que sustituye a un modelo en un test; si el código pasa a llamar a otro método, hay que preparar ese método en el doble, o el test falla (o pasa) por un motivo equivocado — services/core/tests/retrieval/test_search_api.py
- Examen con respuesta conocida — Preguntas cuya respuesta correcta sale de un dataset hecho por personas; un programa compara y la nota sale igual en cada ejecución — eval/live_exam.py
- Mitades `tune` y `check` — Se decide un cambio con una mitad de las preguntas y se confirma con la otra; si solo mejora la primera, el cambio se ajustó a esas preguntas y no es una mejora real — eval/live_exam.py
- Intervalo de Wilson — Margen alrededor de un porcentaje calculado con pocos casos: con 30 preguntas, un 87 % puede ser en realidad un 70 % o un 95 %, así que una diferencia pequeña entre dos ejecuciones puede ser ruido — eval/reader/scoring.py
- Fuga entre casos — Una pregunta que debería quedar sin respuesta la tiene escrita en otro documento subido; el examen la quita comprobándolo con un programa — eval/live_exam.py
- Juez LLM — Una IA en la nube pone una segunda nota junto a la del programa; nunca es el modelo que redacta, para que no se corrija a sí mismo — eval/judge.py
- `asyncio.Semaphore` — Deja pasar solo N tareas a la vez; con `gather` lanza muchas llamadas sin pasar del límite de peticiones del proveedor — eval/judge.py
- Guardar antes de juzgar — El examen escribe sus filas en disco y después llama al juez; si la cuota del juez se acaba, se repite solo el juicio (`regrade`) y no las respuestas — eval/live_exam.py
- Cortes por deciles — Los umbrales a probar salen de los valores reales de la mitad `tune`, no de una escala inventada; así ningún corte cae fuera de los datos — eval/doubt_signals.py
- Respuesta en algún fragmento — Mide si la respuesta correcta aparece en cualquiera de los 5 fragmentos encontrados, aunque venga de otro documento; separa un fallo de búsqueda de un fallo de redacción — eval/live_exam.py
- Prueba de McNemar — Compara dos versiones sobre las mismas preguntas mirando solo las que cambian de resultado; dice si «gana 69, pierde 27» puede ser casualidad — eval/phase1/topk.py
- Leer los casos ganados — Antes de creer una subida, se leen al azar casos que pasaron a acierto: comprueba que el arreglo es real y no un cambio de forma que el corrector premia — eval/phase1/reader_exact.py
- Repetición sin desplegar — Se guardan una vez los fragmentos de la búsqueda real y se prueban varios prompts o redactores sobre ellos; solo cambia lo que se mide — eval/own_replay.py
- Ruido de la GPU — El mismo modelo con temperatura 0 escribió distinto 20 de 81 respuestas en producción y en la repetición, pero solo cambió la nota de 1; por eso 2 o 3 casos ganados o perdidos de 172 no prueban nada — eval/own_replay.py
- Solape entre fragmentos — Cada fragmento repite el final del anterior para no partir una idea; en una lista de filas largas, ese trozo repetido es la cola de una fila sin su nombre, y el redactor la pega a la fila siguiente — eval/whole_lines.py
- Examen construido por programa — Datos inventados con la respuesta conocida y muchos casos del fallo que se busca; mide un arreglo que un examen real, con uno o dos casos de ese fallo, no puede mostrar — eval/row_exam.py
- Cambio temporal con `mock.patch.object` — Sustituye una función de otro módulo solo dentro de un bloque `with` y la devuelve al salir, aunque haya un error; así `eval/` prueba otro troceado sin tocar `core` — eval/whole_lines.py
- rollback() caduca los objetos — Al deshacer una transacción, SQLAlchemy olvida los datos de todos los objetos de esa sesión; leerlos después lanza otra consulta, que en código asíncrono falla — services/core/src/ragmur/ingestion/pipeline.py
- __cause__ (cadena de errores) — `raise A from B` guarda en A el error original B; así el log puede decir qué falló de verdad sin copiar el mensaje — services/core/src/ragmur/core/logging.py
- Simulacro que miente — Un test con un servidor falso solo vale si el falso responde igual que el real; el nuestro devolvía 202 y el real 200, y el fallo pasó oculto — tests/deploy/test_upload_folder.py

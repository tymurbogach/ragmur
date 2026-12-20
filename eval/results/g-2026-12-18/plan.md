# Ciclo G: plan para seguir mejorando (2026-12-18)

Escrito antes de medir ninguna palanca de este ciclo. Las cifras de «Punto de partida» salen de datos ya medidos en los ciclos F y P, sin GPU.

## Punto de partida

Producción hoy: búsqueda con 30 candidatos y redactor `qwen3.5:4b` sin razonamiento (`LLM_THINK=false`). Inglés con la línea «Answer in English.» (respuestas `answers.mlqa.4b-l.jsonl`, el 69,1 % del informe F). Español con el prompt de siempre (`answers.mlqa.4b.jsonl`).

MLQA, 1.500 preguntas por idioma (el marcador del ciclo F):

| | Español | Inglés |
|---|---:|---:|
| La búsqueda manda el párrafo bueno entre los 5 fragmentos | 81,1 % | 84,6 % |
| De esas, el redactor acierta (contención literal) | 68,2 % | 80,7 % |
| De esas, el redactor dice `NO_INFO` | **9,9 % (120)** | 4,6 % (58) |
| De esas, otra respuesta | 18,4 % (224) | 12,1 % (154) |
| Acierto total, corrector literal | 56,3 % | 69,1 % |
| Acierto total, corrector tolerante (borrador, abajo) | 59,7 % | 71,6 % |

Lo que dicen estos números:

1. **El mayor fallo arreglable está en la fase 2, en español:** con la respuesta delante, el redactor dice `NO_INFO` en 120 preguntas, unos 8 puntos del total. En 12 casos leídos, en la mayoría la respuesta está escrita tal cual en el fragmento [1] (por ejemplo «Invincible Youth 2», «1998», «X-Files»). Otros 20 de los «otra respuesta» son también negativas, dichas con palabras («no se especifica...»).
2. **Parte del 56 % es el corrector.** La contención literal no acepta «oscuros» si la respuesta humana es «oscuras», ni una respuesta correcta más corta que una respuesta humana de una frase entera. Un corrector tolerante, hecho por programa, sube 3,4 puntos en español y 2,5 en inglés sin tocar el sistema.
3. **La nota del reordenador no separa** esas 120 negativas de las preguntas trampa de NoMIRACL-es `dev`: sus deciles son casi iguales (mediana 0,97 frente a 0,58; con el corte 0,75 quedan por encima el 53 % y el 48 %). Una «segunda oportunidad solo si la nota es alta» no tiene techo. Se descarta sin gastar GPU.
4. **La fase 1 casi no tiene margen.** El ciclo P dejó una sola palanca: 100 candidatos (+1,2 a +2,2 puntos de búsqueda). Al total llegan unos 1,4 puntos (acierto del redactor × ganancia de búsqueda). El 88 % de los fallos de búsqueda en español son preguntas sin contexto que ningún buscador encuentra; no se persiguen.

## Reglas del ciclo

- Fase 2 (`answer`): un LLM redacta y puede revisar. La nota la calcula siempre un programa (regla 2). Ningún LLM, tampoco el asistente que escribe este plan, etiqueta ni juzga respuestas.
- La cifra principal sigue siendo la contención literal, para comparar con el ciclo F. El corrector tolerante se informa al lado y una palanca no puede bajarlo.
- Cada puerta se escribe antes de leer su examen. Se ajusta en selección; se confirma una vez.
- Producción no cambia sin el visto bueno de Tymur. Antes de cambiarla: etiqueta de vuelta atrás de la imagen y copia de `.env.answer`.
- GPU de Skynet: comprobar antes que no hay un juego en marcha (uso < 25 %). Todo en contenedores desechables `ragmur-p2-j-*`; el tenant `tymur` no se toca.

## Reparto de preguntas (fijado antes de medir)

Las preguntas de MLQA-es `test` ya están todas repartidas: marcador (1.500), examen nuevo de F04 (1.400), `confirm` (1.500) y `reserve` (853).

| Uso | Español | Inglés |
|---|---|---|
| Selección del redactor (se lee muchas veces) | MLQA `dev` (500) + marcador F (1.500, ya tiene respuestas de la base) | MLQA `dev` (1.148) + marcador F (1.500) |
| Trampas en selección | NoMIRACL-es `dev` (245 trampas) + examen F04 (700 trampas por construcción) | NoMIRACL-en `dev` |
| Confirmación, una lectura por palanca | `confirm` (1.500): la mitad por SHA-256 del id pasa a trampa por construcción | 1.500 preguntas nuevas de MLQA-en `test` (quedan unas 5.500 sin usar), igual partidas |
| Combinación final, una lectura | `reserve` (853), igual partida | 1.500 nuevas más |

**Trampa por construcción** (patrón de `eval/phase1/fresh_es.py`): se quitan de la lista los fragmentos del párrafo de origen y los que contienen la respuesta humana, y el redactor recibe los 5 mejores que quedan. La respuesta correcta es no contestar o contestar con aviso.

`confirm` y `reserve` ya se leyeron en el ciclo P, pero solo la búsqueda. Las respuestas del redactor sobre ellas no se han visto nunca.

## Fases

### G1. La regla de medir (sin GPU)

Congelar el corrector tolerante como programa en `eval/phase1/`, con tests. Borrador medido arriba:

- quita tildes, mayúsculas y signos;
- quita la terminación ligera (`o`, `a`, `os`, `as`, `es`, `s`) en palabras de más de 3 letras;
- acepta la respuesta dentro de una respuesta humana larga (4 palabras o más) si la respuesta tiene 2 palabras o más;
- acepta F1 de palabras de 0,5 o más;
- una respuesta con `NO_INFO` nunca acierta.

Contar también las negativas dichas con palabras, con una lista fija de expresiones.

**Hecho cuando:** el corrector tiene tests y una prueba de falsos aciertos por construcción. Esa prueba empareja cada respuesta con la respuesta humana de otra pregunta al azar y debe aceptar el 1 % o menos. Si pasa del 1 %, se endurece la regla antes de usarlo, nunca después de ver una palanca.

### G2. Activar los 100 candidatos de búsqueda

`ANSWER_SEARCH_CANDIDATES=100` ya existe y está apagado (§3.85).

1. Selección: redactor de producción con 100 candidatos sobre MLQA de selección y NoMIRACL `dev`, en los dos idiomas.
2. Puertas del aviso sobre NoMIRACL `dev`. Español (§3.76): `weak_evidence` avisa en el 25 % o más de las trampas contestadas y la falsa alarma es del 7 % o menos. Inglés (§3.82): el aviso total, de búsqueda más autorrevisión, deja como mucho 2 puntos más de trampas sin avisar y la falsa alarma es del 13 % o menos. Si un corte las rompe, se recalcula en `dev` con la misma regla con la que se eligió.
3. Acierto total: no baja (McNemar). La ganancia esperada es pequeña, unos 1,4 puntos.

**Hecho cuando:** pasa las puertas y se suma a la combinación final (G5). No se despliega sola.

### G3. El redactor en español deja de negarse con la respuesta delante

Candidatos, del más barato al más caro. Cada uno se mide solo frente a la base, sobre la selección:

| Id | Candidato | Coste |
|---|---|---|
| G3a | Regla 3 del prompt reescrita: `NO_INFO` solo si ningún fragmento trata de lo que se pregunta; si uno lo dice, contestar con él y citarlo | Ninguno |
| G3b | `LLM_THINK=true` (nunca medido) | Latencia; se mide |
| G3c | `gemma4:e4b` como redactor (ya está en Skynet; solo se midió como verificador) | 6,6 GB frente a 3,3 GB; comprobar que cabe con `core` |

**Puertas en selección** (las dos a la vez, en español; en inglés solo se exige no empeorar):

1. Acierto literal +2,0 puntos o más y McNemar p < 0,05 en MLQA de selección (2.000 preguntas). El acierto tolerante no baja.
2. Trampas contestadas sin aviso: como mucho +2 puntos en NoMIRACL-es `dev` y en las 700 trampas de F04. §3.75 mostró que los cambios de prompt mueven las dos cifras juntas; esta puerta es la que manda.
3. Mediana del tiempo de redacción: como mucho +1,5 s (G3b). Memoria de GPU: cabe con el despliegue entero (G3c).

**Confirmación:** el mejor candidato que pase se lee una vez en `confirm` (español) y en las 1.500 nuevas (inglés): +1,5 puntos o más con p < 0,05, y trampas sin aviso +2 puntos como mucho. Si ninguno pasa en selección, `confirm` queda sin leer.

### G4. Menos trampas sin aviso en español (opcional, solo si G3 termina)

Hoy en español el 22,2 % de las trampas sale sin aviso. La autorrevisión con el propio 4b suspendió por falsas alarmas (16 % a 29 %, §3.82). Candidato: `gemma4:e4b` como revisor `blind`, con el redactor que salga de G3. Puertas de F04: trampas sin aviso −25 % o más, McNemar p < 0,05, falsas alarmas 13 % o menos, +1 s o menos. Antes de medir: comprobar que el 4b y el e4b caben juntos con `core` en 16 GB. Si no caben, G4 se cierra sin medir.

### G5. Combinación final y despliegue

1. Una lectura de `reserve` (español) y de 1.500 preguntas nuevas (inglés) con todo lo que pasó, frente a producción.
2. Informe a Tymur: búsqueda, redactor y regla de medir por separado, con intervalos y p.
3. Despliegue solo con su visto bueno, con etiqueta de vuelta atrás y copia de `.env.answer`.

## No se hace en este ciclo (y por qué)

| Idea | Motivo | Condición para reabrirla |
|---|---|---|
| Segunda oportunidad según la nota del reordenador | Las notas de las negativas con respuesta y de las trampas casi coinciden (punto 3) | Una señal nueva que las separe |
| Reordenador nuevo (P4) | El hueco que queda es sobre todo de preguntas sin contexto | Un examen con preguntas que se entienden solas y techo de 3 puntos o más |
| Verificador mmBERT o PsiloQA (P5) | LettuceDetect, de la misma familia, suspendió (§3.80) | Tras G4, si las trampas siguen por encima del 20 % |
| MIRACL con negativos difíciles (P6) | En MIRACL-es la búsqueda ya está en el 99,4 % (§3.77) | Para confirmar un cambio de búsqueda futuro |
| Modelo de embedding nuevo | No mejora la tubería completa (§3.84) | Un reordenador nuevo que cambie el reparto |
| Reductor inglés por idioma | No pasó en `reserve2` (§3.85) | Medir el reductor global sobre `reserve2` |
| Redactor `qwen3.5:9b` | Acierta menos (§3.78) | — |
| Las preguntas MLQA sin contexto | Ningún buscador puede encontrarlas | — |

## Coste estimado

GPU de Skynet: unos 40 minutos por candidato de redactor en selección, unas 4 horas para G2 y G3 enteras, 1 hora para cada lectura de confirmación o final. G1 no usa GPU.

## Registro del dimensionado

Script de un solo uso que dio estas cifras (G1 lo convierte en código con tests): corrector tolerante, negativas con palabras y deciles de la nota del reordenador. Datos: `eval/.datasets/final/{es,en}/` y `eval/.datasets/nomiracl/dev.*`.

## Adenda del 2026-12-18, antes de medir G2 y G3

**G1 cerrada:** el corrector tolerante acepta el 0,31 % (es) y el 0,29 % (en) de respuestas emparejadas con otra pregunta. Base: español 56,3 % literal y 59,3 % tolerante; inglés 69,1 % y 71,1 % (`g1-corrector.json`).

**G2, cambio de examen para el aviso.** NoMIRACL no pasa por el índice: reordena su propia lista de pasajes, así que el número de candidatos no le afecta. El aviso con 100 candidatos se mide con trampas por construcción: en español el examen de F04 (699 trampas y 566 contestables usables), en inglés 700 trampas y 700 contestables nuevas (`eval/.datasets/final/g/en.trap.json`). Puertas de G2 sobre esos exámenes: trampas sin aviso como mucho +2 puntos, falsas alarmas como mucho +2 puntos, y el acierto literal en la selección no baja (McNemar).

**G3, orden de las medidas.**

- El prompt nuevo (G3a) es `PROMPT_G3A` en `eval/phase1/writer_g.py`, escrito antes de medir. Solo cambia la regla 3.
- El razonamiento (G3b) se mide primero en 400 casos de la selección. Si la mediana sube más de 1,5 s, se cierra sin medir el resto.
- El inglés solo se mide para un candidato que pase en español.
- Trampas en selección en español: NoMIRACL-es `dev` (245) y F04 (699). Base de hoy: 23,3 % y 19,7 % sin aviso.

**Preguntas inglesas nuevas fijadas hoy** (`eval/.datasets/final/g/en.{trap,confirm,final}.json`): 1.400 para trampas de selección, 1.500 para confirmación y 1.500 para la prueba final, sin repetir ninguna de MLQA-en `test` ya usada.

## Segunda adenda del 2026-12-19, antes de medir `e4b-prompt`

G3 en selección, español (`g3a-es-*.json`, `g3c-es-*.json`):

| Candidato | Acierto literal (2.000) | Trampas sin aviso, NoMIRACL-es `dev` | Trampas sin aviso, F04 | Mediana | ¿Pasa? |
|---|---|---|---|---|---|
| G3a, prompt | 57,6 a 59,6 (77 / 37, p = 0,0002) | 23,3 a 36,7 % | 19,7 a 21,7 % | 0,5 s | No: trampas |
| G3b, razonamiento | sin medir entero | — | — | 19 s (43 casos) | No: tiempo |
| G3c, `gemma4:e4b` | 57,6 a 58,0 (p = 0,64) | 23,3 a 19,2 % | 19,7 a 18,2 % | 0,27 s | No: acierto |

Ninguno pasa: `confirm` sigue sin leer.

Candidato añadido después de ver estos números, y por eso marcado como tal: `gemma4:e4b` con el prompt de G3a (`e4b-prompt`). Idea: G3a contesta más y `gemma4:e4b` inventa menos. Mismas puertas de selección que G3, sin cambiar ninguna.

## Tercera adenda del 2026-12-19, con la base de hoy y antes de leer G5

**Base del mismo día.** La GPU no da siempre la misma respuesta: con los mismos fragmentos y temperatura 0, la base de hoy (`fresh`) cambia el 3 % de las respuestas frente a la del ciclo F, en los dos sentidos (español 37 a favor y 34 en contra sobre 2.000; inglés 38 y 35 sobre 2.648). Ese es el ruido de fondo. Todas las cifras de abajo se comparan con `fresh` (`gx-*.json`). En las trampas inglesas la base es `base`, generada también hoy.

| Palanca | Acierto literal, selección | Trampas sin aviso, F04 o inglés | Trampas sin aviso, NoMIRACL-es | Falsas alarmas (mismos casos) | ¿Pasa? |
|---|---|---|---|---|---|
| G2, 100 candidatos, español | 57,5 a 57,2 (81 / 86, p = 0,76) | 19,6 a 20,0 (p = 0,61) | no le afecta | 16,7 a 15,6 | Sí: no baja |
| G2, 100 candidatos, inglés | 70,0 a 72,1 (140 / 84, p = 0,0002) | 9,2 a 9,4 (p = 1) | — | 36,6 a 36,5 | Sí |
| G3a, prompt | 57,5 a 59,6 (79 / 36, p < 0,001) | 19,6 a 21,7 (+2,1) | 23,7 a 36,7 | — | No: trampas |
| G3c, `gemma4:e4b` | 57,5 a 58,0 (p = 0,52) | 19,6 a 18,2 | 23,7 a 19,2 | — | No: acierto |
| `e4b-prompt` (añadido tarde) | 57,5 a 57,5 (p = 0,95) | 19,6 a 17,7 (p = 0,015) | 23,7 a 18,8 (p = 0,043) | — | No: acierto |

Lecturas:

- En español, los 100 candidatos ponen el párrafo bueno delante en 28 casos más de 2.000. Es menos que el ruido de fondo, y por eso el acierto no se mueve.
- El aviso medido aquí es solo el corte de la nota del reordenador. En inglés, producción también usa la autorrevisión (`blind`), que este arnés no repite con 100 candidatos.
- `e4b-prompt` deja menos trampas sin aviso, pero son dos pruebas sobre un brazo añadido tarde. Es una pista para G4, no una prueba.
- G3 se cierra sin ganador. `confirm` queda sin leer.

**Puertas de G5, fijadas antes de leer.** Una sola lectura de `reserve` (español, 853) y de las 1.500 preguntas finales inglesas (`en.final.json`), con el redactor de producción, 30 frente a 100 candidatos:

1. Inglés: el acierto literal sube con p < 0,05 (McNemar).
2. Español: el acierto literal no baja con p < 0,05.
3. Antes de desplegar, el aviso inglés completo (corte más autorrevisión) se mide en las trampas inglesas con 30 y con 100 candidatos: como mucho +2 puntos de trampas sin aviso.

Si 1 o 2 fallan, los 100 candidatos no se despliegan y el ciclo se cierra con el informe. G4 se puede hacer antes o después: primero se comprueba que el 4b y el e4b caben juntos con `core` en 16 GB.

## Resultado de G5 (2026-12-20), lectura única

Redactor de producción, 30 frente a 100 candidatos, respuestas generadas en la misma sesión (`g5-*.json`):

| Puerta | Examen | 30 candidatos | 100 candidatos | A favor / en contra | p | ¿Pasa? |
|---|---|---:|---:|---|---:|---|
| 1. Inglés sube | 1.500 finales, acierto literal | 71,9 | 74,0 | 81 / 49 | 0,006 | Sí |
| 2. Español no baja | `reserve` (853), acierto literal | 58,1 | 60,4 | 44 / 25 | 0,03 | Sí (sube) |
| 3. Aviso inglés completo | 695 trampas inglesas, sin aviso | 9,1 % | 9,4 % | 5 / 3 | 0,73 | Sí (+0,3) |

Falsas alarmas del aviso inglés completo, sobre los mismos 467 casos: 37,0 % y 37,4 %. El acierto tolerante sube igual: español 61,3 a 63,1, inglés 73,9 a 76,2.

En selección el español no se movió (57,5 a 57,2); en `reserve` sube 2,3. Las dos lecturas juntas apuntan a una ganancia real pequeña en español, del orden de 1 punto. El inglés sube en las dos.

**Decisión pendiente de Tymur:** desplegar `ANSWER_SEARCH_CANDIDATES=100`. Coste: unos 270 ms más por búsqueda (§3.85).

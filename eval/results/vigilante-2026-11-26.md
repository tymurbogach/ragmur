# Informe vigilante: qué verificador gana (2026-11-26)

Informe de la mañana en español sencillo. Nada se adopta esta noche: adoptar es una decisión tuya (N04).

## Qué se midió

- **Práctica:** 3.124 pares (pregunta y texto) en español de InferES, temas 1-5. Se parte en dos mitades: la **mitad de selección** (1.503 pares) sirve para elegir el **umbral** (el punto de corte: por encima se dice "apoya", por debajo no), y la **mitad de confirmación** (1.621 pares) sirve para comprobar que lo elegido funciona de verdad en pares nuevos.
- **Segunda prueba:** 233 afirmaciones reales de documentos europeos (EU dev: 74 apoyadas, 79 contradichas, 80 sin respaldo). Comprueba que el ganador no solo vale para el examen de práctica.
- **Candidatos:** la base actual (mDeBERTa), tres modelos NLI parecidos (C1, C3, C4), un modelo de lenguaje local como verificador (L1, `gemma4:12b`) y las combinaciones **AND(base, X)** (AND significa: el apoyo solo vale si los dos modelos —la base y el otro— apoyan a la vez). L2 (`gpt-oss:20b`) no se pudo medir: pide 15 GB libres de memoria de GPU y solo había 13,2 GB con el servicio parado (12,9 GB tras dos esperas de 15 min).
- Todo se midió en Skynet (tarjeta RTX 5080 de 16 GB). Sin sellados: el examen final sigue intacto.

## Quién gana en calidad

Gana **AND(base, L1)**: el apoyo solo vale si la base y el modelo de lenguaje `gemma4:12b` apoyan los dos.

- **Respaldo falso (FS)** en confirmación: **0,0164**. FS significa: de cada 100 pares que no están apoyados, a cuántos se les da apoyo por error. 0,0164 son unos 16 de cada 1.000. Es el más bajo de los tres que pasan las reglas (AND(base,C3): 0,0350; L1 solo: 0,0361). Entre 1.621 pares, el **margen de error (Wilson)** va de 0,0100 a 0,0269: Wilson es el intervalo donde está el valor real con un 95 % de confianza (Wilson [0,0100, 0,0269]).
- **Recall de apoyo** en confirmación: **0,5000**. Recall significa: de cada 100 apoyos verdaderos, cuántos caza. Caza 50 de cada 100, igual que la base (0,4972) y por encima del suelo exigido (0,50).
- En la segunda prueba (EU): FS 0,0063 y recall 0,5541. En la práctica entera (3.124): FS 0,0202 y recall 0,5056. Umbral usado: base 0,75; L1 no usa umbral (su veredicto es su etiqueta).

Por qué gana: la base sola se equivoca dando apoyos falsos (0,0460) y el modelo de lenguaje solo también (0,0361); al exigir que los dos estén de acuerdo, los errores de uno los frena el otro y el respaldo falso cae a menos de la mitad. El precio es cazar menos apoyos que L1 solo (0,5000 frente a 0,7147). AND(base,C3), el segundo, queda en 0,0350/0,5226.

Los demás, resumido: C1, C3 y C4 solos no pasan la primera regla (R1); AND(base,C1) y AND(base,C4) tampoco; la base es solo la referencia y no compite. L2 está bloqueado por memoria (ver abajo).

## Cuánto cuesta

- Base: 1,21 ms por par y 656 MB de memoria de GPU. C1: 2,79 ms y 2.307 MB. C3: 2,93 ms y 2.307 MB. C4: 1,21 ms y 1.186 MB.
- L1 (`gemma4:12b`): mediana 0,49 s por par (p95 0,72 s; p50 es la mediana: la mitad de los pares tarda menos; p95 es el valor que solo supera el 5 % más lento), 1,5 GB en GPU al 100 %, 621 s en total para 3.357 pares. El modelo de lenguaje es unas 400 veces más lento que la base por par.
- AND(base,L1) en serie suma los dos: unos 0,5 s por frase verificada más la base, y necesita la base (656 MB) más el LLM (1,5 GB) más los otros dos modelos del servicio cargados a la vez.
- El coste del LLM no elimina a nadie por regla: se informa y decides tú en N04.

## Recomendación y tu decisión

Recomendación: **adoptar AND(base,L1) en N04 o mantener el modelo actual**. Es el ganador claro en calidad (menos de la mitad de respaldos falsos que la base con el mismo recall), pero cada frase verificada pasa a costar medio segundo y a depender de Ollama. Si el verificador debe ser rápido y funcionar sin servicio extra, quédate con la base.

Tu decisión (N04, solo con tu orden):

1. **Adoptar AND(base,L1):** `/verify` pasa a usar dos modelos en cascada, con la base a umbral 0,75 y L1 como revisor discreto. Hay que diseñar la cascada (latencia, qué pasa si Ollama cae), medir VRAM conjunta y latencia suma, y pasar la puerta completa.
2. **Mantener el actual:** no se cambia nada; el informe queda como evidencia.
3. **Plan B (reentrenar):** solo si no quieres depender de un LLM y ningún NLI te convence (ver alternativa abajo).

## Alternativa: plan B por si quieres reentrenar (no adoptado)

Si no quieres adoptar al ganador, este es el camino para entrenar un verificador propio con datos en español. Es una alternativa, no una recomendación: nadie la ha ejecutado ni medido.

1. **Candidatos** (todos con etiqueta de 3 clases: apoyo / contradicción / sin respaldo):
   - XNLI-es (parte `es` de facebook/xnli): 2.490 validación + 5.010 test, traducción humana del inglés. Licencia CC BY-NC 4.0 (no comercial: solo vale para un servicio interno o de investigación, no para venderlo).
   - esXNLI (artetxem/esxnli): 2.490 pares escritos primero en español y traducidos por profesionales. Mejor calidad que una traducción automática. Licencia sin aclarar: hay que pedir permiso o confirmarla antes de usarlo.
   - nli-es (somosnlp-hackathon-2022/nli-es): unos 346k pares en español, mezcla de XNLI-es más SNLI y MNLI traducidos con máquina. Mucho volumen pero con ruido de traducción. Licencia confusa (la etiqueta dice CC BY-SA 4.0 pero el texto dice no comercial BY-NC-SA 4.0): tratarlo como no comercial hasta aclararlo.
2. **Punto clave:** InferES no sirve para entrenar en el plan B. Su train entero (temas 1-5) es la práctica y su test (temas 6 y 10) está sellado. Entrenar con ellos sería hacer trampa en el examen. Tampoco se usan `eval/eu_nli_test.yaml`, reservas ni XQuAD `reserve`.
3. **Solapes** (riesgo de que el examen ya esté visto en el entrenamiento): XNLI-es y nli-es vienen del mismo MNLI/SNLI inglés y comparten premisas; si se entrena con nli-es, XNLI-es ya no vale como examen limpio (medir solo con InferES práctica y EU dev). esXNLI usa otros textos (español nativo, 5 géneros), así que el solape literal con InferES es bajo, pero puede compartir artículos parecidos: filtrar pares casi idénticos a la práctica (comparar textos normalizados por hash) antes de entrenar. nli-es suena a traducción automática; conviene mezclarlo con esXNLI (poco pero bueno) mejor que usarlo solo.
4. **Receta honesta:** entrenar con XNLI-es validación + esXNLI (unos 5k pares buenos) más una muestra filtrada de nli-es (p. ej. 20-50k) sin los duplicados de la práctica; medir solo en InferES temas 1-5 y EU dev; sellados intactos.
5. **Coste** (orden de magnitud): reajustar el mDeBERTa actual con LoRA (reentrenar solo una parte pequeña del modelo) tarda unas pocas horas en una RTX 5080 como la de Skynet y cuesta unos pocos euros de luz (o 1-5 $ en nube). El coste real es el trabajo de una persona durante 1-3 días: limpiar, quitar solapes y medir. Etiquetar miles de pares nuevos a mano costaría miles de euros y no hace falta para el plan B.

Fuentes: artículo InferES (https://aclanthology.org/2022.coling-1.340/, CC BY 4.0); `venelin/inferes` (https://huggingface.co/datasets/venelin/inferes); `somosnlp-hackathon-2022/nli-es` (https://huggingface.co/datasets/somosnlp-hackathon-2022/nli-es); esXNLI (https://github.com/artetxem/esxnli, artículo https://arxiv.org/abs/2004.04721); XNLI-es (https://huggingface.co/datasets/facebook/xnli, licencia https://github.com/facebookresearch/XNLI/blob/main/LICENSE, CC BY-NC 4.0); SNLI (https://nlp.stanford.edu/projects/snli/); MNLI (https://cims.nyu.edu/~sbowman/multinli/); detalle de solapes y SHA en el informe explora de V07 (fuera de Git).

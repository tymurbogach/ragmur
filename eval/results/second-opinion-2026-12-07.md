# Segunda opinión de un LLM en español (2026-12-07)

## Reglas fijadas antes de medir

**Pregunta:** si `qwen3.5:4b` (el modelo de `answer`) revisa cada frase, ¿se reconocen más frases ciertas sin dar por buenas más falsas?

**Base:** el verificador actual (mDeBERTa, umbral 0,90). Sus veredictos son los de la ejecución `20261207T010533-bf462eb5`.

**LLM:** `qwen3.5:4b` con el texto congelado `eval/phase1/prompts/verify_llm_v1.md`, temperatura 0, semilla 7, razonamiento apagado, tope 1.024 y una petición a la vez.

**Datos:** InferES práctica (3.124 pares, mitades de selección y confirmación) y EU dev (233 pares). Etiquetas humanas. Ningún sellado: los temas 6 y 10 de `train.csv` y `eu_nli_test.yaml` no se abren.

**Políticas:** `llm` (solo el LLM), `either` (apoyo si apoya la base **o** el LLM) y `both` (apoyo solo si apoyan los dos).

**Regla principal:** `either` pasa si en confirmación **y** en EU dev el falso apoyo (FS) es de 5 % o menos y el recall supera al de la base.

`llm` y `both` se informan con la misma regla, pero no sustituyen a la principal. Esta medida no adopta nada.

**Límites declarados antes de medir:**

- EU dev ya se usó en el ciclo V y como puerta en dos reentrenamientos: su resultado pesa menos.
- Las frases las escribió una persona o salen de EU dev. No son respuestas de `4b`, así que no se mide si repite sus propios errores al revisarse.

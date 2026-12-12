# Ciclo Q: informe final (2026-12-12)

## En una frase

El verificador desplegado (B1) aprueba tres exámenes nuevos y limpios. Su punto débil son las frases «neutrales» y las cifras cambiadas por otra cifra del mismo texto. La versión `float16` da los mismos veredictos y es más del doble de rápida.

## Qué se midió

- **Exámenes nuevos**: ningún modelo los había visto y se leyeron una sola vez, con candado (`training/.out/q/exam/lock.json`: 1 lectura, 12 ficheros).
- **Reglas fijadas antes de puntuar**: `training/PLAN.md`, «Ciclo Q» (commit 713efa0). Las decisiones las calcula `training/select_q.py`, no una persona ni un LLM.
- **Términos**:
  - **FS (falso apoyo)**: de las frases falsas, cuántas da por buenas. Es la cifra que más importa: queremos pocas.
  - **Recall**: de las frases verdaderas, cuántas reconoce.
  - **[a; b]**: el intervalo de Wilson al 95 %, donde estaría la cifra real con mucha probabilidad.

## Cifras limpias de B1 (0,80116 y `weak` 0,52055, RTX 5080)

| Examen | Qué es | Recall | FS |
|---|---|---|---|
| mFACE-es (626 pares) | Resúmenes de noticias de BBC Mundo, juzgados por 3 personas | 19,4 % [15,2; 24,3] | **5,6 %** [3,6; 8,6] |
| esXNLI A (1.208 pares) | Frases sueltas escritas en español por personas | 74,4 % [70,0; 78,5] | **8,7 %** [6,9; 10,8] |
| Construidos (4.000, sintético) | Wikipedia con una cifra o fecha cambiada | 80,9 % [79,1; 82,6] | **4,9 %** [4,0; 5,9] |
| RAGQuAS (36, sintético) | Respuestas con una cifra cambiada | — | 2,8 % [0,5; 14,2] |

Comparación con el examen anterior (M06): resúmenes FS 7,1 % y recall 25,2 %; frases sueltas FS 4,0 % y recall 47,8 %. Los resúmenes repiten la foto: muy prudente, muy seguro. En frases sueltas reconoce más verdades (74 %), pero deja pasar más falsas (8,7 %).

## Dónde falla

- **Frases «neutrales» de esXNLI**: FS 13,4 %. Son frases que el texto ni confirma ni niega. Las contradicciones claras casi nunca pasan: FS 4,0 %.
- **Cifra intercambiada**: si la cifra falsa aparece en otra parte del mismo fragmento, pasa el 9,0 % (fechas 7,4 %, cantidades 10,6 %). Si la cifra no aparece en ningún sitio, solo pasa el 0,7 %.
- **Decimales**: FS 11,6 % (solo 69 casos).
- **Verdades reescritas** («1.500» como «mil quinientos», u otro formato de fecha): reconoce el 62,5 %, frente al 99,3 % de la frase copiada tal cual.
- **mFACE por sistema**: FS 8,3 % en los resúmenes del modelo `best_nli`, 3,1 % en los humanos. Con solo etiquetas unánimes, FS 4,1 %.

## Decisiones (calculadas por `select_q`)

- **Q1 (modelo reentrenado con cifras): no se entrenó.** La regla pedía que B1 fallara en la práctica (FS ≥ 15 % en fechas y ≥ 10 % en cantidades). Falló mucho menos: 4,2 % y 6,3 %. El examen lo confirma (4,2 % y 5,5 %). Entrenar no tenía margen.
- **`float16`: cumple todas las reglas en la práctica.** Mismos falsos apoyos, 99,8 % a 100 % de veredictos iguales, y p95 de latencia entre un 50 % y un 63 % más bajo. En el examen (solo informativo), 99,9 % a 100 % de veredictos iguales y las mismas cifras. **Adoptarlo en el servicio pide tu visto bueno (Q07).**
- **mDeBERTa (el modelo anterior, solo contexto)**: FS 45,1 % en mFACE. Confirma que B1 es mucho más seguro en resúmenes.

## Límites

- mFACE es del mismo dominio que SEAHORSE (BBC Mundo): son filas nuevas, no un dominio nuevo. Sus rellenos son también de BBC Mundo y pueden apoyar por azar.
- Los construidos y RAGQuAS son sintéticos. RAGQuAS tiene solo 5 casos de fechas: no dice nada de fechas.
- Q no mide errores de respuestas de IA del tipo MEMERAG (FS 36,8 % en la práctica). Ese riesgo sigue igual.
- El revisor y el autor son de la misma familia de modelos (Claude): límite anotado.
- Incidencia: `select_q` usaba nombres de clase equivocados (`negative-swapped`, `hard-positive`) en la puerta y la adopción de Q1. No cambió ninguna decisión, porque Q1 no se entrenó y la regla de inutilidad solo mira el tipo. Corregido y cubierto por un test.

## Qué queda

- **Q07**, con tu visto bueno: `NLI_DTYPE=float16` en Skynet, Z01 completo y despliegue (unas 3 horas).
- **Reservas selladas para el futuro**: la mitad B de esXNLI (1.281 pares) y el cuarto cubo de Wikipedia.
- **Mejora con más margen**: las frases neutrales y las cifras intercambiadas. Hoy no hay datos de práctica limpios que justifiquen tocar el umbral.

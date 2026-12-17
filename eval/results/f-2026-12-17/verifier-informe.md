# Resultado de F03: el detector no entra

Medido el 2026-12-17 en las mitades A, con las puertas de `verifier-plan.md`.

| | Hoy | Mejor candidato en A | Hacía falta | ¿Pasa? |
|---|---:|---:|---:|---|
| Español, falso apoyo (291 frases) | 31,2 % (recall 70,2 %) | 28,0 % (recall 68,2 %), 210m en doble llave | Bajar 8 puntos | No: baja 3,2 |
| Inglés, recall con el mismo falso apoyo (194 frases) | 31,3 % (FS 22,2 %) | 31,3 %, ningún candidato lo sube | Subir 10 puntos | No |

Separación de cada detector por sí solo (AUC; 0,5 es tirar una moneda y 1,0 es perfecto):

| Detector | Sin pregunta | Con pregunta |
|---|---:|---:|
| Español 210m | 0,693 | 0,697 |
| Español 610m | 0,719 | 0,728 |
| Inglés base | 0,548 | 0,556 |
| Inglés large | 0,600 | 0,616 |

Ver la pregunta apenas ayuda. Los dos de inglés casi no separan las frases de MEMERAG.

**Consecuencia:** el verificador se queda como está en los dos idiomas. Las mitades B no se han leído.

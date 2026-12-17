# Resultado: `qwen3.5:9b` de redactor

Medido el 2026-12-17 en la RTX 5080, con el plan de `plan.md` y sin cambiarlo.

| Puerta | 4b (hoy) | 9b | ¿Pasa? |
|---|---:|---:|---|
| 1. Acierto en SQAC (1.907) | 62,0 % | 58,9 % (gana 142, pierde 201, p = 0,0017) | No |
| 2. F1 medio de tokens | 0,257 | 0,214 | No |
| 3. Se abstiene sin la respuesta (600) | 44,2 % | 74,7 % | Sí |
| 4. Trampas de NoMIRACL-es `dev` contestadas (245) | 87 | 16 | Sí |
| 5. Mediana de redacción | 0,50 s | 0,56 s | Sí |

**Veredicto:** no sustituye al 4b. Contesta peor cuando la respuesta está.

**Lo que se aprende:** el 9b distingue mucho mejor cuándo no sabe.
De las 87 trampas que el 4b contesta, el 9b se niega en 71.
El coste es que también se niega en 152 de las 1.183 respuestas correctas del 4b (12,8 %).
Esto sugiere separar las dos tareas: uno redacta y una segunda pasada revisa. Es el punto de partida de F04.

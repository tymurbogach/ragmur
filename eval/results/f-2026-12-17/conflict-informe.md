# Resultado: la regla de fuentes en conflicto no entra

Medido el 2026-12-17 en la RTX 5080. La regla pasó las tres puertas de `conflict-plan.md`. Se retiró después, porque los exámenes mostraron dos daños que esas puertas no miraban.

## Las puertas de `dev`

| Puerta | Antes | Con la regla | ¿Pasa? |
|---|---:|---:|---|
| 1. Da los dos datos cuando dos fragmentos se contradicen (119) | 56,3 % | 90,8 % | Sí |
| 2. Acierto en SQAC sin tocar (1.907) | 62,0 % | 63,4 % | Sí |
| 3. Trampas de NoMIRACL-es `dev` contestadas (245; tope 97) | 87 | 97 | Sí, en el límite |

## Lo que se vio después

| Examen | Sin la regla | Con la regla | p |
|---|---:|---:|---:|
| Trampas contestadas, NoMIRACL-es `test` (311) | 109 | 132 | 0,0014 |
| Trampas contestadas, NoMIRACL-en `test` (342) | 178 | 205 | 0,0002 |
| Acierto en MLQA, inglés (1.500) | 65,1 % | 58,9 % | < 0,001 |

**Decisión:** no entra en ningún idioma (`DECISIONS.md` §3.81). El prompt de producción queda igual que antes del ciclo F.

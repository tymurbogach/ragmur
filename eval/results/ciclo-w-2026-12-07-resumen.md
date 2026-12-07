# Ciclo W: dos servicios y reentrenamiento del verificador (2026-12-07)

Términos. `core` es el servicio de la fase 1 (guarda documentos, busca y verifica). `answer` es el servicio de la fase 2 (redacta con un LLM). `FS` (falso apoyo): parte de afirmaciones no apoyadas que el verificador da por apoyadas. `recall`: parte de afirmaciones apoyadas que acepta.

## Cuadro de resultados

| Paso | Qué se hizo | Resultado |
|------|-------------|-----------|
| W01 | Reglas y estructura por escrito | `DECISIONS.md` §3.50 |
| W02 | Fase 1 movida a `services/core` | Mismas dependencias que antes |
| W03 | Imágenes y cinco etapas en Skynet | En verde; cifras de verificación sin cambios |
| W04 | Plan de reentrenamiento y reparto de datos | `training/PLAN.md` |
| W05 | Servicio `answer` | `POST /v1/answer` con citas y verificación |
| W06 | Despliegue de los dos servicios | Prueba de punta a punta en verde con un LLM simulado |
| W07 | Las 16 etapas completas | En verde, 0 fugas (`w-2026-12-07/w07-z01.md`) |
| P1, P2 | Datos y script de ajuste fino | 0 premisas compartidas entre entrenar, validar y examen |
| P3 | Entrenamiento | Recall en confirmación 54,1 % a 63,0 % (FS 4,94 %) |
| P4 | Puerta | No pasa: FS 9,43 % en documentos reales (máximo 5 %). Candidato descartado |

## Un fallo encontrado y arreglado

Una frase copiada del documento puntuaba apoyo 0,997, y 0,826 con el marcador de cita `[1]` pegado, que la dejaba en `weak`. `answer` quita ahora los marcadores antes de verificar (`DECISIONS.md` §3.51). Un cliente que llame a `/v1/verify` directamente con marcadores sigue viendo veredictos más débiles.

## Límites

- `answer` está desplegado sin LLM: `/v1/answer` no redacta hasta que se configure uno. Nunca se ha probado con un LLM real.
- El verificador en español sigue siendo prudente con frases cortas (U03: recall 0,317 con FS 0,033).
- La configuración del LLM es global, no por tenant. El router `/v1/query` no está construido.
- Cada `/v1/answer` gasta dos peticiones de la cuota de `core`.

## Qué te toca decidir

1. Subir los commits a GitHub.
2. Qué LLM conectar a `answer` (en Skynet no caben a la vez `core` y `gpt-oss:20b` en la GPU).
3. Repetir el entrenamiento ponderando la clase neutral, o dar el límite por aceptado.

## Vuelta atrás

El despliegue anterior se conserva: carpeta `ragmur-deploy-20261119` e imagen `ragmur_deploy-api:pre-w02`.

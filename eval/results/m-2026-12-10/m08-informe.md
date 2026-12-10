# Ciclo M: informe sencillo (2026-12-10)

Objetivo: que la fase 1 tenga cifras respetables en español y en inglés antes de seguir con la fase 2. Manda el *falso apoyo* (FS): la parte de frases sin respaldo que el verificador da por buenas.

## Qué se ha conseguido

**Verificador en español: hay un candidato que aprueba el examen.** Es B1: el modelo bge-m3 ajustado con nuestros datos de entrenamiento.

| Examen (una sola lectura) | Hoy | B1 |
|---|---|---|
| Resúmenes (SEAHORSE-es): frases falsas dadas por buenas | 35,4 % | **7,1 %** |
| Resúmenes: frases verdaderas confirmadas | 45,0 % | 25,2 % |
| Frases sueltas (InferES 6 y 10): falsas dadas por buenas | 3,4 % | 4,0 % |
| Frases sueltas: verdaderas confirmadas | 35,8 % | **47,8 %** |
| Verdades marcadas como «contradichas» | 492 | 0 |

Traducido: hoy, una de cada tres frases inventadas de un resumen pasa como cierta. Con B1 pasa una de cada catorce. El precio es que B1 confirma menos verdades en resúmenes. Esas frases quedan como «sin respaldo», que es el fallo seguro.

**Verificador en inglés: se queda como está.** El candidato mejoraba la nota media, pero en MEMERAG-en daba por buenas el 46 % de las frases falsas (hoy, 19 %). Las reglas lo descartan.

**Búsqueda en inglés (texto): medida por primera vez con desglose.**

- UniDoc, páginas con la respuesta solo en texto: la página correcta sale entre las 5 primeras el 89,3 % de las veces (intervalo 85,8 a 91,9). La meta era 90 %: se queda justo por debajo.
- Con respuesta solo en una imagen baja al 47 %: el buscador lee texto y no imágenes (no hay OCR).
- Open RAGBench: la sección correcta sale entre las 5 primeras el 93,8 % de las veces. Es solo informativo, porque una IA escribió las preguntas.
- Cero fugas entre clientes (*tenants*) o usuarios en todas las pruebas.

## Qué no se ha conseguido

- **En respuestas escritas por una IA en español (MEMERAG-es), B1 sigue dando por buenas el 36,8 % de las frases sin respaldo** (hoy, 39,5 %). Es el caso más parecido a lo que producirá `/answer` en la fase 2. «Una de cada catorce» vale solo para resúmenes: en respuestas de IA es más de una de cada tres. MEMERAG-es era un veto y no una meta, así que no bloquea la adopción.
- En resúmenes en español, B1 solo confirma una de cada cuatro frases verdaderas. Ningún modelo probado llega al 40 % sin dejar pasar demasiadas falsas.
- En inglés, el falso apoyo en respuestas de IA sigue en el 19 %. La meta era 10 %.
- La nota media de referencia (70 %) no se alcanza: español 65,5 % con B1, inglés 61,0 %.
- La búsqueda en español no se ha vuelto a medir: el ciclo M solo cambió código de evaluación, no el de búsqueda del servicio.

## Qué decide ahora el usuario (M07)

Nada se ha cambiado en el servicio ni en el despliegue. Para adoptar B1 hacen falta tres «sí»:

1. **Cambiar el modelo del español** a B1, con umbral 0,80116. El servicio necesita el modelo nuevo (pesos fuera de Git, en `~/.local/share/ragmur/models/verifier-b1-epoch1`).
2. **Aceptar que el español deje de decir «contradicha»** (§3.61). El inglés ya no lo dice. La marca acertaba menos de la mitad de las veces en textos largos.
3. **Aceptar la licencia**: bge-m3-zeroshot es MIT, pero su autor lo entrenó con datos de licencias mezcladas.

Si se acepta, M07 incluye: actualizar `ARCHITECTURE.md`, recalibrar `verify_e2e`, fijar el umbral de la franja `weak` para B1 (hoy 0,5, calibrado para mDeBERTa), repetir Z01 entero y desplegar solo con visto bueno. Mejora posible tras la adopción: guardar B1 en media precisión podría bajar su latencia (hoy 2,5 veces la actual), pero hay que volver a medirlo.

## Dónde están los detalles

`m01-combine.md`, `m03-screening.md`, `m05-screening.md`, `m06-exam.md` en esta carpeta; `../search-unidoc-2026-12-10.md`, `../search-ragbench-2026-12-10.md`; decisiones §3.61 y §3.62 de `DECISIONS.md`. Hardware de todas las medidas: Skynet, RTX 5080.

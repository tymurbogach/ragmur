# T04: `/v1/verify` de extremo a extremo, inglés y español (2026-12-05)

Servicio real en Skynet (RTX 5080) con el código del ciclo T. Cada par sube su documento,
espera al indexado, busca la evidencia con la afirmación (5 fragmentos, solo ese documento)
y verifica. La respuesta correcta sale de la etiqueta del conjunto; ningún LLM interviene.
Solo afirmaciones de una frase. Los umbrales no se tocaron. Entre corchetes, Wilson al 95 %.
`FS`: parte de afirmaciones no apoyadas que el servicio da por apoyadas.
`recall`: parte de afirmaciones apoyadas que acepta.

| Idioma | Pares | FS | recall | contradicciones detectadas | errores |
|---|---|---|---|---|---|
| en | 1500 | 0.045 [0.028, 0.072] (n=356) | 0.213 [0.191, 0.238] (n=1144) | no aplica | 0 |
| es | 1500 | 0.035 [0.026, 0.048] (n=1051) | 0.528 [0.482, 0.574] (n=449) | 0.562 [0.519, 0.605] (n=507) | 0 |

Lectura:
- Inglés: el FS queda en torno al 5 % objetivo. El recall es menor que en T02 (0,351) porque
  aquí el verificador solo ve los 5 fragmentos que devuelve la búsqueda, no el documento
  entero. Es la medida de lo que verá un cliente real.
- Español: coincide con R08 (FS 0,049, recall 0,491, contradicciones 0,639 sobre el
  servicio sin el modelo en inglés). El camino del español no cambió.
- En inglés pueden salir `contradicted` en casos raros: si una afirmación o un fragmento
  no es claramente inglés, esa afirmación va al modelo multilingüe, que sí contradice.

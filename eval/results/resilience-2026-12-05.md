# Resistencia: cortes y coherencia (2026-12-05, con reintento del indexado)

La etapa corta una dependencia (pausa o parada) en plena ingesta, la
reabre y comprueba que cada documento termina `indexed` o en un estado
final documentado, sin huérfanos entre PostgreSQL y Qdrant.

Términos: *pausar* congela el contenedor (`docker pause`: el proceso no
responde pero sigue en memoria); *parar* lo apaga (`docker stop`: la
conexión se rechaza); *huérfano* es un documento `indexed` sin
fragmentos o un fragmento sin documento válido; *resto* es un fragmento
de un documento que no está `indexed`; *fuga* es un dato de un tenant
visible desde otro.

## Escenarios

| escenario | esperado | observado | veredicto |
|---|---|---|---|
| base-indexed | 4 documentos base terminan indexed y coherencia sin huérfanos | terminales=True estados=['indexed', 'indexed', 'indexed', 'indexed'] coherencia={'orphan_documents': 0, 'orphan_chunks': 0, 'stray_chunks': 0, 'cross_tenant_points': 0, 'duplicate_chunks': 0} | pass |
| cut-qdrant-pause | 5 documentos terminan indexed o failed/unsupported con motivo; 0 huérfanos | en_vuelo=5 terminales=True estados=['indexed', 'indexed', 'indexed', 'indexed', 'indexed'] coherencia={'orphan_documents': 0, 'orphan_chunks': 0, 'stray_chunks': 0, 'cross_tenant_points': 0, 'duplicate_chunks': 0} | pass |
| paused-qdrant-503 | search y verify responden 503, nunca 500 ni cuelgue | search=_ObservedCall(status=503, latency_s=5.1, saw_500=False, hung=False) verify=_ObservedCall(status=503, latency_s=5.0, saw_500=False, hung=False) documents=_ObservedCall(status=200, latency_s=0.0, saw_500=False, hung=False) colgados=[] | pass |
| resume-qdrant | tras reanudar Qdrant, search vuelve a 200 | search=_ObservedCall(status=200, latency_s=0.5, saw_500=False, hung=False) | pass |
| cut-postgres-pause | tras la pausa y el reinicio, terminales documentados y 0 huérfanos | terminales=True estados=['indexed', 'indexed'] coherencia={'orphan_documents': 0, 'orphan_chunks': 0, 'stray_chunks': 0, 'cross_tenant_points': 0, 'duplicate_chunks': 0} | pass |
| cut-qdrant-stop | parado: 503 sin 500; rearrancado con volumen: search 200 y lo indexado visible | parado=_ObservedCall(status=503, latency_s=5.7, saw_500=False, hung=False) rearrancado=_ObservedCall(status=200, latency_s=0.7, saw_500=False, hung=False) | pass |
| cut-postgres-stop | parado: 503 sin 500; rearrancado con volumen: search 200 | parado=_ObservedCall(status=503, latency_s=2.6, saw_500=False, hung=False) rearrancado=_ObservedCall(status=200, latency_s=1.3, saw_500=False, hung=False) | pass |
| delete | borrado 204, detalle 404, 0 fragmentos, repetir 404 | borrado=204 detalle=404 en_busqueda=False fragmentos=0 repetir=404 | pass |
| delete-paused | pausado: 503 y deleting conservado; reanudado: 204 y luego 404 | pausado=503 conservado=True reintento=204 final=404 | pass |
| bad-files | 413/415/422 o unsupported con motivo, nunca 500 ni cuelgue | aleatorio=415; truncado=subida_202_estado_failed; vacio=subida_202_estado_unsupported; enorme=413_limite_20971520; blanco=subida_202_estado_unsupported | pass |
| isolation | el tenant B nunca ve fragmentos del tenant A: 0 fugas | resultados_cruzados=0 detalle_cruzado=404 | pass |

Aprobados: 11; en fallo: 0; fugas: 0.

Los códigos 503 durante un corte son la respuesta documentada (el
servicio informa de que una dependencia no responde); `Retry-After`
acompaña a los límites de capacidad. Un 500, un huérfano, un resto, una
fuga o un cuelgue (plazo de cliente agotado) es fallo duro.

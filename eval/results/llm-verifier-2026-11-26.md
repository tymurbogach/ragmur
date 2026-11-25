# Verificadores LLM L1 y L2 (2026-11-26)

Medida del orquestador contra Ollama de Skynet con el instrumento `llm_verify`
de V05 (prompt congelado SHA-256 `567c70e72e`, temperature 0, seed 7).
Sin filas por par: solo agregados. Costes aparte, los decide el usuario en N04.

## L1 `gemma4:12b` (id `6114515d63c1`) — medido entero

- 3.357/3.357 pares (confirmación → EU → selección), 100 % legible a la primera, 0 inválidas.
- 621 s en total; latencia p50 0,49 s, p95 0,72 s. `max_tokens` 1024, `think` apagado.
- Al medir: 1,5 GB en GPU al 100 %. Filas en `eval/results/phase1/per_query/llm-L1-gemma4/` (fuera de Git).

## L2 `gpt-oss:20b` (id `f38aa0c53da5`) — bloqueado por memoria

- Pesa 13 GB y pide 15 GB libres. Solo había 13,2 GB con el despliegue parado
  y 12,9 GB tras dos esperas de 15 min (regla G4). Ni piloto ni medida.
- El despliegue se paró para el intento y se rearrancó después (regla G3).

# Selección del verificador (reglas congeladas del ciclo V)

Hardware: Skynet RTX 5080 16 GiB, CUDA (Ollama). Base: MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7 @ b5113eb38ab63efdd7f280f8c144ea8b13f978ce.
Cada celda FS/recall lleva n e intervalo de Wilson del FS al 95 %.

## Candidatos NLI (con umbral elegido en selección)

| candidato | umbral | selección | confirmación | global | EU dev | R1 | R2 | R3 | elegible |
|---|---|---|---|---|---|---|---|---|---|
| base | 0.90 | 0.0484/0.5134 (n=1503, Wilson [0.0360, 0.0648]) | 0.0460/0.4972 (n=1621, Wilson [0.0342, 0.0616]) | 0.0472/0.5048 (n=3124, Wilson [0.0383, 0.0580]) | 0.0377/0.4730 (n=233, Wilson [0.0174, 0.0799]) | fail | na | missing | no |

## Candidatos discretos LLM (sin umbral: su veredicto es su etiqueta)

| candidato | selección | confirmación | global | EU dev | R1 | R2 | elegible |
|---|---|---|---|---|---|---|---|
| L1 | 0.0415/0.7307 (n=1503, Wilson [0.0301, 0.0569]) | 0.0361/0.7147 (n=1621, Wilson [0.0259, 0.0503]) | 0.0387/0.7223 (n=3124, Wilson [0.0307, 0.0487]) | 0.0314/1.0000 (n=233, Wilson [0.0135, 0.0715]) | pass | pass | sí |

## Combinaciones AND(base, X): apoyo solo si los dos apoyan

| combinación | umbrales (base; X) | selección | confirmación | EU dev | R1 | R2 | elegible |
|---|---|---|---|---|---|---|---|
| AND(base,L1) | — | 0.0242/0.5118 (n=1503, Wilson [0.0159, 0.0367]) | 0.0164/0.5000 (n=1621, Wilson [0.0100, 0.0269]) | 0.0063/0.5541 (n=233, Wilson [0.0011, 0.0348]) | pass | pass | sí |

## Ganador

AND(base,L1)

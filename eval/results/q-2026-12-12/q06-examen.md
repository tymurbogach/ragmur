# Ciclo Q, paso `exam` (calculado por `training/select_q.py`)

B1 desplegado (0,80116 y `weak` 0,52055). Intervalos de Wilson al 95 %.

| Conjunto | Recall | FS | Apoyadas / no apoyadas |
|---|---|---|---|
| exam_mface | 19,4 % [15,2 %; 24,3 %] | 5,6 % [3,6 %; 8,6 %] | 289 / 337 |
| exam_esxnli_a | 74,4 % [70,0 %; 78,5 %] | 8,7 % [6,9 %; 10,8 %] | 403 / 805 |
| exam_constructed (sintético) | 80,9 % [79,1 %; 82,6 %] | 4,9 % [4,0 %; 5,9 %] | 2000 / 2000 |
| exam_ragquas (sintético) | n/a [n/a; n/a] | 2,8 % [0,5 %; 14,2 %] | 0 / 36 |

- Contexto, b1-fp16: exam_mface: recall 19,4 %, FS 5,6 %, exam_esxnli_a: recall 74,4 %, FS 8,6 %, exam_constructed: recall 80,9 %, FS 4,9 %, exam_ragquas: recall n/a, FS 2,8 %.
- Contexto, mdeberta: exam_mface: recall 61,2 %, FS 45,1 %, exam_esxnli_a: recall 57,8 %, FS 5,0 %, exam_constructed: recall 16,7 %, FS 0,5 %, exam_ragquas: recall n/a, FS 5,6 %.
- Límite: los rellenos de mFACE son de BBC Mundo y pueden apoyar por azar.

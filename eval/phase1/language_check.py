"""T03: precisión del detector de idioma sobre datos públicos con idioma conocido.

Inglés: afirmaciones y documentos de LLM-AggreFact y AttributionBench (pares de
`nli_ext`). Español: premisas e hipótesis de InferES (`nli.json`) y preguntas,
respuestas y contextos de RAGQuAS. Resultado: `eval/results/language-<fecha>.md`.
Es análisis en CPU, sin LLM.
"""

from __future__ import annotations

import collections
import glob
import json
from pathlib import Path

from ragmur.verification.language import detect_language

T03_DATE = "2026-12-05"
PREPARED = Path("eval/.datasets/phase1/prepared")
RAGQUAS = (
    Path.home() / ".local/share/ragmur/external-benchmarks/ragquas/data/test-00000-of-00001.parquet"
)


def tally(texts: list[str]) -> dict[str, float]:
    """Parte de textos detectados como `en`, `es` y `other`."""
    counts = collections.Counter(detect_language(text) for text in texts)
    total = max(1, len(texts))
    return {"n": float(len(texts)), **{k: counts.get(k, 0) / total for k in ("en", "es", "other")}}


def collect() -> dict[str, tuple[str, dict[str, float]]]:
    """Mide cada conjunto; cada entrada lleva el idioma esperado."""
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    english_claims: list[str] = []
    english_docs: list[str] = []
    for name in sorted(glob.glob(str(PREPARED / "nli_ext-*.json"))):
        for row in json.loads(Path(name).read_text(encoding="utf-8")):
            english_claims.append(str(row["claim"]))
            english_docs.append(str(row["document"])[:1500])
    nli = json.loads((PREPARED / "nli.json").read_text(encoding="utf-8"))
    rag = pq.read_table(RAGQUAS).to_pylist()
    return {
        "inglés: afirmaciones (AggreFact, AttributionBench)": ("en", tally(english_claims)),
        "inglés: documentos (primeros 1.500 caracteres)": ("en", tally(english_docs)),
        "español: hipótesis de InferES": ("es", tally([str(r["hypothesis"]) for r in nli])),
        "español: premisas de InferES": ("es", tally([str(r["premise"]) for r in nli])),
        "español: preguntas de RAGQuAS": ("es", tally([str(r["question"]) for r in rag])),
        "español: respuestas de RAGQuAS": ("es", tally([str(r["answer"]) for r in rag])),
        "español: contextos de RAGQuAS": ("es", tally([str(r["context_1"] or "") for r in rag])),
    }


def render(rows: dict[str, tuple[str, dict[str, float]]]) -> str:
    """Informe en español sencillo."""
    lines = [
        f"# T03: detector de idioma ({T03_DATE})",
        "",
        "El servicio elige el verificador según el idioma. El detector cuenta palabras funcionales",
        "(artículos, preposiciones, pronombres) sin modelo ni dependencia nueva. Si duda, devuelve",
        "`other` y se usa el verificador multilingüe. Lo grave es un error de idioma (`en` donde",
        "es `es`, o al revés); `other` solo manda el caso al modelo multilingüe.",
        "",
        "| Conjunto | Esperado | n | en | es | other (duda) |",
        "|---|---|---|---|---|---|",
    ]
    for name, (expected, cell) in rows.items():
        lines.append(
            f"| {name} | {expected} | {int(cell['n'])} | {cell['en']:.4f} | "
            f"{cell['es']:.4f} | {cell['other']:.4f} |"
        )
    wrong = max(cell["es" if expected == "en" else "en"] for expected, cell in rows.values())
    lines += ["", f"Peor error de idioma entre todos los conjuntos: {wrong:.4%}."]
    return "\n".join(lines) + "\n"


def main() -> int:
    """Escribe el informe."""
    rows = collect()
    Path(f"eval/results/language-{T03_DATE}.md").write_text(render(rows), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Revisión humana de fallos: ¿cuántos «fallos» del corrector son respuestas buenas?

Una persona marca cada caso. Ningún LLM pone las etiquetas (regla 2 de ``AGENTS.md``).

    python -m eval.phase1.review build      # página local con 100 fallos en español
    python -m eval.phase1.review score --labels ~/Descargas/ragmur-revision.json

La página vive en ``eval/.datasets/final/review/`` (no entra en Git: lleva texto de MLQA).
Las etiquetas se guardan en el navegador y se descargan como JSON.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Final

from eval.phase1 import final, panel, writer_g

OUT: Final = final.DATA / "review"
PAGE: Final = OUT / "es-fallos.html"
SIZE: Final = 100
MODEL: Final = panel.PRODUCTION
LABELS: Final = {
    "good": "Bien: dice lo mismo con otras palabras",
    "partial": "A medias: le falta o le sobra algo importante",
    "wrong": "Mal: responde otra cosa",
    "unclear": "La pregunta o la respuesta esperada no se entienden",
}


def failures() -> list[dict[str, Any]]:
    """Fallos con el párrafo bueno delante: contestó y el corrector tolerante no acepta."""
    rows = panel.outcomes(MODEL, "es", "sel")
    answers = {row["id"]: row for row in final.read_jsonl(panel.answers_path(MODEL, "es", "sel"))}
    picked = []
    for case in panel.cases("es", "sel"):
        row = rows.get(case["id"])
        if row is None or not (row["answered"] and row["gold_sent"] and not row["lenient"]):
            continue
        text, _ = panel.read_new(answers[case["id"]]["raw"], 5, detect_refusals=False)
        picked.append({**case, "answer": text})
    picked.sort(key=lambda case: writer_g.order_key(case["id"]))
    return picked[:SIZE]


def card(number: int, case: dict[str, Any]) -> str:
    fragments = "".join(
        f"<details><summary>Fragmento {i}</summary><p>{html.escape(chunk['text'])}</p></details>"
        for i, chunk in enumerate(case["chunks"], start=1)
    )
    buttons = "".join(
        f'<label><input type="radio" name="{case["id"]}" value="{key}"> {html.escape(text)}</label>'
        for key, text in LABELS.items()
    )
    golds = " / ".join(html.escape(gold) for gold in case["golds"])
    return (
        f'<section id="c{number}"><h2>{number}. {html.escape(case["question"])}</h2>'
        f"<p><b>Respuesta esperada:</b> {golds}</p>"
        f"<p><b>Respuesta de Ragmur:</b> {html.escape(str(case['answer']))}</p>"
        f"{fragments}<fieldset>{buttons}</fieldset></section>"
    )


SCRIPT: Final = """
const key = "ragmur-revision";
const saved = JSON.parse(localStorage.getItem(key) || "{}");
for (const [id, value] of Object.entries(saved)) {
  const box = document.querySelector(`input[name="${id}"][value="${value}"]`);
  if (box) box.checked = true;
}
const count = () => {
  document.getElementById("done").textContent = Object.keys(saved).length;
};
document.addEventListener("change", (event) => {
  saved[event.target.name] = event.target.value;
  localStorage.setItem(key, JSON.stringify(saved));
  count();
});
document.getElementById("save").addEventListener("click", () => {
  const blob = new Blob([JSON.stringify(saved, null, 1)], {type: "application/json"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "ragmur-revision.json";
  link.click();
});
count();
"""

STYLE: Final = """
body { font: 17px/1.5 system-ui, sans-serif; max-width: 52rem; margin: 2rem auto;
  padding: 0 1rem; }
section { border-top: 1px solid #ccc; padding: 1rem 0; }
h2 { font-size: 1.1rem; }
fieldset { border: 0; display: grid; gap: .3rem; padding: 0; }
details p { background: #f4f4f4; padding: .5rem; }
header { position: sticky; top: 0; background: white; padding: .5rem 0; }
"""


def build() -> None:
    cases = failures()
    body = "".join(card(number, case) for number, case in enumerate(cases, start=1))
    page = (
        '<!DOCTYPE html><html lang="es"><meta charset="utf-8">'
        f"<title>Revisión de fallos</title><style>{STYLE}</style>"
        "<header><b>Revisión de fallos de Ragmur</b>: marcadas "
        f'<span id="done">0</span> de {len(cases)}. '
        '<button id="save">Descargar etiquetas</button></header>'
        "<p>El programa dio estas respuestas por malas, aunque el párrafo con la respuesta "
        "estaba entre los fragmentos. Marca qué te parece cada una. Se guarda solo.</p>"
        f"{body}<script>{SCRIPT}</script></html>"
    )
    OUT.mkdir(parents=True, exist_ok=True)
    PAGE.write_text(page, "utf-8")
    sys.stdout.write(f"{PAGE} ({len(cases)} casos)\n")


def score(labels: Path) -> dict[str, Any]:
    marked: dict[str, str] = json.loads(labels.read_text("utf-8"))
    known = {case["id"] for case in failures()}
    counts = Counter(value for key, value in marked.items() if key in known and value in LABELS)
    total = sum(counts.values())
    out = {
        "marked": total,
        "percent": {key: round(100 * counts[key] / total, 1) if total else None for key in LABELS},
    }
    sys.stdout.write(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.review")
    parser.add_argument("command", choices=["build", "score"])
    parser.add_argument("--labels", type=Path)
    args = parser.parse_args()
    if args.command == "build":
        build()
    elif args.labels is None:
        raise SystemExit("falta --labels")
    else:
        score(args.labels)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Citas de la pantalla: `app.js` se ejecuta en Node con una página mínima simulada."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "deploy" / "ui" / "site" / "app.js"
NODE = shutil.which("node")

HARNESS = """
const fs = require("fs");
const vm = require("vm");
class Node {
  constructor(tag) {
    Object.assign(this, { tag, children: [], dataset: {}, value: "", style: {} });
    this.classList = { add() {}, remove() {} };
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  addEventListener() {}
  setAttribute(name, value) { this[name] = value; }
}
const context = {
  document: {
    documentElement: {},
    createElement: (tag) => new Node(tag),
    getElementById: () => new Node("div"),
    querySelectorAll: () => [],
  },
  fetch: () => new Promise(() => {}),
  localStorage: { getItem: () => null },
  setTimeout, clearTimeout, URLSearchParams,
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), context);
const [text, numbers] = JSON.parse(process.argv[2]);
const sources = new Map(numbers.map((number) => [number, {}]));
const paragraph = context.answerText(text, sources);
const parts = paragraph.children.filter((part) => part !== "");
process.stdout.write(JSON.stringify(
  parts.map((part) => (typeof part === "string" ? part : { button: part.textContent })),
));
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
@pytest.mark.parametrize(
    ("text", "sources", "expected"),
    [
        ("Dato [1].", [1], ["Dato ", {"button": "[1]"}, "."]),
        ("Dato [1, 3].", [1, 3], ["Dato ", {"button": "[1]"}, {"button": "[3]"}, "."]),
        (
            "Dato [2-4]",
            [2, 3, 4],
            ["Dato ", {"button": "[2]"}, {"button": "[3]"}, {"button": "[4]"}],
        ),
        ("Dato [1][2]", [1, 2], ["Dato ", {"button": "[1]"}, {"button": "[2]"}]),
        ("Dato [1, 9]", [1], ["Dato ", {"button": "[1]"}]),
        ("Año [2024] y [9]", [1], ["Año [2024] y [9]"]),
        ("<b>x</b> [1]", [1], ["<b>x</b> ", {"button": "[1]"}]),
    ],
)
def test_every_citation_the_service_reads_becomes_a_button(
    text: str, sources: list[int], expected: list[object]
) -> None:
    assert NODE is not None
    result = subprocess.run(
        [NODE, "-e", HARNESS, str(APP), json.dumps([text, sources])],
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    assert json.loads(result.stdout) == expected

#!/usr/bin/env bash
# Descarga el corpus público de Ragmur: trabajo en España (BOE) y documentación técnica.
# Uso: deploy/corpus/fetch.sh [carpeta]   (por defecto ~/.local/share/ragmur/corpus)
# Fuentes y licencias: docs/corpus.md. Los textos no van a Git.
set -euo pipefail

out="${1:-$HOME/.local/share/ragmur/corpus}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$out/trabajo" "$out/stack"

# --- Trabajo: textos del BOE (reutilización libre citando la fuente) ---
boe() {
  curl -fsSL -m 180 --retry 3 -A "ragmur-corpus" -o "$out/trabajo/$2.pdf" "$1"
}
consolidated="https://www.boe.es/buscar/pdf"
boe "$consolidated/2015/BOE-A-2015-11430-consolidado.pdf" "Estatuto de los Trabajadores (BOE-A-2015-11430)"
boe "$consolidated/2015/BOE-A-2015-11724-consolidado.pdf" "Ley General de la Seguridad Social (BOE-A-2015-11724)"
boe "$consolidated/2021/BOE-A-2021-11472-consolidado.pdf" "Ley 10-2021 de trabajo a distancia (BOE-A-2021-11472)"
boe "$consolidated/1995/BOE-A-1995-24292-consolidado.pdf" "Ley 31-1995 de prevención de riesgos laborales (BOE-A-1995-24292)"
boe "$consolidated/2023/BOE-A-2023-5365-consolidado.pdf" "Ley 3-2023 de Empleo (BOE-A-2023-5365)"
boe "$consolidated/2007/BOE-A-2007-13409-consolidado.pdf" "Ley 20-2007 del Estatuto del trabajo autónomo (BOE-A-2007-13409)"
boe "$consolidated/2007/BOE-A-2007-6115-consolidado.pdf" "Ley Orgánica 3-2007 para la igualdad efectiva de mujeres y hombres (BOE-A-2007-6115)"
boe "$consolidated/2006/BOE-A-2006-20764-consolidado.pdf" "Ley 35-2006 del IRPF (BOE-A-2006-20764)"
boe "$consolidated/2026/BOE-A-2026-3815-consolidado.pdf" "Salario mínimo interprofesional 2026 (BOE-A-2026-3815)"
boe "https://www.boe.es/boe/dias/2026/11/19/pdfs/BOE-A-2026-24189.pdf" \
  "Salario mínimo interprofesional 2027 (BOE-A-2026-24189)"
boe "https://www.boe.es/boe/dias/2025/04/16/pdfs/BOE-A-2025-7766.pdf" \
  "XIX Convenio colectivo estatal de consultoría y tecnologías de la información (BOE-A-2025-7766)"

# --- Stack: documentación oficial, cada repositorio fijado a un commit ---
# sparse <repo> <commit> <patrón>...: baja solo esos ficheros de ese commit.
sparse() {
  local repo="$1" commit="$2" dir="$work/${1##*/}"
  shift 2
  git init -q "$dir"
  git -C "$dir" remote add origin "https://github.com/$repo"
  git -C "$dir" sparse-checkout set --no-cone "$@"
  git -C "$dir" fetch -q --depth 1 --filter=blob:none origin "$commit"
  git -C "$dir" checkout -q FETCH_HEAD
}
# flatten <carpeta> <prefijo> [patrón de exclusión]: copia cada fichero como <prefijo>__ruta__con__barras.
flatten() {
  local base="$1" prefix="$2" skip="${3:-^$}" path name
  while IFS= read -r -d '' path; do
    name="${path#"$base"/}"
    if [[ "$name" =~ $skip ]]; then continue; fi
    cp "$path" "$out/stack/${prefix}__${name//\//__}"
  done < <(find "$base" -type f \( -name '*.md' -o -name '*.txt' \) -print0)
}

sparse fastapi/fastapi 48f3584d8bf2326e26b5ccd4fc26156a49e6937b '/docs/es/docs/'
flatten "$work/fastapi/docs/es/docs" fastapi-es \
  '^(index|translation-banner|_llm-test|help-fastapi|history-design-future|project-generation|management.*|newsletter|external-links)\.md$|^(resources|learn|img|js|css)/'

sparse pydantic/pydantic 779f9c03144d2732b0d7ec792b6a6507525ae098 \
  '/docs/concepts/' '/docs/errors/' '/docs/why.md' '/docs/migration.md'
flatten "$work/pydantic/docs" pydantic

sparse astral-sh/uv d702093e2b3df49a9edb1fdfb708d6fc562e47ff \
  '/docs/getting-started/' '/docs/guides/' '/docs/concepts/' '/docs/pip/'
flatten "$work/uv/docs" uv

sparse docker/docs 093ee5b6fdaa0b986c53d67fcd24ba254d6459cb \
  '/content/manuals/compose/' '/content/reference/compose-file/' '/content/reference/dockerfile.md' \
  '/content/manuals/build/building/' '/content/manuals/engine/storage/'
flatten "$work/docs/content" docker

# Python 3.12 en español (licencia PSF), en texto plano.
curl -fsSL -m 300 --retry 3 -o "$work/python.zip" \
  "https://docs.python.org/es/3.12/archives/python-3.12-docs-text.zip"
unzip -q "$work/python.zip" -d "$work/python"
py="$(find "$work/python" -maxdepth 1 -mindepth 1 -type d | head -1)"
mkdir -p "$work/python-pick"
for page in tutorial/ faq/programming.txt howto/logging.txt howto/logging-cookbook.txt \
  howto/regex.txt howto/sorting.txt howto/annotations.txt howto/enum.txt \
  library/asyncio library/typing.txt library/dataclasses.txt library/pathlib.txt \
  library/logging.txt library/json.txt library/re.txt library/venv.txt library/unittest.txt \
  library/unittest.mock.txt library/functions.txt library/stdtypes.txt library/exceptions.txt \
  library/contextlib.txt library/itertools.txt library/functools.txt library/collections.txt \
  library/enum.txt library/datetime.txt library/subprocess.txt library/argparse.txt \
  library/abc.txt library/uuid.txt library/sqlite3.txt; do
  for path in "$py"/"$page"*; do
    rel="${path#"$py"/}"
    mkdir -p "$work/python-pick/$(dirname "$rel")"
    cp -R "$path" "$work/python-pick/$rel"
  done
done
flatten "$work/python-pick" python-es

# Páginas de navegación sin contenido (índices de sección, avisos de una línea).
find "$out/stack" -type f -size -400c -delete

printf 'trabajo: %s ficheros\nstack: %s ficheros\nen %s\n' \
  "$(find "$out/trabajo" -type f | wc -l)" "$(find "$out/stack" -type f | wc -l)" "$out"

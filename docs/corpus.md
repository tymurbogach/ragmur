# Corpus público de Ragmur

Desde el 2026-12-21, `tymur` guarda solo los datos de Tymur y este corpus ya no está cargado (`DECISIONS.md` §3.97). Este documento queda para recargarlo en un tenant, si hace falta. Son documentos públicos de dos temas: trabajo en España y el stack técnico del proyecto. Los textos no van a Git: se descargan con un script.

## Cargarlo

1. Descarga: `deploy/corpus/fetch.sh` (deja los ficheros en `~/.local/share/ragmur/corpus`).
2. Sube cada carpeta: `uv run python -m deploy.upload_folder ~/.local/share/ragmur/corpus/trabajo`, y lo mismo con `stack`.

`upload_folder` salta los nombres que ya están en Ragmur, espera cuando Ragmur pide calma (429 o 503 con `Retry-After`) y espera al indexado. Va por el mismo túnel que el servidor MCP. Sirve para cualquier carpeta con PDF, DOCX, TXT o MD.

## Fuentes y licencias

### Trabajo en España (11 PDF)

Textos del BOE. El aviso legal del BOE permite reutilizarlos citando la fuente. Las leyes van en su versión consolidada, con las reformas aplicadas.

| Documento | Referencia |
|---|---|
| Estatuto de los Trabajadores | BOE-A-2015-11430 |
| Ley General de la Seguridad Social | BOE-A-2015-11724 |
| Ley 10/2021 de trabajo a distancia | BOE-A-2021-11472 |
| Ley 31/1995 de prevención de riesgos laborales | BOE-A-1995-24292 |
| Ley 3/2023 de Empleo | BOE-A-2023-5365 |
| Ley 20/2007 del Estatuto del trabajo autónomo | BOE-A-2007-13409 |
| Ley Orgánica 3/2007 de igualdad | BOE-A-2007-6115 |
| Ley 35/2006 del IRPF | BOE-A-2006-20764 |
| Salario mínimo interprofesional 2026 | BOE-A-2026-3815 |
| Salario mínimo interprofesional 2027 | BOE-A-2026-24189 |
| XIX Convenio colectivo estatal de consultoría y tecnologías de la información | BOE-A-2025-7766 |

### Stack técnico (357 ficheros)

Documentación oficial, cada repositorio fijado a un commit en `fetch.sh`. En español cuando existe.

| Fuente | Idioma | Qué partes | Licencia |
|---|---|---|---|
| FastAPI (`fastapi/fastapi`, `docs/es`) | español | tutorial, guía avanzada, cómo hacer, despliegue | MIT |
| Python 3.12 (`docs.python.org/es/3.12`) | español | tutorial, FAQ de programación, guías y módulos de uso diario | PSF; los traductores ceden su trabajo a la PSF bajo CC0 (README de `python/python-docs-es`) |
| Pydantic (`pydantic/pydantic`) | inglés | conceptos, errores, migración | MIT |
| uv (`astral-sh/uv`) | inglés | primeros pasos, guías, conceptos, interfaz `pip` | Apache-2.0 |
| Docker (`docker/docs`) | inglés | Compose, referencia de Compose y de Dockerfile, construcción, almacenamiento | Apache-2.0 |

Quedan fuera las páginas de navegación sin contenido (menos de 400 bytes). Qdrant no entra: su repositorio de documentación no declara licencia.

## Límites

- Las leyes cambian. Para actualizar, vuelve a descargar, borra el documento viejo desde la pantalla y sube el nuevo: `upload_folder` no reemplaza por nombre.
- En el examen de Wikipedia, Ragmur acierta el 60 % en español y el 69 % en inglés. En inglés deja pasar más trampas sin aviso: 30 % frente a 22 %. Esas cifras no son de este corpus: aquí no se ha medido.
- La documentación en Markdown trae marcas de su web (bloques `///`, referencias a código que no viene). El texto se entiende, pero algún pasaje sale con ruido.

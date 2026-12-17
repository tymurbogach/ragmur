"use strict";

// Todo texto que viene de documentos o del modelo se pinta con `textContent`:
// un documento puede traer HTML dentro.

const HEADERS = { "X-Ragmur-UI": "1" };
const EXTENSIONS = [".pdf", ".docx", ".txt", ".md"];
const MAX_BYTES = 20 * 1024 * 1024;
const POLL_MS = 4000;
const STATES = {
  pending: "En cola…",
  processing: "Leyéndolo…",
  extracted: "Leyéndolo…",
  indexed: "Listo",
  failed: "No lo he podido leer",
  unsupported: "No tiene texto que leer (¿es un escaneado?)",
  deleting: "Borrándolo…",
};
const BUSY = new Set(["pending", "processing", "extracted", "deleting"]);
const ERRORS = {
  409: "Ese documento todavía se está procesando. Prueba en un momento.",
  413: "Es demasiado grande. El máximo son 20 MB.",
  415: "Ese tipo de archivo no lo sé leer.",
  429: "Demasiadas peticiones seguidas. Espera un minuto.",
  502: "Ragmur no responde. Puede que esté apagado o arrancando.",
  503: "Ragmur está ocupado o arrancando. Prueba en un momento.",
  504: "La IA ha tardado demasiado. Si acaba de arrancar, prueba otra vez.",
};

const $ = (id) => document.getElementById(id);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, { ...options, headers: { ...HEADERS, ...options.headers } });
  } catch {
    throw new Error(ERRORS[502]);
  }
  if (!response.ok) {
    throw new Error(ERRORS[response.status] || `Algo ha fallado (error ${response.status}).`);
  }
  return response.status === 204 ? null : response.json();
}

let pollTimer;

async function listDocuments() {
  const items = [];
  let cursor = null;
  do {
    const query = new URLSearchParams({ limit: "100" });
    if (cursor) query.set("cursor", cursor);
    const page = await api(`/v1/documents?${query}`);
    items.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return items;
}

function renderDocuments(items) {
  $("docs").replaceChildren(...items.map((doc) => {
    const row = el("li");
    row.append(el("span", "name", doc.filename));
    row.append(el("span", `state ${doc.status}`, STATES[doc.status] || doc.status));
    if (!BUSY.has(doc.status)) {
      const remove = el("button", "", "Borrar");
      remove.type = "button";
      remove.setAttribute("aria-label", `Borrar ${doc.filename}`);
      remove.addEventListener("click", () => deleteDocument(doc));
      row.append(remove);
    }
    return row;
  }));
}

async function refresh() {
  clearTimeout(pollTimer);
  try {
    const items = await listDocuments();
    renderDocuments(items);
    if (items.some((doc) => BUSY.has(doc.status))) pollTimer = setTimeout(refresh, POLL_MS);
  } catch (error) {
    $("docs-message").textContent = error.message;
    pollTimer = setTimeout(refresh, POLL_MS * 3);
  }
}

async function deleteDocument(doc) {
  if (!confirm(`¿Borrar «${doc.filename}»? No se puede deshacer.`)) return;
  $("docs-message").textContent = "";
  try {
    await api(`/v1/documents/${doc.id}`, { method: "DELETE" });
  } catch (error) {
    $("docs-message").textContent = error.message;
  }
  refresh();
}

async function upload(files) {
  const problems = [];
  for (const file of files) {
    const name = file.name.toLowerCase();
    if (!EXTENSIONS.some((ext) => name.endsWith(ext))) {
      problems.push(`${file.name}: ${ERRORS[415]}`);
      continue;
    }
    if (file.size > MAX_BYTES) {
      problems.push(`${file.name}: ${ERRORS[413]}`);
      continue;
    }
    $("docs-message").textContent = `Subiendo ${file.name}…`;
    const form = new FormData();
    form.append("file", file);
    try {
      const result = await api("/v1/documents", { method: "POST", body: form });
      if (result.duplicate) problems.push(`${file.name}: ya lo tenías subido.`);
    } catch (error) {
      problems.push(`${file.name}: ${error.message}`);
    }
  }
  $("docs-message").textContent = problems.join("\n");
  refresh();
}

function place(citation) {
  const loc = citation.locator || {};
  if (loc.type === "page") {
    return loc.start === loc.end ? `, página ${loc.start}` : `, páginas ${loc.start} a ${loc.end}`;
  }
  return "";
}

function verdictNotes(data) {
  if (data.verification_status !== "ok" || !data.verification) {
    return [el("p", "note quiet", "Esta respuesta no la he podido comprobar.")];
  }
  const claims = data.verification.claims;
  const groups = [
    ["contradicted", "bad", "Esto contradice lo que pone en tus documentos:"],
    ["unsupported", "bad", "Esto no lo encuentro en tus documentos:"],
    ["weak", "quiet", "De esto no estoy seguro de que lo pongan tus documentos:"],
  ];
  const notes = [];
  for (const [verdict, tone, title] of groups) {
    const found = claims.filter((claim) => claim.verdict === verdict);
    if (!found.length) continue;
    const note = el("div", `note ${tone}`, title);
    const list = el("ul", "claims");
    list.append(...found.map((claim) => el("li", "", claim.text)));
    note.append(list);
    notes.push(note);
  }
  if (!notes.length && claims.length) {
    notes.push(el("p", "note ok", "✓ Verificado: lo que dice está en tus documentos."));
  }
  return notes;
}

function renderAnswer(article, data) {
  if (data.answer === null) {
    article.append(el("p", "answer", data.abstained
      ? "Eso no lo encuentro en tus documentos."
      : "He escrito una respuesta, pero no he podido comprobarla y no te la enseño."));
    return;
  }
  if (data.weak_evidence === true) {
    const warning = el("div", "warning");
    warning.append(el("strong", "", "Ojo, puede que te esté contestando a otra cosa."));
    warning.append(el("span", "", "No he encontrado nada que se parezca mucho a tu pregunta. Mira de dónde lo he sacado."));
    article.append(warning);
  }
  article.append(el("p", "answer", data.answer));
  article.append(...verdictNotes(data));
  if (!data.citations.length) return;
  const sources = el("div", "sources");
  for (const citation of data.citations) {
    const details = el("details");
    details.open = data.citations.length === 1;
    details.append(el("summary", "", `[${citation.number}] ${citation.filename}${place(citation)}`));
    const passage = el("p");
    passage.append(el("mark", "", citation.text));
    details.append(passage);
    sources.append(details);
  }
  article.append(sources);
}

async function ask(event) {
  event.preventDefault();
  const query = $("question").value.trim();
  const button = $("ask").querySelector("button");
  if (!query || button.disabled) return;
  button.disabled = true;
  $("empty").hidden = true;
  const article = el("article");
  article.append(el("h3", "", query));
  const waiting = el("p", "note quiet", "Buscando en tus documentos…");
  article.append(waiting);
  $("answers").prepend(article);
  try {
    const data = await api("/v1/answer", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query }),
    });
    waiting.remove();
    renderAnswer(article, data);
    $("question").value = "";
  } catch (error) {
    waiting.className = "note bad";
    waiting.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

$("ask").addEventListener("submit", ask);
$("question").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("ask").requestSubmit();
  }
});
$("files").addEventListener("change", (event) => {
  upload([...event.target.files]).then(() => { event.target.value = ""; });
});
const drop = $("drop");
drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  drop.classList.remove("over");
  upload([...event.dataTransfer.files]);
});
refresh();

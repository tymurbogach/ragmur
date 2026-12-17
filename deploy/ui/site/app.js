"use strict";

// Todo texto que viene de documentos o del modelo se pinta con `textContent`:
// un documento puede traer HTML dentro.

const HEADERS = { "X-Ragmur-UI": "1" };
const EXTENSIONS = [".pdf", ".docx", ".txt", ".md"];
const MAX_BYTES = 20 * 1024 * 1024;
const POLL_MS = 4000;
const BUSY = new Set(["pending", "processing", "extracted", "deleting"]);
const TEXT = {
  es: {
    documents: "Tus documentos",
    add: "Añadir documentos",
    addHint: "Arrástralos aquí o haz clic. PDF, Word, TXT o Markdown, hasta 20 MB.",
    placeholder: "Pregúntale algo a tus documentos",
    questionLabel: "Tu pregunta",
    ask: "Preguntar",
    empty: "Sube un documento, espera a que ponga «Listo» y hazle una pregunta.",
    otherLanguage: "English",
    states: {
      pending: "En cola…", processing: "Leyéndolo…", extracted: "Leyéndolo…", indexed: "Listo",
      failed: "No lo he podido leer", unsupported: "No tiene texto que leer (¿es un escaneado?)",
      deleting: "Borrándolo…",
    },
    errors: {
      409: "Ese documento todavía se está procesando. Prueba en un momento.",
      413: "Es demasiado grande. El máximo son 20 MB.",
      415: "Ese tipo de archivo no lo sé leer.",
      429: "Demasiadas peticiones seguidas. Espera un minuto.",
      502: "Ragmur no responde. Puede que esté apagado o arrancando.",
      503: "Ragmur está ocupado o arrancando. Prueba en un momento.",
      504: "La IA ha tardado demasiado. Si acaba de arrancar, prueba otra vez.",
    },
    otherError: (status) => `Algo ha fallado (error ${status}).`,
    remove: "Borrar",
    removeLabel: (name) => `Borrar ${name}`,
    confirmRemove: (name) => `¿Borrar «${name}»? No se puede deshacer.`,
    uploading: (name) => `Subiendo ${name}…`,
    duplicate: "ya lo tenías subido.",
    page: (start, end) => (start === end ? `, página ${start}` : `, páginas ${start} a ${end}`),
    unchecked: "Esta respuesta no la he podido comprobar.",
    contradicted: "Esto contradice lo que pone en tus documentos:",
    unsupported: "Esto no lo encuentro en tus documentos:",
    weak: "De esto no estoy seguro de que lo pongan tus documentos:",
    verified: "✓ Verificado: lo que dice está en tus documentos.",
    notFound: "Eso no lo encuentro en tus documentos.",
    withheld: "He escrito una respuesta, pero no he podido comprobarla y no te la enseño.",
    warningTitle: "Ojo, puede que te esté contestando a otra cosa.",
    warningWeak: "No he encontrado nada que se parezca mucho a tu pregunta. Mira de dónde lo he sacado.",
    warningDoubt: "He repasado la respuesta y no veo claro que tus documentos contesten a lo que preguntas. Mira de dónde lo he sacado.",
    searching: "Buscando en tus documentos…",
    took: (seconds) => `Ha tardado ${seconds} s.`,
  },
  en: {
    documents: "Your documents",
    add: "Add documents",
    addHint: "Drop them here or click. PDF, Word, TXT or Markdown, up to 20 MB.",
    placeholder: "Ask your documents something",
    questionLabel: "Your question",
    ask: "Ask",
    empty: "Upload a document, wait until it says “Ready” and ask it a question.",
    otherLanguage: "Español",
    states: {
      pending: "Queued…", processing: "Reading it…", extracted: "Reading it…", indexed: "Ready",
      failed: "I could not read it", unsupported: "It has no text to read (is it a scan?)",
      deleting: "Deleting it…",
    },
    errors: {
      409: "That document is still being processed. Try again in a moment.",
      413: "It is too big. The limit is 20 MB.",
      415: "I cannot read that type of file.",
      429: "Too many requests in a row. Wait a minute.",
      502: "Ragmur is not responding. It may be off or starting up.",
      503: "Ragmur is busy or starting up. Try again in a moment.",
      504: "The AI took too long. If it has just started, try again.",
    },
    otherError: (status) => `Something failed (error ${status}).`,
    remove: "Delete",
    removeLabel: (name) => `Delete ${name}`,
    confirmRemove: (name) => `Delete “${name}”? This cannot be undone.`,
    uploading: (name) => `Uploading ${name}…`,
    duplicate: "you had already uploaded it.",
    page: (start, end) => (start === end ? `, page ${start}` : `, pages ${start} to ${end}`),
    unchecked: "I could not check this answer.",
    contradicted: "This contradicts what your documents say:",
    unsupported: "I cannot find this in your documents:",
    weak: "I am not sure your documents say this:",
    verified: "✓ Verified: what it says is in your documents.",
    notFound: "I cannot find that in your documents.",
    withheld: "I wrote an answer, but I could not check it, so I am not showing it.",
    warningTitle: "Careful, I may be answering a different question.",
    warningWeak: "I did not find anything that looks much like your question. Check where I took this from.",
    warningDoubt: "I reread the answer and I am not sure your documents answer what you asked. Check where I took this from.",
    searching: "Searching your documents…",
    took: (seconds) => `It took ${seconds} s.`,
  },
};

function savedLanguage() {
  try {
    return localStorage.getItem("ragmur-lang");
  } catch {
    return null;
  }
}

let lang = savedLanguage() === "en" ? "en" : "es";
let t = TEXT[lang];
let documents = [];

function applyLanguage() {
  t = TEXT[lang];
  document.documentElement.lang = lang;
  for (const node of document.querySelectorAll("[data-text]")) {
    node.textContent = t[node.dataset.text];
  }
  const question = $("question");
  question.placeholder = t.placeholder;
  question.setAttribute("aria-label", t.questionLabel);
  renderDocuments(documents);
}

function switchLanguage() {
  lang = lang === "es" ? "en" : "es";
  try {
    localStorage.setItem("ragmur-lang", lang);
  } catch {
    // Sin almacenamiento, el idioma vale solo para esta visita.
  }
  applyLanguage();
}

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
    throw new Error(t.errors[502]);
  }
  if (!response.ok) {
    throw new Error(t.errors[response.status] || t.otherError(response.status));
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
  documents = items;
  $("docs").replaceChildren(...items.map((doc) => {
    const row = el("li");
    row.append(el("span", "name", doc.filename));
    row.append(el("span", `state ${doc.status}`, t.states[doc.status] || doc.status));
    if (!BUSY.has(doc.status)) {
      const remove = el("button", "", t.remove);
      remove.type = "button";
      remove.setAttribute("aria-label", t.removeLabel(doc.filename));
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
  if (!confirm(t.confirmRemove(doc.filename))) return;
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
      problems.push(`${file.name}: ${t.errors[415]}`);
      continue;
    }
    if (file.size > MAX_BYTES) {
      problems.push(`${file.name}: ${t.errors[413]}`);
      continue;
    }
    $("docs-message").textContent = t.uploading(file.name);
    const form = new FormData();
    form.append("file", file);
    try {
      const result = await api("/v1/documents", { method: "POST", body: form });
      if (result.duplicate) problems.push(`${file.name}: ${t.duplicate}`);
    } catch (error) {
      problems.push(`${file.name}: ${error.message}`);
    }
  }
  $("docs-message").textContent = problems.join("\n");
  refresh();
}

function place(citation) {
  const loc = citation.locator || {};
  if (loc.type === "page") return t.page(loc.start, loc.end);
  return "";
}

function verdictNotes(data) {
  if (data.verification_status !== "ok" || !data.verification) {
    return [el("p", "note quiet", t.unchecked)];
  }
  const claims = data.verification.claims;
  const groups = [
    ["contradicted", "bad", t.contradicted],
    ["unsupported", "bad", t.unsupported],
    ["weak", "quiet", t.weak],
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
    notes.push(el("p", "note ok", t.verified));
  }
  return notes;
}

function renderAnswer(article, data) {
  if (data.answer === null) {
    article.append(el("p", "answer", data.abstained
      ? t.notFound
      : t.withheld));
    return;
  }
  if (data.weak_evidence === true || data.doubtful === true) {
    const warning = el("div", "warning");
    warning.append(el("strong", "", t.warningTitle));
    warning.append(el("span", "", data.weak_evidence === true ? t.warningWeak : t.warningDoubt));
    article.append(warning);
  }
  article.append(el("p", "answer", data.answer));
  article.append(...verdictNotes(data));
  const total = data.timings_ms && data.timings_ms.total;
  if (typeof total === "number") article.append(el("p", "took", t.took((total / 1000).toFixed(1))));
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
  const waiting = el("p", "note quiet", t.searching);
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

$("language").addEventListener("click", switchLanguage);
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
applyLanguage();
refresh();

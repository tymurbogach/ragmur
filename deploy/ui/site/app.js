"use strict";

// Todo texto que viene de documentos o del modelo se pinta con `textContent`:
// un documento puede traer HTML dentro.

const HEADERS = { "X-Ragmur-UI": "1" };
const EXTENSIONS = [".pdf", ".docx", ".txt", ".md"];
const MAX_BYTES = 20 * 1024 * 1024;
const POLL_MS = 4000;
const PAGE_SIZE = 100;
const MAX_TRIES = 5;
const MAX_WAIT_S = 60;
const REFRESH_EVERY = 10;
const SHOW_FILTER_FROM = 7;
const BUSY = new Set(["pending", "processing", "extracted", "deleting"]);
const TEXT = {
  es: {
    documents: "Tus documentos",
    add: "Añadir documentos",
    addHint: "Arrastra aquí archivos o carpetas, o haz clic. PDF, Word, TXT o Markdown, hasta 20 MB.",
    pickFolder: "o elige una carpeta entera",
    filter: "Buscar por nombre",
    noMatch: "Ningún documento se llama así.",
    count: (n) => (n === 1 ? "1 documento" : `${n} documentos`),
    countFiltered: (shown, n) => `${shown} de ${n}`,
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
    uploading: (done, total, name) => `Subiendo ${done} de ${total}: ${name}…`,
    uploaded: (n) => (n === 1 ? "1 documento subido. Ragmur lo está leyendo." : `${n} documentos subidos. Ragmur los está leyendo.`),
    duplicates: (n) => (n === 1 ? "1 ya lo tenías subido." : `${n} ya los tenías subidos.`),
    skipped: (n) => (n === 1 ? "1 archivo no es PDF, Word, TXT ni Markdown: lo he saltado." : `${n} archivos no son PDF, Word, TXT ni Markdown: los he saltado.`),
    citeLabel: (n) => `Ver la fuente ${n}`,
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
    addHint: "Drop files or folders here, or click. PDF, Word, TXT or Markdown, up to 20 MB.",
    pickFolder: "or pick a whole folder",
    filter: "Search by name",
    noMatch: "No document has that name.",
    count: (n) => (n === 1 ? "1 document" : `${n} documents`),
    countFiltered: (shown, n) => `${shown} of ${n}`,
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
    uploading: (done, total, name) => `Uploading ${done} of ${total}: ${name}…`,
    uploaded: (n) => (n === 1 ? "1 document uploaded. Ragmur is reading it." : `${n} documents uploaded. Ragmur is reading them.`),
    duplicates: (n) => (n === 1 ? "You had already uploaded 1 of them." : `You had already uploaded ${n} of them.`),
    skipped: (n) => (n === 1 ? "1 file is not PDF, Word, TXT or Markdown: I skipped it." : `${n} files are not PDF, Word, TXT or Markdown: I skipped them.`),
    citeLabel: (n) => `Show source ${n}`,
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
  const filter = $("filter");
  filter.placeholder = t.filter;
  filter.setAttribute("aria-label", t.filter);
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

const sleep = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

// Segundos que pide esperar el servidor antes de repetir, o null si no se repite.
// Un 429 (demasiadas peticiones) se repite siempre; un 503 solo si trae Retry-After.
function retryAfter(response) {
  const header = response.headers.get("Retry-After");
  if (response.status !== 429 && !(response.status === 503 && header)) return null;
  const seconds = Number(header);
  return Number.isFinite(seconds) && seconds > 0 ? Math.min(seconds, MAX_WAIT_S) : 5;
}

async function api(path, options = {}) {
  for (let attempt = 1; ; attempt += 1) {
    let response;
    try {
      response = await fetch(path, { ...options, headers: { ...HEADERS, ...options.headers } });
    } catch {
      throw new Error(t.errors[502]);
    }
    const wait = retryAfter(response);
    if (wait !== null && attempt < MAX_TRIES) {
      await sleep(wait * 1000);
      continue;
    }
    if (!response.ok) {
      throw new Error(t.errors[response.status] || t.otherError(response.status));
    }
    return response.status === 204 ? null : response.json();
  }
}

let pollTimer;
let listPages = 1;

async function listDocuments() {
  const items = [];
  let cursor = null;
  listPages = 0;
  do {
    const query = new URLSearchParams({ limit: String(PAGE_SIZE) });
    if (cursor) query.set("cursor", cursor);
    const page = await api(`/v1/documents?${query}`);
    listPages += 1;
    items.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return items;
}

// Lo que aún se lee va arriba, luego lo que falló y al final lo listo.
// Dentro de cada grupo, lo más nuevo primero: lo que acabas de subir se ve sin buscarlo.
function rank(doc) {
  if (BUSY.has(doc.status)) return 0;
  return doc.status === "indexed" ? 2 : 1;
}

function byRankThenNewest(a, b) {
  return rank(a) - rank(b) || String(b.created_at).localeCompare(String(a.created_at));
}

// Sin mayúsculas ni tildes: «nomina» encuentra «Nómina».
const fold = (text) => text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

function renderDocuments(items) {
  documents = [...items].sort(byRankThenNewest);
  const filter = $("filter");
  filter.hidden = documents.length < SHOW_FILTER_FROM;
  const wanted = filter.hidden ? "" : fold(filter.value.trim());
  const shown = wanted ? documents.filter((doc) => fold(doc.filename).includes(wanted)) : documents;
  $("docs-count").textContent = !documents.length ? ""
    : wanted ? t.countFiltered(shown.length, documents.length) : t.count(documents.length);
  $("docs-none").hidden = !wanted || shown.length > 0;
  $("docs").replaceChildren(...shown.map((doc) => {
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
    // Cada vuelta gasta una petición por cada 100 documentos, y el límite es por minuto:
    // con muchos documentos se pregunta más despacio.
    if (items.some((doc) => BUSY.has(doc.status))) pollTimer = setTimeout(refresh, POLL_MS * listPages);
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

const readable = (file) => EXTENSIONS.some((ext) => file.name.toLowerCase().endsWith(ext));

// `files` viene de un clic, de arrastrar o de una carpeta. En una carpeta es normal que
// haya fotos u otros archivos: se cuentan juntos en vez de listarlos uno a uno.
async function upload(files) {
  const hidden = (file) => file.name.startsWith(".");
  const wanted = files.filter((file) => !hidden(file));
  const accepted = wanted.filter(readable);
  const problems = [];
  const skipped = wanted.length - accepted.length;
  let uploaded = 0;
  let duplicates = 0;
  const sendable = accepted.filter((file) => {
    if (file.size <= MAX_BYTES) return true;
    problems.push(`${file.name}: ${t.errors[413]}`);
    return false;
  });
  for (const [index, file] of sendable.entries()) {
    $("docs-message").textContent = t.uploading(index + 1, sendable.length, file.name);
    const form = new FormData();
    form.append("file", file);
    try {
      const result = await api("/v1/documents", { method: "POST", body: form });
      if (result.duplicate) duplicates += 1;
      else uploaded += 1;
    } catch (error) {
      problems.push(`${file.name}: ${error.message}`);
    }
    if ((index + 1) % REFRESH_EVERY === 0) refresh();
  }
  const summary = [];
  if (uploaded) summary.push(t.uploaded(uploaded));
  if (duplicates) summary.push(t.duplicates(duplicates));
  if (skipped) summary.push(t.skipped(skipped));
  $("docs-message").textContent = [...summary, ...problems].join("\n");
  refresh();
}

// Una carpeta arrastrada llega como «entrada»: se recorre entera, subcarpetas incluidas.
function entryFiles(entry) {
  if (entry.isFile) return new Promise((resolve, reject) => { entry.file((file) => resolve([file]), reject); });
  if (!entry.isDirectory) return Promise.resolve([]);
  const reader = entry.createReader();
  const readBatch = () => new Promise((resolve, reject) => { reader.readEntries(resolve, reject); });
  return (async () => {
    const children = [];
    for (let batch = await readBatch(); batch.length; batch = await readBatch()) children.push(...batch);
    return (await Promise.all(children.map(entryFiles))).flat();
  })();
}

async function droppedFiles(transfer) {
  // Las entradas se piden antes de esperar nada: después el navegador las vacía.
  const entries = [...transfer.items]
    .map((item) => (item.webkitGetAsEntry ? item.webkitGetAsEntry() : null));
  if (entries.some((entry) => entry === null)) return [...transfer.files];
  return (await Promise.all(entries.map(entryFiles))).flat();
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
  const sources = sourceList(data.citations);
  article.append(answerText(data.answer, sources));
  article.append(...verdictNotes(data));
  const total = data.timings_ms && data.timings_ms.total;
  if (typeof total === "number") article.append(el("p", "took", t.took((total / 1000).toFixed(1))));
  if (!sources.size) return;
  const box = el("div", "sources");
  box.append(...sources.values());
  article.append(box);
}

// Una caja plegable por fuente, ordenadas por su número.
function sourceList(citations) {
  const sorted = [...citations].sort((a, b) => a.number - b.number);
  return new Map(sorted.map((citation) => {
    const details = el("details");
    details.open = sorted.length === 1;
    details.append(el("summary", "", `[${citation.number}] ${citation.filename}${place(citation)}`));
    const passage = el("p");
    passage.append(el("mark", "", citation.text));
    details.append(passage);
    return [citation.number, details];
  }));
}

// La misma gramática de citas que lee `answer`: [1], [1, 2] y [3-4].
const CITATION = /\[(\d{1,3}(?:\s*[,\u2013-]\s*\d{1,3})*)\]/g;

function citedNumbers(group) {
  return group.split(",").flatMap((part) => {
    const ends = part.split(/[\u2013-]/).map(Number);
    const low = ends[0];
    const high = ends[ends.length - 1];
    if (low >= high) return [...new Set(ends)];
    return Array.from({ length: high - low + 1 }, (_, index) => low + index);
  });
}

// Cada número citado es un botón que abre su fuente. El texto se mete con
// `textContent`, nunca como HTML.
function answerText(text, sources) {
  const paragraph = el("p", "answer");
  let last = 0;
  for (const match of text.matchAll(CITATION)) {
    const numbers = citedNumbers(match[1]).filter((number) => sources.has(number));
    if (!numbers.length) continue;
    paragraph.append(text.slice(last, match.index));
    for (const number of numbers) {
      const cite = el("button", "cite", `[${number}]`);
      cite.type = "button";
      cite.setAttribute("aria-label", t.citeLabel(number));
      cite.addEventListener("click", () => showSource(sources.get(number)));
      paragraph.append(cite);
    }
    last = match.index + match[0].length;
  }
  paragraph.append(text.slice(last));
  return paragraph;
}

function showSource(details) {
  for (const other of document.querySelectorAll("details.picked")) other.classList.remove("picked");
  details.open = true;
  details.classList.add("picked");
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  details.scrollIntoView({ block: "nearest", behavior: calm ? "auto" : "smooth" });
  details.querySelector("summary").focus({ preventScroll: true });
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
for (const id of ["files", "folder"]) {
  $(id).addEventListener("change", (event) => {
    upload([...event.target.files]).then(() => { event.target.value = ""; });
  });
}
$("filter").addEventListener("input", () => renderDocuments(documents));
const drop = $("drop");
drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  drop.classList.remove("over");
  droppedFiles(event.dataTransfer).then(upload);
});
applyLanguage();
refresh();

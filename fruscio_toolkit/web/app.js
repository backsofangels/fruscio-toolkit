"use strict";
const MAX_FILES = 50;
const EXT = { epub: [".epub"], cbz: [".cbz", ".cbr"], convert: [".epub"], check: [".epub"] };
const GO = { epub: "Fix books", cbz: "Shrink comics", convert: "Convert to CBZ", check: "Check books" };
// What the resting page calls things, per job. The heading and the empty card follow the job.
const WORDS = { epub: ["Books", "book", "Problems found", "Contents entries"], cbz: ["Comics", "comic", "Size", "Pages"], convert: ["Comics", "comic", "Size", "Pages"], check: ["Books", "book", "Problems found", "Contents entries"] };
const STAMPS = { done: "Done", warn: "Done with warnings", failed: "Failed", stopped: "Stopped" };
const LEVELS = ["has errors", "valid", "real contents", "real contents and paragraphs"];
const ROW = "application/x-fruscio-row";

const $ = (id) => document.getElementById(id);
const state = { job: "epub", files: [], busy: false, run: null, timer: null, stamped: new Set(), cards: [], uploading: Promise.resolve(), stopped: false, focus: null };

function size(n) { return n >= 1e6 ? (n / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1e3)) + " KB"; }
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v; else if (k === "text") e.textContent = v; else e.setAttribute(k, v);
  }
  for (const kid of kids) if (kid) e.append(kid);
  return e;
}
function say(msg) { $("status").textContent = msg; }
function showError(msg) { const e = $("add-error"); e.textContent = msg; e.hidden = !msg; }
const post = (path, body) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

// ---- the file list: every file is uploaded as soon as it is added, one at a time

function itemStatus(f) { return f.error ? `Failed: ${f.error}` : f.progress != null ? `Uploading, ${f.progress}%` : size(f.file.size); }

function estimateText(f) {
  const e = f.estimate, n = e && e.over && e.over[$("options").elements.device.value];
  if (n == null) return "";
  const t = `${n} of ${e.pages} pages are larger than this screen.`;
  return n && e.after < e.before ? `${t} Estimated result: about ${size(e.after)}, from ${size(e.before)}.` : t;
}

// Asks the server what this comic would become on the chosen screen: the pages over it, a size measured on a few
// really resized pages, and one of those pages to look at. Asked again when the screen or WebP changes.
async function loadEstimate(item) {
  const o = $("options").elements, q = `device=${o.device.value}&webp=${o.webp.checked ? 1 : 0}`;
  if (item.estKey === q) return;
  item.estKey = q;
  try {
    const e = await (await fetch(`api/estimate/${item.id}?${q}`)).json();
    const img = e.over && e.over[o.device.value] ? await fetch(`api/sample/${item.id}?${q}`) : null;
    if (item.estKey !== q || item.gone) return;  // the choice moved on meanwhile
    item.estimate = e;
    if (item.thumb) URL.revokeObjectURL(item.thumb);
    item.thumb = img && img.ok ? URL.createObjectURL(await img.blob()) : null;
  } catch { item.estKey = ""; }
  renderFiles();
}

function renderFiles() {
  const last = state.files.length - 1;
  $("files").replaceChildren(...state.files.map((f, i) => {
    const li = el("li", { class: f.error ? "bad" : "" });
    f.statusEl = el("span", { class: f.error ? "fail" : f.progress != null ? "up" : "size", text: itemStatus(f) });
    f.barEl = f.progress != null && !f.error ? el("span", { class: "bar", "aria-hidden": "true" }, el("i", { style: `width:${f.progress}%` })) : null;
    const est = estimateText(f);
    li.append(el("span", { class: "name", text: f.file.name, title: f.file.name }),
      el("span", { class: "meta" }, f.statusEl, est ? el("span", { class: "estimate", text: est }) : null));
    if (f.thumb) li.append(el("img", { class: "thumb", src: f.thumb, alt: "A page as it will be saved" }));
    if (f.barEl) li.append(f.barEl);  // append(null) would write the word "null"
    if (!state.busy) {
      const btn = (cls, text, fn, disabled, label = text) => {
        const b = el("button", { type: "button", class: cls, text, "aria-label": `${label} ${f.file.name}` });
        b.disabled = !!disabled; b.onclick = () => { state.focus = { f, cls }; fn(); };
        return b;
      };
      li.append(el("span", { class: "row-actions" },
        btn("mv", "Up", () => move(i, i - 1), i === 0, "Move up"), btn("mv", "Down", () => move(i, i + 1), i === last, "Move down"),
        btn("rm", "Remove", () => remove(f))));
      li.draggable = true;
      li.ondragstart = (e) => { e.dataTransfer.setData(ROW, String(i)); e.dataTransfer.effectAllowed = "move"; };
      li.ondragover = (e) => { if (e.dataTransfer.types.includes(ROW)) { e.preventDefault(); li.classList.add("over"); } };
      li.ondragleave = () => li.classList.remove("over");
      li.ondrop = (e) => { const from = e.dataTransfer.getData(ROW); li.classList.remove("over"); if (from !== "") { e.preventDefault(); move(+from, i); } };
    }
    f.li = li;
    return li;
  }));
  if (state.focus) {  // keep the keyboard where it was after a move or a removal
    const { f, cls } = state.focus; state.focus = null;
    const li = f.li && f.li.isConnected ? f.li : $("files").firstElementChild;
    const b = li && (li.querySelector(`button.${cls}:not(:disabled)`) || li.querySelector("button:not(:disabled)"));
    if (b) b.focus();
  }
  const c = $("count");
  c.hidden = !state.files.length;
  c.textContent = `${state.files.length} of ${MAX_FILES} files`;
  $("go").disabled = state.busy || !state.files.length;
  $("pick").disabled = state.busy;
  $("empty").hidden = state.files.length > 0 || !!state.run;
}

function move(from, to) {
  if (to < 0 || to >= state.files.length || from === to) return;
  state.files.splice(to, 0, ...state.files.splice(from, 1));
  renderFiles();
}

// Takes a file out of the list, stops its upload and deletes the copy the server holds.
function discard(f) {
  f.gone = true;
  if (f.thumb) URL.revokeObjectURL(f.thumb);
  if (f.xhr) f.xhr.abort();
  if (f.id) post("api/remove", { id: f.id });
}
function remove(f) {
  const i = state.files.indexOf(f);
  discard(f); state.files.splice(i, 1);
  state.focus = { f: state.files[Math.min(i, state.files.length - 1)], cls: "rm" };
  renderFiles();
}

function hasFiles(e) { return [...e.dataTransfer.types].includes("Files"); }

function addFiles(list) {
  showError("");
  for (const file of list) {
    if (!EXT[state.job].some((x) => file.name.toLowerCase().endsWith(x))) { showError(`This job takes ${EXT[state.job].join(" or ")} files only.`); continue; }
    if (state.files.length >= MAX_FILES) { showError(`You can add up to ${MAX_FILES} files at a time.`); break; }
    const item = { file, id: null, progress: 0, error: "", xhr: null, estimate: null, gone: false };
    state.files.push(item);
    state.uploading = state.uploading.then(() => (item.gone ? null : uploadItem(item)));
  }
  renderFiles();
}

async function uploadItem(item) {
  try {
    item.id = await send(item);
    if (item.gone) { post("api/remove", { id: item.id }); return; }
    if (state.job === "cbz") await loadEstimate(item);  // no estimate is not an error: the run still works
  } catch (err) { if (!item.gone) item.error = err.message; }
  item.progress = null; item.xhr = null;
  renderFiles();
}

function send(item) {
  return new Promise((resolve, reject) => {
    const xhr = item.xhr = new XMLHttpRequest();
    xhr.open("PUT", "api/upload");
    xhr.setRequestHeader("X-Name", encodeURIComponent(item.file.name));
    xhr.upload.onprogress = (e) => {  // only the text changes: the list is not rebuilt, so focus and drags survive
      if (e.lengthComputable) { item.progress = Math.round((e.loaded / e.total) * 100); if (item.statusEl) { item.statusEl.className = "up"; item.statusEl.textContent = itemStatus(item); }
        if (item.barEl) item.barEl.firstChild.style.width = `${item.progress}%`; }
    };
    xhr.onload = () => xhr.status === 200 ? resolve(JSON.parse(xhr.responseText).id) : reject(new Error(JSON.parse(xhr.responseText || "{}").error || "Upload failed."));
    xhr.onerror = () => reject(new Error("Could not reach the page's server. Is it still running?"));
    xhr.onabort = () => reject(new Error("Upload stopped."));
    xhr.send(item.file);
  });
}

function setJob(job) {
  state.files.forEach(discard); state.files = [];
  if (state.run && !state.busy) post("api/clear", { run: state.run });  // the results leave the page, so they leave the disk too
  state.job = job; state.run = null; state.cards = []; clearInterval(state.timer);
  document.querySelectorAll("fieldset[data-job]").forEach((f) => (f.hidden = f.dataset.job !== job));
  $("go").textContent = GO[job]; $("picker").accept = EXT[job].join(",");
  const [title, noun, row1, row2] = WORDS[job];
  $("intake-title").textContent = title; $("ghost-name").textContent = `${noun[0].toUpperCase()}${noun.slice(1)} name`;
  $("ghost-slot").textContent = `No ${noun} yet. Pick one to start.`; $("ghost-row1").textContent = row1; $("ghost-row2").textContent = row2;
  $("results").replaceChildren(); $("all").hidden = true; $("clear-box").hidden = true; showError("");
  renderFiles();
}

function options() {
  const form = new FormData($("options")), o = {};
  for (const [k, v] of form.entries()) o[k] = v === "on" ? true : v;
  return o;
}

async function start(e) {
  e.preventDefault();
  if (state.busy || !state.files.length) return;
  if (state.files.some((f) => f.error)) { showError("Remove the files that failed, then start again."); return; }
  state.busy = true; state.stopped = false; state.run = null; state.cards = []; state.stamped.clear(); showError("");
  $("stop").hidden = false; $("results").replaceChildren(); $("all").hidden = true; $("clear-box").hidden = true; renderFiles();
  try {
    await state.uploading;  // files still going up finish first
    if (state.stopped) { state.files.forEach(discard); state.files = []; throw new Error("Stopped before the run started. The files were removed."); }
    const ids = state.files.map((f) => f.id);
    if (ids.some((id) => !id) || state.files.some((f) => f.error)) throw new Error("A file did not upload. Remove it and try again.");
    const r = await post("api/run", { job: state.job, files: ids, options: options() });
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || "Could not start.");
    state.run = body.id; state.files = []; renderFiles();  // uploaded and running: the list starts empty for the next run
    poll();
  } catch (err) { showError(err.message); finish(); }
}

async function poll() {
  clearInterval(state.timer);
  const tick = async () => {
    try {
      const r = await (await fetch(`api/run/${state.run}`)).json();
      renderRun(r);
      if (r.finished) { clearInterval(state.timer); finish(r); }
    } catch { showError("Lost contact with the server."); clearInterval(state.timer); finish(); }
  };
  state.timer = setInterval(tick, 700); tick();
}

function finish(r) {
  state.busy = false; $("stop").hidden = true;
  if (r) {
    for (const f of r.files) {  // a book that Stop ended is back in the list, as uploaded, ready for another run
      if (f.state !== "stopped" || !f.upload || state.files.length >= MAX_FILES) continue;
      const item = { file: { name: f.name, size: f.size }, id: f.upload, progress: null, error: "", xhr: null, estimate: null, gone: false };
      state.files.push(item);
      if (state.job === "cbz") loadEstimate(item);
    }
    const n = r.files.length, ok = r.files.filter((f) => f.state === "done" || f.state === "warn").length;
    say(`${ok} of ${n} finished.`);
    if (state.job !== "check" && r.files.some((f) => f.output) && n > 1) { $("all").hidden = false; $("all-link").href = `files/${r.id}/all.zip`; }
    $("clear-box").hidden = false;
  }
  renderFiles();
}

async function clearResults() {
  if (!state.run || state.busy) return;
  const r = await post("api/clear", { run: state.run, keep: state.files.map((f) => f.id).filter(Boolean) });
  if (!r.ok) { showError((await r.json()).error || "Could not clear."); return; }
  state.run = null; state.cards = []; state.stamped.clear();
  $("results").replaceChildren(); $("all").hidden = true; $("clear-box").hidden = true; showError("");
  say("Results cleared.");
  renderFiles();
}

// ---- the repair cards

function stepTime(s) { return s.seconds != null ? `${s.seconds.toFixed(1)} s` : s.state === "running" ? "now" : ""; }

function compareBody(run, i, data) {
  const side = (title, s, which) => el("section", { class: "side" }, el("h4", { text: title }),
    s.cover ? el("img", { class: "cover", src: `files/${run.id}/${i}/cover/${which}`, alt: `${title}: cover` }) : el("p", { class: "help flat", text: "No cover." }),
    el("p", { class: "help flat", text: `${s.count} contents entries` }),
    s.toc.length ? el("ol", { class: "toc" }, ...s.toc.map((t) => el("li", { text: t }))) : null,
    s.count > s.toc.length ? el("p", { class: "help flat", text: `and ${s.count - s.toc.length} more` }) : null);
  return el("div", { class: "sides" }, side("Before", data.before, "before"), side("After", data.after, "after"));
}

function compareFor(run, i) {
  const d = el("details", { class: "compare" }, el("summary", { text: "Compare cover and contents" }));
  d.addEventListener("toggle", async () => {
    if (!d.open || d.dataset.loaded) return;
    d.dataset.loaded = "1";
    try {
      const r = await fetch(`api/preview/${run.id}/${i}`);
      if (!r.ok) throw new Error();
      d.append(compareBody(run, i, await r.json()));
    } catch { d.append(el("p", { class: "fail", text: "Could not read the books to compare." })); }
  });
  return d;
}

function cardFor(run, f, i) {
  const card = el("article", { class: "repair" });
  const done = !["queued", "running"].includes(f.state);
  card.append(el("header", { class: "repair-head" }, el("h3", { class: "repair-name", text: f.name }),
    el("span", { class: "repair-time", text: f.seconds != null ? `${f.seconds} s` : f.state === "queued" ? "Waiting" : "Working" })));

  if (f.before && f.after && f.before.problems != null) {
    const row = (label, a, b, lowerIsBetter) => el("tr", {}, el("th", { scope: "row", text: label }), el("td", { text: a ?? "none" }),
      el("td", { class: a === b ? "" : lowerIsBetter && b > a ? "worse" : "better", text: b ?? "none" }));
    card.append(el("table", { class: "condition" }, el("thead", {}, el("tr", {}, el("th", { text: "Condition" }), el("th", { text: "Before" }), el("th", { text: "After" }))),
      el("tbody", {}, row("Problems found", f.before.problems, f.after.problems, true), row("Contents entries", f.before.contents, f.after.contents))));
  } else if (f.before && f.after) {
    card.append(el("table", { class: "condition" }, el("thead", {}, el("tr", {}, el("th", { text: "Condition" }), el("th", { text: "Before" }), el("th", { text: "After" }))),
      el("tbody", {}, el("tr", {}, el("th", { scope: "row", text: "Size" }), el("td", { text: `${f.before.size} MB` }), el("td", { class: f.after.size > f.before.size ? "worse" : "better", text: `${f.after.size} MB` })),
        el("tr", {}, el("th", { scope: "row", text: "Pages" }), el("td", { text: f.before.pages }), el("td", { text: f.after.resized != null ? `${f.after.resized} resized` : `${f.after.pages} pages` })))));
  }

  if (f.audit) {
    const a = f.audit;
    card.append(el("p", { class: "audit-line", text: `Level ${a.level}: ${LEVELS[a.level] || "cannot be read"}` }),
      el("p", { class: "audit-line", text: `${a.contents} contents entries, ${a.headings} headings, ${a.spine} files, markup ${a.quality}` }));
    if (a.errors) card.append(el("p", { class: "fail", text: a.errors }));
    if (i === 0) card.append(el("p", { class: "legend", text: "0 has errors, 1 valid, 2 real contents, 3 real paragraphs too." }));
  }

  if (f.steps.length) card.append(el("ol", { class: "steps" }, ...f.steps.map((s) => el("li", { class: s.state },
    el("span", { class: "mark", "aria-hidden": "true" }), el("span", { text: s.label }), el("span", { class: "time", text: stepTime(s) }),
    s.note ? el("span", { class: "note", text: s.note }) : null))));

  if (f.notes && f.notes.length) card.append(el("ul", { class: "notes" }, ...f.notes.map((n) => el("li", { text: n }))));
  if (f.error) card.append(el("p", { class: "fail", text: f.error }));
  if (done && f.output && run.job === "epub") card.append(compareFor(run, i));

  if (done) {
    const key = `${run.id}-${i}`, fresh = !state.stamped.has(key); state.stamped.add(key);
    const links = el("div", { class: "links" });
    if (f.output) links.append(el("a", { class: "primary", href: `files/${run.id}/${i}`, text: `Download ${f.output}` }));
    if (f.report) links.append(el("a", { href: `files/${run.id}/${i}/report`, text: "Download the report" }));
    card.append(el("footer", { class: "repair-foot" }, links,
      el("span", { class: `stamp${fresh ? " pop" : ""}`, text: STAMPS[f.state] })));
    if (f.output) card.append(el("p", { class: "legend", text: "Your original file was not touched." }));
    else if (f.state === "stopped") card.append(el("p", { class: "legend", text: "Nothing was written. The file is back in the list, as you added it." }));
  }
  return card;
}

function renderRun(run) {
  $("empty").hidden = true;
  const box = $("results");  // a card is rebuilt only when its data changed, so focus, hover and animations survive the polling
  run.files.forEach((f, i) => {
    const json = JSON.stringify(f), old = state.cards[i];
    if (old && old.json === json) return;
    const card = cardFor(run, f, i);
    old ? old.el.replaceWith(card) : box.append(card);
    state.cards[i] = { json, el: card };
  });
}

// ---- wiring

$("pick").onclick = () => $("picker").click();
$("picker").onchange = (e) => { addFiles(e.target.files); e.target.value = ""; };
const drop = $("drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { if (hasFiles(e)) { e.preventDefault(); drop.classList.add("over"); } }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { drop.classList.remove("over"); if (hasFiles(e)) e.preventDefault(); }));
drop.addEventListener("drop", (e) => { if (!state.busy && hasFiles(e)) addFiles(e.dataTransfer.files); });
// A file dropped beside the target would make the browser open it and leave the page.
["dragover", "drop"].forEach((t) => window.addEventListener(t, (e) => { if (hasFiles(e)) e.preventDefault(); }));
$("options").addEventListener("submit", start);
$("stop").onclick = () => {
  if (state.run) post(`api/run/${state.run}/stop`, {});
  else { state.stopped = true; state.files.forEach((f) => f.xhr && f.xhr.abort()); }
  $("stop").hidden = true;
};
$("clear").onclick = clearResults;
$("online").onchange = (e) => { const r = $("online-replace"); r.disabled = !e.target.checked; if (!e.target.checked) r.checked = false; };
document.querySelectorAll("input[name=job]").forEach((r) => r.addEventListener("change", (e) => { if (!state.busy) { setJob(e.target.value); saveOptions(); } else e.target.form.elements.job.value = state.job; }));

// The options and the last job are kept in this browser. The online lookup is never kept: it sends data to
// another service, so it starts off every time. localStorage can be blocked, so every access is guarded.
const KEY = "fruscio.options", NOT_KEPT = ["online", "online_replace"];
function saveOptions() {
  try {
    const o = {};
    for (const el of $("options").elements) if (el.name && !NOT_KEPT.includes(el.name)) o[el.name] = el.type === "checkbox" ? el.checked : el.value;
    localStorage.setItem(KEY, JSON.stringify({ job: state.job, o }));
  } catch { /* nothing to keep it in: the page still works */ }
}
function restoreOptions() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(KEY) || "null"); } catch { /* corrupt: start from the defaults */ }
  if (saved && typeof saved === "object") {
    for (const [k, v] of Object.entries(saved.o || {})) {
      const el = $("options").elements.namedItem(k);
      if (!el || NOT_KEPT.includes(k)) continue;
      if (el.type === "checkbox") el.checked = v === true;
      else if (el.tagName !== "SELECT" || [...el.options].some((o) => o.value === v)) el.value = v;  // a stale choice is ignored
    }
  }
  const job = saved && Object.hasOwn(EXT, saved.job) ? saved.job : "epub";
  document.querySelector(`input[name=job][value=${job}]`).checked = true;
  setJob(job);  // always: it also sets the button, the file type and the empty card
}
$("options").addEventListener("change", () => {
  saveOptions(); renderFiles();
  if (state.job === "cbz") state.files.forEach((f) => f.id && loadEstimate(f));
});
restoreOptions();

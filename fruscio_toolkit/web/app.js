"use strict";
const MAX_FILES = 50;
const EXT = { epub: ".epub", cbz: ".cbz", check: ".epub" };
const GO = { epub: "Fix books", cbz: "Shrink comics", check: "Check books" };
// What the resting page calls things, per job. The heading and the empty card follow the job.
const WORDS = { epub: ["Books", "book", "Problems found", "Contents entries"], cbz: ["Comics", "comic", "Size", "Pages"], check: ["Books", "book", "Problems found", "Contents entries"] };
const STAMPS = { done: "Done", warn: "Done with warnings", failed: "Failed", stopped: "Stopped" };
const LEVELS = ["has errors", "valid", "real contents", "real contents and paragraphs"];

const $ = (id) => document.getElementById(id);
const state = { job: "epub", files: [], busy: false, run: null, timer: null, stamped: new Set(), cards: [] };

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

function renderFiles() {
  const ul = $("files");
  ul.replaceChildren(...state.files.map((f, i) => el("li", {},
    el("span", { class: "name", text: f.file.name }),
    f.progress != null ? el("span", { class: "up", text: `Uploading, ${f.progress}%` }) : el("span", { class: "size", text: size(f.file.size) }),
    state.busy ? null : (() => { const b = el("button", { type: "button", class: "rm", text: "Remove", "aria-label": `Remove ${f.file.name}` }); b.onclick = () => { state.files.splice(i, 1); renderFiles(); }; return b; })())));
  const c = $("count");
  c.hidden = !state.files.length;
  c.textContent = `${state.files.length} of ${MAX_FILES} files`;
  $("go").disabled = state.busy || !state.files.length;
  $("pick").disabled = state.busy;
  $("empty").hidden = state.files.length > 0 || !!state.run;
}

function addFiles(list) {
  showError("");
  for (const file of list) {
    if (!file.name.toLowerCase().endsWith(EXT[state.job])) { showError(`This job takes ${EXT[state.job]} files only.`); continue; }
    if (state.files.length >= MAX_FILES) { showError(`You can add up to ${MAX_FILES} files at a time.`); break; }
    state.files.push({ file });
  }
  renderFiles();
}

function setJob(job) {
  state.job = job; state.files = []; state.run = null; state.cards = []; clearInterval(state.timer);
  document.querySelectorAll("fieldset[data-job]").forEach((f) => (f.hidden = f.dataset.job !== job));
  $("go").textContent = GO[job]; $("picker").accept = EXT[job];
  const [title, noun, row1, row2] = WORDS[job];
  $("intake-title").textContent = title; $("ghost-name").textContent = `${noun[0].toUpperCase()}${noun.slice(1)} name`;
  $("ghost-slot").textContent = `No ${noun} yet. Pick one to start.`; $("ghost-row1").textContent = row1; $("ghost-row2").textContent = row2;
  $("results").replaceChildren(); $("all").hidden = true; showError("");
  renderFiles();
}

function upload(item) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", "api/upload");
    xhr.setRequestHeader("X-Name", encodeURIComponent(item.file.name));
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) { item.progress = Math.round((e.loaded / e.total) * 100); renderFiles(); } };
    xhr.onload = () => { item.progress = null; renderFiles(); xhr.status === 200 ? resolve(JSON.parse(xhr.responseText).id) : reject(new Error(JSON.parse(xhr.responseText || "{}").error || "Upload failed.")); };
    xhr.onerror = () => reject(new Error("Could not reach the page's server. Is it still running?"));
    xhr.send(item.file);
  });
}

function options() {
  const form = new FormData($("options")), o = {};
  for (const [k, v] of form.entries()) o[k] = v === "on" ? true : v;
  return o;
}

async function start(e) {
  e.preventDefault();
  if (state.busy || !state.files.length) return;
  state.busy = true; state.run = null; state.cards = []; state.stamped.clear(); showError("");
  $("stop").hidden = false; $("results").replaceChildren(); $("all").hidden = true; renderFiles();
  try {
    const ids = [];
    for (const item of state.files) ids.push(await upload(item));
    const r = await fetch("api/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ job: state.job, files: ids, options: options() }) });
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
  state.busy = false; $("stop").hidden = true; state.files.forEach((f) => (f.progress = null));
  if (r) {
    const n = r.files.length, ok = r.files.filter((f) => f.state === "done" || f.state === "warn").length;
    say(`${ok} of ${n} finished.`);
    if (state.job !== "check" && r.files.some((f) => f.output) && n > 1) { $("all").hidden = false; $("all-link").href = `files/${r.id}/all.zip`; }
  }
  renderFiles();
}

function stepTime(s) { return s.seconds != null ? `${s.seconds.toFixed(1)} s` : s.state === "running" ? "now" : ""; }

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
        el("tr", {}, el("th", { scope: "row", text: "Pages" }), el("td", { text: f.before.pages }), el("td", { text: `${f.after.resized} resized` })))));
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

  if (done) {
    const key = `${run.id}-${i}`, fresh = !state.stamped.has(key); state.stamped.add(key);
    const links = el("div", { class: "links" });
    if (f.output) links.append(el("a", { class: "primary", href: `files/${run.id}/${i}`, text: `Download ${f.output}` }));
    if (f.report) links.append(el("a", { href: `files/${run.id}/${i}/report`, text: "Download the report" }));
    card.append(el("footer", { class: "repair-foot" }, links,
      el("span", { class: `stamp${fresh ? " pop" : ""}`, text: STAMPS[f.state] })));
    if (f.output) card.append(el("p", { class: "legend", text: "Your original file was not touched." }));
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

$("pick").onclick = () => $("picker").click();
$("picker").onchange = (e) => { addFiles(e.target.files); e.target.value = ""; };
const drop = $("drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => { if (!state.busy) addFiles(e.dataTransfer.files); });
$("options").addEventListener("submit", start);
$("stop").onclick = () => { if (state.run) fetch(`api/run/${state.run}/stop`, { method: "POST" }); $("stop").hidden = true; };
$("online").onchange = (e) => { const r = $("online-replace"); r.disabled = !e.target.checked; if (!e.target.checked) r.checked = false; };
document.querySelectorAll("input[name=job]").forEach((r) => r.addEventListener("change", (e) => { if (!state.busy) setJob(e.target.value); else e.target.form.elements.job.value = state.job; }));
setJob("epub");

"use strict";
const $ = (q) => document.querySelector(q), $$ = (q) => [...document.querySelectorAll(q)];
const icons = {
  check: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7.8 12l2.8 2.8 5.7-6",
  alert: "M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3zM12 9v4m0 3.5v.2",
  fail: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9l6 6m0-6-6 6",
  person: "M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21c0-5 3.5-7 8-7 1.6 0 3 .3 4.2.8M15.5 19l2 2 4-4",
  pages: "M9 2h8l4 4v12H9zM16 2v5h5M5 6H3v16h12v-1M12 11h6m-6 3h4", file: "M4 2h10l6 6v14H4zM14 2v6h6M8 12h8m-8 4h6",
  cash: "M2 5h20v14H2zM2 9q4 0 4-4m12 0q0 4 4 4M2 15q4 0 4 4m12 0q0-4 4-4M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  search: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5", density: "M3 5h18M3 12h18M3 19h18", down: "M5 9l7 7 7-7", plus: "M5 12h14M12 5v14",
  reset: "M3 5v6h6M3 11a9 9 0 1 1 2 7", edit: "M4 15 16.5 2.5a1.5 1.5 0 0 1 2 0l3 3a1.5 1.5 0 0 1 0 2L9 20l-6 1zM14 5l5 5",
  eye: "M2 12Q12-4 22 12 12 28 2 12M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0", folder: "M2 7V5a1 1 0 0 1 1-1h6l3 3h9a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1zM2 10h20",
  save: "M12 3v12m-5-5 5 5 5-5M3 15v5h18v-5", upload: "M12 16V4M7 9l5-5 5 5M3 15v5h18v-5", x: "M6 6l12 12M18 6 6 18", play: "M7 4l13 8-13 8z", power: "M12 3v9M6.5 6.5a8 8 0 1 0 11 0",
  sort: "M8 19V5M4 9l4-4 4 4M16 5v14m-4-4 4 4 4-4", asc: "M12 20V4M5 11l7-7 7 7", desc: "M12 4v16M5 13l7 7 7-7",
};
const icon = (k) => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${icons[k]}"/></svg>`;
$$("[data-i]").forEach((el) => (el.outerHTML = icon(el.dataset.i)));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const plural = (n, one, many = one + "s") => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

// ---------- talking to Python ----------
let bridge, state = null, calls = 0;
const waitingFor = new Map();
function call(method, args = {}) {
  return new Promise((resolve, reject) => {
    waitingFor.set(++calls, { resolve, reject });
    bridge.invoke(calls, method, JSON.stringify(args));
  });
}
const quietly = (promise) => promise.catch((e) => e.cancelled || toast(e.message, true));
new QWebChannel(qt.webChannelTransport, (channel) => {
  bridge = channel.objects.bridge;
  bridge.replied.connect((n, json) => {
    const { resolve, reject } = waitingFor.get(n) || {}, reply = JSON.parse(json);
    waitingFor.delete(n);
    if (!resolve) return;
    if (reply.error || reply.cancelled) reject(Object.assign(new Error(reply.error || "Cancelled"), { cancelled: reply.cancelled }));
    else resolve(reply.ok);
  });
  bridge.updated.connect((json) => { state = JSON.parse(json); render(); });
  bridge.dragging.connect((on) => $("#dropping").classList.toggle("on", on));
  bridge.notice.connect((message) => toast(message, true));
  quietly(call("state").then((s) => { state = s; $("#density").value = s.density; setDensity(s.density); render(); }));
});

function toast(message, bad = false) {
  const el = document.createElement("div");
  el.className = "toast" + (bad ? " bad" : "");
  el.textContent = message;
  const close = Object.assign(document.createElement("button"), { textContent: "Close", onclick: () => el.remove() });
  el.append(close);
  $("#toasts").append(el);
  setTimeout(() => el.remove(), bad ? 12000 : 5000);
}

// ---------- values ----------
const number = (s) => (s == null ? null : Number(s.replaceAll(",", "")));
const currency = (n) => n.toLocaleString("en-US", { style: "currency", currency: "USD" });
function dateOf(text) {
  const [m, d, y] = (text || "").split("/").map(Number), date = new Date(y, m - 1, d);
  return date.getMonth() === m - 1 && date.getDate() === d ? date : null;
}
const showDate = (text) => dateOf(text)?.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
const missing = '<span class="missing">Missing</span>';
const asDate = (r) => (r.pledge_date ? esc(showDate(r.pledge_date) || r.pledge_date) : missing);
const asMoney = (v) => (v ? currency(number(v)) : missing);
const donor = (r) => r.slip_name || r.name;
const isReady = (r) => r.status === "Verified" || r.status === "Manually Reviewed";
const isFlagged = (r) => r.status === "Needs Review" || r.status === "Failed";
const STATUS = { Verified: ["", "check"], "Needs Review": ["warn", "alert"], Failed: ["fail", "fail"], "Manually Reviewed": ["manual", "person"] };
function badge(r) {
  if (!r.status) return state.phase === "processing" ? '<span class="badge wait"><i class="spin"></i>Reading</span>' : '<span class="badge wait">Not read yet</span>';
  const [style, mark] = STATUS[r.status];
  const tip = r.problems.join("\n") || `Separate reads agree (${r.how})`;
  return `<span class="badge ${style}" title="${esc(tip)}">${icon(mark)}${r.status}</span>`;
}
function duration(seconds) {
  const s = Math.round(seconds);
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
}

// ---------- the table ----------
const columns = {
  page: ["Page", (r) => r.order], donor: ["Donor", (r) => (donor(r) || "").replace(/^(mr|mrs|ms|miss|mx|dr|prof|rev)\w*\.?\s*/i, "").toLowerCase()],
  di: ["DI", (r) => Number(r.di) || null], fn: ["FN", (r) => Number(r.fn) || null], date: ["Pledge date", (r) => dateOf(r.pledge_date)?.getTime() ?? null],
  pledged: ["Pledged", (r) => number(r.pledged)], due: ["Amount due", (r) => number(r.due)], filename: ["New filename", (r) => (r.final_name || "").toLowerCase()],
  status: ["Status", (r) => ["Failed", "Needs Review", "Manually Reviewed", "Verified"].indexOf(r.status)],
};
let filter = "all", sort = "page", direction = 1, editing = null, visible = [];
const rowCache = new Map();

function visibleRows() {
  const query = $("#search").value.trim().toLowerCase();
  const value = columns[sort][1];
  return state.reminders
    .filter((r) => (filter === "all" || (filter === "ready" ? isReady(r) : isFlagged(r))) &&
      (!query || [r.slip_name, r.name, r.di, r.fn, r.final_name && r.final_name + ".pdf"].some((v) => v && v.toLowerCase().includes(query))))
    .sort((a, b) => {
      const x = value(a), y = value(b);
      if (x === y) return a.order - b.order;
      if (x === null || x === "") return 1; // missing values stay at the bottom either way
      if (y === null || y === "") return -1;
      return direction * (typeof x === "string" ? x.localeCompare(y) : x - y);
    });
}

function rowHtml(r) {
  const pages = r.pages.map((p) => String(p + 1).padStart(2, "0")).join(", ");
  const where = state.documents.length > 1 ? state.documents.find((d) => d.id === r.doc)?.name : "";
  if (!r.status) return `<td><span class="pageno">${icon("file")}${pages}</span></td><td colspan="7" class="missing">${esc(where)}</td><td>${badge(r)}</td>`;
  const marks = (r.saved_as ? "<em>Saved</em>" : "") + (r.edited ? "<em>Edited</em>" : "");
  const why = isFlagged(r) && r.problems.length ? `<span class="why">${esc(r.problems[0])}${r.problems.length > 1 ? ` (+${r.problems.length - 1} more)` : ""}</span>` : "";
  return `<td><button class="pageno" title="${esc(cap(r.where))}" aria-label="Preview ${esc(r.where)}">${icon("file")}${pages}</button></td>
<td class="donor">${donor(r) ? esc(donor(r)) : missing}${where ? `<small class="from">${esc(where)}</small>` : ""}</td><td>${r.di ? esc(r.di) : missing}</td><td>${r.fn ? esc(r.fn) : missing}</td><td>${asDate(r)}</td>
<td class="num">${asMoney(r.pledged)}</td><td class="num dueCell">${asMoney(r.due)}</td>
<td class="fileCell"><button class="filename" aria-label="Edit filename for ${esc(r.where)}"><span>${esc(r.final_name)}.pdf${marks}</span>${icon("edit")}</button>${why}</td><td>${badge(r)}</td>`;
}

function renderTable() {
  if (editing) return; // never redraw under someone's typing; the table catches up when they finish
  visible = visibleRows();
  $("#head").innerHTML = Object.entries(columns).map(([k, [label]]) => {
    const on = sort === k, order = on ? (direction === 1 ? "ascending" : "descending") : "none";
    return `<th scope="col" aria-sort="${order}"${["pledged", "due"].includes(k) ? ' class="num"' : ""}><button data-key="${k}">${label}${icon(on ? (direction === 1 ? "asc" : "desc") : "sort")}</button></th>`;
  }).join("");
  const body = $("#rows"), ids = new Set(state.reminders.map((r) => r.id));
  for (const id of rowCache.keys()) if (!ids.has(id)) rowCache.delete(id);
  const rows = visible.map((r, i) => {
    const html = rowHtml(r);
    let entry = rowCache.get(r.id);
    if (!entry || entry.html !== html) {
      const tr = document.createElement("tr");
      tr.innerHTML = html;
      tr.dataset.id = r.id;
      rowCache.set(r.id, (entry = { html, tr }));
    }
    entry.tr.className = `${i % 2 ? "even" : ""} ${r.status === "Failed" ? "failed" : isFlagged(r) ? "flag" : ""}`;
    return entry.tr;
  });
  if (rows.length !== body.children.length || rows.some((tr, i) => body.children[i] !== tr)) {
    const focused = document.activeElement?.closest?.("tr")?.dataset.id;
    body.replaceChildren(...rows);
    if (focused) rowCache.get(focused)?.tr.querySelector("button")?.focus({ preventScroll: true });
  }
  $("#empty").hidden = rows.length > 0;
  $("#shown").textContent = `Showing ${rows.length.toLocaleString("en-US")} of ${plural(state.reminders.length, "reminder")}`;
}

function changeView(scroll = true) { renderTabs(); renderTable(); if (scroll) $(".scroller").scrollTop = 0; }
function renderTabs() {
  const count = { all: state.reminders.length, ready: state.reminders.filter(isReady).length, review: state.reminders.filter(isFlagged).length };
  $$("[data-filter]").forEach((b) => {
    b.setAttribute("aria-pressed", filter === b.dataset.filter);
    b.querySelector("span").textContent = count[b.dataset.filter];
    b.classList.toggle("some", b.dataset.filter === "review" && count.review > 0);
  });
}

// ---------- everything else on the page ----------
const tag = (d) => `<span class="tag ${d.kind}">${d.kind === "docx" ? "WORD" : "PDF"}</span>`;
const DOC_STATE = { waiting: "Ready to process", converting: "Converting from Word…", reading: "Reading…", stopped: "Stopped before every page was read", done: "Processed", failed: "Can't be used" };
function docList() {
  return state.documents.map((d) => `<div>${tag(d)}<span class="name"><b>${esc(d.name)}</b><small>${d.pages ? plural(d.pages, "page") + " · " : ""}${DOC_STATE[d.state]}</small>${d.problem ? `<small class="bad">${esc(d.problem)}</small>` : ""}${d.notes.map((n) => `<small class="note">${esc(n)}</small>`).join("")}</span>${state.phase === "idle" ? `<button class="icon" data-remove="${d.id}" aria-label="Remove ${esc(d.name)}" title="Remove from batch">${icon("x")}</button>` : ""}</div>`).join("");
}

function render() {
  state.reminders.forEach((r, i) => (r.order = i));
  const t = state.totals, busy = state.phase === "processing", saving = state.phase === "saving";
  const started = busy || saving || t.reminders > 0 || t.skipped > 0;
  document.body.classList.toggle("start", !started);
  $("#startView").hidden = started;
  $("#workView").hidden = !started;

  // header
  const docs = state.documents;
  $("#source").hidden = !docs.length;
  if (docs.length) {
    $("#sourceName").textContent = docs.length === 1 ? docs[0].name : plural(docs.length, "document");
    $("#kind").textContent = docs.every((d) => d.kind === "docx") ? "DOC" : "PDF";
    $("#sourceInfo").textContent = [t.pages && plural(t.pages, "page"), started && !busy && state.elapsed && `Double-checked in ${duration(state.elapsed)}`, busy && `Processing for ${duration(state.elapsed)}`, t.documents_failed && `${plural(t.documents_failed, "document")} can't be used`].filter(Boolean).join("  ·  ");
  }
  $("#clear").hidden = !docs.length;
  $("#clear").disabled = $("#add").disabled = saving;
  renderHealth();

  // start screen
  $("#queuePanel").hidden = !docs.length;
  if (!started) $("#queue").innerHTML = docList();

  if (started) {
    $("#count").textContent = t.reminders.toLocaleString("en-US");
    $("#ready").textContent = (t.verified + t.manual).toLocaleString("en-US");
    $("#flagged").textContent = (t.review + t.failed).toLocaleString("en-US");
    $("#due").textContent = currency(t.due).replace(/\.00$/, "");
    const accounted = t.pages - t.missing - t.unread;
    $("#facts").innerHTML = [
      `<span>Double-checked: <b>${t.matched} of ${t.reminders}</b> matched</span>`,
      Object.keys(t.how).length ? `<span>${Object.entries(t.how).sort().map(([k, n]) => `<b>${n}</b> by ${esc(k === "Text + OCR" ? "text and OCR" : "two OCR reads")}`).join(", ")}</span>` : "",
      `<span>Time: <b>${duration(state.elapsed)}</b>${t.reminders ? ` (${(state.elapsed / Math.max(1, t.pages - t.unread)).toFixed(1)}s a page)` : ""}</span>`,
      `<span>Total pledged: <b>${currency(t.pledged)}</b>${t.pledged_missing ? ` (${t.pledged_missing} missing)` : ""}</span>`,
      t.due_missing ? `<span class="bad">Amount due missing on ${t.due_missing}</span>` : "",
      `<span class="${t.missing || t.repeated ? "bad" : ""}">Pages accounted for: <b>${accounted} of ${t.pages}</b></span>`,
      t.skipped ? `<button class="link" id="showSkipped">${plural(t.skipped, "page")} skipped</button>` : "",
      t.documents_failed ? `<button class="link bad" id="showDocs">${plural(t.documents_failed, "document")} can't be used</button>` : "",
    ].join("");
    $("#progress").hidden = !busy;
    if (busy) {
      const read = t.pages - state.reminders.filter((r) => !r.status).length;
      $("#fill").style.width = `${t.pages ? (read / t.pages) * 100 : 0}%`;
      $("#progressText").textContent = docs.some((d) => d.state === "converting") && read === t.pages ? "Converting from Word…" : `Reading page ${Math.min(read + 1, t.pages)} of ${t.pages}`;
    }
    $("#waiting").hidden = busy || !t.unread;
    if (t.unread) $("#waitingText").textContent = docs.some((d) => d.state === "stopped") ? `Processing was stopped. ${plural(t.unread, "page")} still to read before anything can be saved.` : "New documents were added. Press Process Reminders to read them.";
    renderTabs();
    renderTable();
  }

  // save bar
  const { full, batch_folder } = state.destination;
  $("#path").textContent = "\u200e" + full;
  $("#path").title = full;
  $("#batchFolder").checked = batch_folder;
  $("#change").disabled = $("#batchFolder").disabled = saving;
  const primary = $("#primary"), toSave = state.reminders.filter((r) => r.status && !r.saved_as).length || t.reminders;
  const mode = busy ? "busy" : saving ? "saving" : t.unread || !started ? "process" : "save";
  const label = { busy: "Processing…", saving: "Saving…", process: icon("play") + "Process Reminders", save: `${icon("save")}Save ${plural(toSave, "file")}` }[mode];
  if (primary.dataset.label !== label) { primary.innerHTML = label; primary.dataset.label = label; }
  primary.dataset.mode = mode;
  primary.disabled = busy || saving || (mode === "process" ? !t.unread : !t.reminders);

  if ($("#preview").open) refreshPreview();
  if ($("#box").open) boxes[$("#box").dataset.kind]?.();
}

// ---------- editing a filename ----------
function edit(id, cell) {
  if (editing) return;
  const r = state.reminders.find((x) => x.id === id);
  if (!r?.status || state.phase === "saving") return;
  editing = id;
  const before = cell.innerHTML;
  cell.innerHTML = `<div class="edit"><input aria-label="Filename without .pdf" maxlength="180" spellcheck="false"><span>.pdf</span></div><div class="error" role="alert"></div>`;
  const input = cell.querySelector("input");
  input.value = r.final_name;
  input.focus();
  input.select();
  let finished = false;
  const finish = () => { finished = true; editing = null; cell.innerHTML = before; rowCache.delete(id); render(); };
  const apply = async (leaving) => {
    if (finished) return;
    if (input.value.trim() === r.final_name) return finish();
    try {
      await call("rename", { id, name: input.value });
      finished = true; editing = null; cell.innerHTML = before; rowCache.delete(id);
      state = await call("state");
      render();
    } catch (e) {
      if (leaving) { finish(); toast(`${e.message} The filename was not changed.`, true); } else cell.querySelector(".error").textContent = e.message;
    }
  };
  input.onkeydown = (e) => {
    e.stopPropagation();
    if (e.key === "Enter") { e.preventDefault(); apply(false); }
    if (e.key === "Escape") { e.preventDefault(); finish(); }
  };
  input.onclick = (e) => e.stopPropagation();
  input.onblur = () => setTimeout(() => document.hasFocus() && apply(true), 0);
}

// ---------- page preview ----------
let shownId = null, shownPages = "", shownDetails = "";
const pictures = new Map();
async function picture(doc, page) {
  const key = `${doc}-${page}`;
  if (!pictures.has(key)) {
    if (pictures.size > 30) pictures.delete(pictures.keys().next().value);
    pictures.set(key, call("page", { doc, page, width: 1400 }));
    pictures.get(key).catch(() => pictures.delete(key));
  }
  return pictures.get(key);
}
function openPreview(id) {
  shownId = id;
  shownPages = shownDetails = "";
  refreshPreview();
  if (!$("#preview").open) $("#preview").showModal();
}
function step(by) {
  if (editing) return;
  const list = visible.some((r) => r.id === shownId) ? visible : state.reminders, at = list.findIndex((r) => r.id === shownId);
  if (list[at + by]) openPreview(list[at + by].id);
}
function refreshPreview() {
  const r = state.reminders.find((x) => x.id === shownId);
  if (!r) return $("#preview").close();
  $("#pTitle").textContent = `${cap(r.where)}${donor(r) ? ` · ${donor(r)}` : ""}`;
  $("#pBadge").innerHTML = badge(r);
  const list = visible.some((x) => x.id === shownId) ? visible : state.reminders, at = list.indexOf(list.find((x) => x.id === shownId));
  $("#pPrev").disabled = at <= 0;
  $("#pNext").disabled = at >= list.length - 1;

  const pages = `${r.doc}:${r.pages}`;
  if (pages !== shownPages) {
    shownPages = pages;
    $("#paper").replaceChildren(...r.pages.map((page, i) => {
      const figure = document.createElement("figure");
      figure.innerHTML = `<figcaption><span>Page ${page + 1} of ${state.documents.find((d) => d.id === r.doc)?.pages}</span>${i ? `<button class="link" data-separate="${page}">Make this page its own reminder</button>` : ""}</figcaption><img alt="Page ${page + 1}" data-doc="${r.doc}" data-page="${page}">`;
      picture(r.doc, page).then((src) => (figure.querySelector("img").src = src), (e) => (figure.querySelector("span").textContent = e.message));
      return figure;
    }));
    $("#paper").scrollTop = 0;
  }
  if (editing) return;
  const html = r.status ? detailsHtml(r) : "<p>This page has not been read yet.</p>";
  if (html !== shownDetails) { shownDetails = html; $("#details").innerHTML = html; }
}
function detailsHtml(r) {
  const first = state.reminders.find((x) => x.doc === r.doc)?.id === r.id;
  const flagged = isFlagged(r), idle = state.phase === "idle";
  const facts = [["Donor", esc(donor(r)) || missing], ["Donor ID (DI)", esc(r.di) || missing], ["Fund number (FN)", esc(r.fn) || missing], ["Pledge date", asDate(r)], ["Pledged", asMoney(r.pledged)], ["Amount due", asMoney(r.due)], ["Letter date", esc(r.letter_date) || missing]];
  return `<dl>${facts.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
<div class="fileBox"><button class="filename" aria-label="Edit filename"><span>${esc(r.final_name)}.pdf${r.edited ? "<em>Edited</em>" : ""}</span>${icon("edit")}</button></div>
${r.saved_as ? `<p>Saved as <b>${esc(r.saved_as)}</b></p>` : ""}${r.notes.map((n) => `<p>${esc(n)}.</p>`).join("")}
<div class="line actions">${flagged && !r.edited ? '<button class="btn primary" data-act="review">Looks right</button>' : ""}${r.reviewed ? '<button class="btn" data-act="unreview">Undo "Looks right"</button>' : ""}${!first && idle && flagged ? '<button class="btn" data-act="join">Join to previous reminder</button>' : ""}</div>
<h4>Automatic checks</h4><ul class="checks">${r.checks.map((c) => `<li class="${c.ok ? "" : r.found_status === "Failed" ? "no bad" : "no"}">${icon(c.ok ? "check" : r.found_status === "Failed" ? "fail" : "alert")}<span><b>${esc(c.label)}</b><small>${esc(c.detail)}</small></span></li>`).join("")}</ul>`;
}
$("#details").onclick = async (e) => {
  const act = e.target.closest("[data-act]")?.dataset.act, r = state.reminders.find((x) => x.id === shownId);
  if (e.target.closest(".filename")) return edit(shownId, $(".fileBox"));
  if (act === "review" || act === "unreview") quietly(call("review", { id: shownId, reviewed: act === "review" }));
  if (act === "join") {
    const before = state.reminders.filter((x) => x.doc === r.doc && x.pages[0] < r.pages[0]).at(-1);
    await quietly(call("regroup", { id: shownId, action: "join" }).then(async () => { state = await call("state"); shownId = before.id; render(); }));
  }
};
$("#paper").onclick = (e) => {
  const page = e.target.closest("[data-separate]")?.dataset.separate;
  if (page) quietly(call("regroup", { id: shownId, action: "separate", page: Number(page) }));
};
$("#pPrev").onclick = () => step(-1);
$("#pNext").onclick = () => step(1);

// ---------- message boxes ----------
const boxes = {}; // boxes that keep themselves up to date while open
function box(title, body, buttons = [], kind = "") {
  $("#bTitle").textContent = title;
  $("#bBody").innerHTML = body;
  $("#bActions").replaceChildren(...buttons.map(([label, action, style = ""]) => {
    const b = Object.assign(document.createElement("button"), { className: `btn ${style}`, textContent: label });
    b.onclick = () => { if (action?.() !== false) $("#box").close(); };
    return b;
  }));
  $("#box").dataset.kind = kind;
  if (!$("#box").open) $("#box").showModal();
}
$$("[data-close]").forEach((b) => (b.onclick = () => b.closest("dialog").close()));
$$("dialog").forEach((d) => (d.onmousedown = (e) => { if (e.target === d && !editing) d.close(); }));

function showDocuments() {
  boxes.docs = () => ($("#bBody").innerHTML = `<div class="docs">${docList()}</div>`);
  box("Documents in this batch", `<div class="docs">${docList()}</div>`, [["Close"]], "docs");
}
function showSkipped() {
  box("Skipped pages", `<p>No words were found on these pages, so no file is made for them. If you are not sure about one, look at it.</p><div class="docs">${state.skipped.map((s) => `<div><span class="name"><b>${esc(cap(s.where))}</b><small>${esc(s.reason)}</small></span><button class="btn" data-look="${s.doc}-${s.page}">Look at page</button></div>`).join("")}</div>`, [["Close"]]);
}
document.addEventListener("click", (e) => {
  const t = e.target.closest("button");
  if (!t) return;
  if (t.dataset.remove) quietly(call("remove", { id: Number(t.dataset.remove) }));
  if (t.id === "showSkipped") showSkipped();
  if (t.id === "showDocs" || t.id === "source") showDocuments();
  if (t.dataset.look) {
    const [doc, page] = t.dataset.look.split("-").map(Number);
    quietly(picture(doc, page).then((src) => box(`Page ${page + 1}`, `<img alt="Page ${page + 1}" src="${src}" style="width:100%;border:1px solid var(--edge)">`, [["Back", () => { showSkipped(); return false; }]])));
  }
});

// ---------- system health ----------
function healthState() {
  const h = state.health, failed = h.results.filter((r) => r.state === "failed").length;
  return h.running || !h.results.length ? ["running", "Checking…"] : failed ? ["bad", `${plural(failed, "problem")} found`] : ["good", "System healthy"];
}
function renderHealth() {
  const [style, text] = healthState();
  $("#health").className = `health ${style}`;
  $("#health").title = `System health: ${text}`;
  $("#healthText").textContent = text;
}
const healthHtml = () => `<p>The app tests itself with made-up letters each time it starts. Full diagnostics also converts a Word letter, which can take up to a minute.</p>
<ul class="checks">${state.health.results.map((r) => `<li class="${r.state === "failed" ? "no bad" : ""}">${r.state === "ok" ? icon("check") : r.state === "failed" ? icon("fail") : r.state === "running" ? '<i class="spin"></i>' : "<span></span>"}<span><b>${esc(r.label)}</b><small>${esc(r.detail || (r.state === "running" ? "Checking…" : "Waiting"))}</small></span></li>`).join("")}</ul>
<p><small>Version ${esc(state.version)}${state.health.at ? ` · Last checked at ${esc(state.health.at)}` : ""}</small></p>`;
$("#health").onclick = () => {
  boxes.health = () => { $("#bBody").innerHTML = healthHtml(); $("#bActions button").disabled = state.health.running; };
  box("System health", healthHtml(), [["Run Diagnostics", () => { quietly(call("diagnostics", { full: true })); return false; }, "primary"], ["Close"]], "health");
  boxes.health();
};

// ---------- saving ----------
async function startSave(which) {
  const plan = await call("check_save", { which });
  if (plan.problems.length) return box("Can't save here", plan.problems.map((p) => `<p>${esc(p)}</p>`).join(""), [["Change folder", () => { quietly(call("choose_folder")); }, "primary"], ["Close"]]);
  const flagged = state.reminders.filter(isFlagged).length, ready = state.reminders.filter(isReady).length;
  const clash = plan.again ? `<p>${plan.again === 1 ? "This reminder was" : "These reminders were"} already saved. Saving again makes extra copies with _2 added.</p>` : plan.existing ? `<p>${plural(plan.existing, "file")} with the same name ${plan.existing === 1 ? "is" : "are"} already in this folder. Nothing is replaced: the new ${plan.existing === 1 ? "one gets" : "ones get"} _2 added.</p>` : "";
  const where = `<p>Folder: <b>${esc(plan.folder)}</b></p>`;
  if (which === "all" && flagged) {
    return box(`${plural(flagged, "reminder")} still ${flagged === 1 ? "needs" : "need"} a look`, `<p>${flagged === 1 ? "It is" : "They are"} marked in the table with the reason. Check ${flagged === 1 ? "it" : "them"} first, or choose what to save now.</p>${where}${clash}`, [
      [`Save all ${plan.count}, including ${flagged === 1 ? "that one" : "those"}`, () => { runSave("all"); }],
      ...(ready ? [[`Save only the ${ready} ready`, () => { runSave("ready"); }]] : []),
      ["Review them", () => { filter = "review"; $("#search").value = ""; changeView(); }, "primary"],
    ]);
  }
  if (clash) return box(`Save ${plural(plan.count, "file")}?`, where + clash, [["Cancel"], ["Save", () => { runSave(which); }, "primary"]]);
  return runSave(which);
}
async function runSave(which) {
  boxes.saving = () => {
    const p = state.save_progress;
    $("#bBody").innerHTML = `<p>Each file is written, reopened and compared with its source page before it goes into the folder.</p><div class="line"><div class="bar"><div id="fill2" style="height:100%;background:var(--blue);width:${p ? (p.done / p.total) * 100 : 0}%"></div></div><span>${p ? `${p.done} of ${p.total}` : "Starting…"}</span></div>`;
  };
  box("Saving and checking files", "", [["Cancel", () => { quietly(call("cancel")); return false; }]], "saving");
  boxes.saving();
  try {
    const report = await call("save", { which });
    state = await call("state");
    render();
    showReport(report);
  } catch (e) {
    $("#box").close();
    if (e.cancelled) toast("Saving was cancelled. Nothing was added to the folder.");
    else box("The files were not saved", `<p>${esc(e.message)}</p>`, [["Close"]]);
  }
}
function showReport(r) {
  const line = (k, v, style = "") => `<dt>${k}</dt><dd class="${style}">${v}</dd>`;
  const flag = (n) => (n ? "amber" : ""), bad = (n) => (n ? "bad" : "");
  const list = (title, rows) => (rows.length ? `<h4>${title}</h4><p>${rows.map(esc).join("<br>")}</p>` : "");
  box(r.complete ? `${plural(r.saved_now, "file")} saved and checked` : `${r.saved_now} of ${plural(r.expected, "file")} could be confirmed`,
    `<p>${r.complete ? "Every file was reopened and matches its source page." : "Some files changed or disappeared after they were saved. Save those again."}</p><dl>
${line("Documents processed", r.documents - r.documents_failed)}${r.documents_failed ? line("Documents that couldn't be used", r.documents_failed, "bad") : ""}${line("Source pages", r.pages)}${line("Reminders found", r.reminders)}${line("Every filename detail found", r.extracted)}
${line("Files saved and checked", `${r.saved_now} of ${r.expected}`, r.complete ? "" : "bad")}${line("Verified", r.verified)}${line("Manually reviewed", r.manual)}${line("Needs review", r.review, flag(r.review))}${line("Failed", r.failed, bad(r.failed))}
${line("Blank pages skipped", r.skipped)}${line("Missing pages", r.missing, bad(r.missing))}${line("Filenames given _2", r.conflicts.length, flag(r.conflicts.length))}
${line("Total pledged", currency(r.pledged) + (r.pledged_missing ? ` (${r.pledged_missing} missing)` : ""))}${line("Total due", currency(r.due) + (r.due_missing ? ` (${r.due_missing} missing)` : ""))}${line("Processing time", duration(r.seconds))}
${line("Original documents", r.originals_changed ? `${r.originals_changed} changed by another program` : r.originals_moved ? "Not found where they were" : "Unchanged", flag(r.originals_changed || r.originals_moved))}</dl>
${list("Not saved", r.left_out.map((x) => `${cap(x.where)}: ${x.status}`))}${list("Renamed to avoid replacing a file", r.conflicts.map((c) => `${c.wanted} → ${c.saved_as}`))}${list("Couldn't be confirmed", r.unverified_files)}${list("Skipped", r.skipped_pages.map((s) => `${cap(s.where)}: ${s.reason}`))}${list("Documents that couldn't be used", r.failed_documents.map((d) => `${d.name}: ${d.problem}`))}`,
    [["Close"], ["Process Another Batch", () => { askClear(); return false; }], ["Open Output Folder", () => { quietly(call("open_folder")); return false; }, "primary"]]);
}

// ---------- buttons ----------
function clearNow() {
  pictures.clear();
  filter = "all"; sort = "page"; direction = 1; $("#search").value = "";
  $("#preview").close();
  quietly(call("clear").then(async () => { state = await call("state"); render(); }));
}
function askClear() {
  const unsaved = state.reminders.filter((r) => !r.saved_as).length;
  if (!unsaved) { $("#box").close(); return clearNow(); }
  box("Clear this batch?", `<p>${plural(unsaved, "reminder")} ${unsaved === 1 ? "has" : "have"} not been saved. Your original documents are not affected.</p>`, [["Keep working"], ["Clear", clearNow, "primary"]]);
}
$("#clear").onclick = askClear;
$("#add").onclick = $("#drop").onclick = () => quietly(call("browse"));
$("#quit").onclick = () => quietly(call("quit"));
$("#cancel").onclick = () => quietly(call("cancel"));
$("#change").onclick = () => quietly(call("choose_folder"));
$("#batchFolder").onchange = (e) => quietly(call("batch_folder", { on: e.target.checked }));
$("#primary").onclick = (e) => {
  const mode = e.currentTarget.dataset.mode;
  if (mode === "process") quietly(call("process"));
  if (mode === "save") quietly(startSave("all"));
};
$$("[data-filter]").forEach((b) => (b.onclick = () => { filter = b.dataset.filter; changeView(); }));
$("#search").oninput = () => changeView();
$("#showAll").onclick = () => { filter = "all"; $("#search").value = ""; changeView(); };
const setDensity = (value) => ($("table").className = value);
$("#density").onchange = (e) => { setDensity(e.target.value); quietly(call("density", { value: e.target.value })); };
$("#head").onclick = (e) => {
  const key = e.target.closest("button")?.dataset.key;
  if (!key) return;
  direction = sort === key ? -direction : 1;
  sort = key;
  changeView();
  $(`[data-key="${key}"]`).focus({ preventScroll: true });
};
$("#rows").onclick = (e) => {
  const tr = e.target.closest("tr");
  if (!tr || e.target.closest(".edit")) return;
  if (e.target.closest(".filename")) edit(tr.dataset.id, e.target.closest("td"));
  else openPreview(tr.dataset.id);
};
document.addEventListener("keydown", (e) => {
  if (!$("#preview").open || editing || $("#box").open) return;
  if (e.key === "ArrowLeft") step(-1);
  if (e.key === "ArrowRight") step(1);
});

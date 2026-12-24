// The web page: a small client of the API in app/api.py. No framework.
"use strict";

const $ = (sel) => document.querySelector(sel);
const fmtUSD = (x) => (x == null ? "–" : "$" + Number(x).toFixed(x >= 0.1 ? 2 : 4));
const fmtInt = (x) => Number(x || 0).toLocaleString("en-GB");
const fmtDate = (s, withTime = false) => {
  if (!s) return "–";
  const d = new Date(s.length === 10 ? s + "T00:00:00" : s);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric",
    ...(withTime ? { hour: "2-digit", minute: "2-digit" } : {}) });
};

// --- API -------------------------------------------------------------------------------
// If the API is protected (APP_API_KEY), the key is kept in this browser only.
function headers(extra = {}) {
  const key = localStorage.getItem("fb-api-key");
  return { ...(key ? { "X-API-Key": key } : {}), ...extra };
}

// Our server never answers 504: it comes from a tunnel or proxy in between.
const GATEWAY_MESSAGE = "The tunnel or proxy between this browser and the server did not deliver the request. " +
  "On the computer that runs the app, open http://127.0.0.1:8000 instead.";
const READ_TIMEOUT_MS = 10000;   // reads take well under a second

// fetch for reads. A request can get stuck on a dead connection (a tunnel, a laptop waking up)
// and would wait forever with nothing on screen. Aborting drops that connection, so one more
// try goes out on a new one. Only for GET: repeating a POST could pay for a question twice.
async function fetchRead(path, options) {
  for (let attempt = 1; ; attempt++) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), READ_TIMEOUT_MS);
    try {
      const res = await fetch(path, { ...options, signal: ctrl.signal });
      const body = await res.blob();       // the body can get stuck too: read it under the timer
      return new Response(body, { status: res.status, statusText: res.statusText, headers: res.headers });
    } catch (err) {
      if (attempt === 2) throw new Error("The server did not answer. Is it running, and is the connection up? Reload to try again.");
    } finally {
      clearTimeout(timer);
    }
  }
}

async function api(path, options = {}) {
  const request = { ...options, headers: headers(options.headers) };
  const res = (options.method || "GET") === "GET" ? await fetchRead(path, request) : await fetch(path, request);
  if (res.status === 401) askForKey();
  if (!res.ok) {
    let detail = res.status === 504 ? GATEWAY_MESSAGE : `Server error (${res.status})`;
    try { detail = (await res.json()).detail || detail; } catch (_) { /* empty or not JSON */ }
    throw new Error(typeof detail === "string" ? detail : "Invalid request");
  }
  return res.json();
}

function askForKey() {
  if ($("#key-banner")) return;
  const banner = document.createElement("div");
  banner.id = "key-banner";
  banner.className = "notice";
  banner.style.margin = "16px auto 0";
  banner.style.maxWidth = "932px";
  banner.innerHTML = 'This API is protected. Paste its key: <input id="key-input" type="password" ' +
    'style="width:240px;margin:0 8px;padding:6px 10px"> <button class="btn ghost" id="key-save">Save</button>';
  document.querySelector("main").before(banner);
  $("#key-save").onclick = () => { localStorage.setItem("fb-api-key", $("#key-input").value.trim()); location.reload(); };
}

// --- Safe Markdown ---------------------------------------------------------------------
// LLM output is untrusted (an article could carry HTML that the model repeats), so every
// character is escaped FIRST; only a small Markdown subset is then turned into tags, and
// only http(s) links are allowed.
function escapeHtml(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function inline(text) {
  return escapeHtml(text)
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
             '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*(?!\*)/g, "$1<em>$2</em>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
}

function renderMarkdown(md) {
  const lines = (md || "").replace(/\r/g, "").split("\n");
  const out = [];
  let list = null;      // "ul" | "ol" | null
  let para = [];
  const flushPara = () => { if (para.length) { out.push(`<p>${inline(para.join(" "))}</p>`); para = []; } };
  const closeList = () => { if (list) { out.push(`</${list}>`); list = null; } };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    let m;
    if (!line) { flushPara(); closeList(); continue; }
    if ((m = line.match(/^(#{1,3})\s+(.*)$/))) {
      flushPara(); closeList();
      const n = m[1].length;
      out.push(`<h${n}>${inline(m[2])}</h${n}>`);
    } else if (/^(-{3,}|\*{3,})$/.test(line)) {
      flushPara(); closeList(); out.push("<hr>");
    } else if (line.startsWith("|")) {
      flushPara(); closeList();
      const rows = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) { rows.push(lines[i].trim()); i++; }
      i--;
      const cells = (r) => r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const body = rows.filter((r) => !/^\|[\s|:-]+\|$/.test(r));
      const [head, ...rest] = body;
      const isNum = (c) => /^[$€£]?-?[\d.,]+%?$/.test(c);
      out.push('<div class="table-wrap"><table><thead><tr>' +
        cells(head).map((c) => `<th>${inline(c)}</th>`).join("") + "</tr></thead><tbody>" +
        rest.map((r) => "<tr>" + cells(r).map((c) =>
          `<td${isNum(c) ? ' class="num"' : ""}>${inline(c)}</td>`).join("") + "</tr>").join("") +
        "</tbody></table></div>");
    } else if ((m = line.match(/^[-*]\s+(.*)$/)) || (m = line.match(/^\d+[.)]\s+(.*)$/))) {
      flushPara();
      const kind = /^\d/.test(line) ? "ol" : "ul";
      if (list !== kind) { closeList(); out.push(`<${kind}>`); list = kind; }
      out.push(`<li>${inline(m[1])}</li>`);
    } else {
      closeList(); para.push(line);
    }
  }
  flushPara(); closeList();
  return out.join("\n");
}

// --- Tabs ------------------------------------------------------------------------------
const loaded = {};
function showTab(name) {
  document.querySelectorAll(".tab").forEach((t) => {
    const on = t.dataset.tab === name;
    t.classList.toggle("active", on);
    t.setAttribute("aria-selected", on);
  });
  document.querySelectorAll(".panel").forEach((p) => { p.hidden = p.id !== `tab-${name}`; });
  if (name === "week" && !loaded.week) { loaded.week = true; loadPhotos(); loadTrends(); }
  if (name === "brief" && !loaded.brief) { loaded.brief = true; loadWeeks(); }
  if (name === "costs") loadCosts();   // always fresh
  history.replaceState(null, "", `#${name}`);
}
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));

// Chart tabs on "This week": one chart at a time instead of four stacked. All four are drawn
// on every load, so switching is instant and keeps working when the week changes.
const subtabs = [...document.querySelectorAll(".subtab")];
function showChart(tab, focus = false) {
  subtabs.forEach((t) => {
    const on = t === tab;
    t.classList.toggle("active", on);
    t.setAttribute("aria-selected", on);
    t.tabIndex = on ? 0 : -1;                   // arrow keys move between tabs, Tab leaves the group
    $(`#${t.getAttribute("aria-controls")}`).hidden = !on;
  });
  if (focus) tab.focus();
}
subtabs.forEach((t, i) => {
  t.addEventListener("click", () => showChart(t));
  t.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (step) { e.preventDefault(); showChart(subtabs[(i + step + subtabs.length) % subtabs.length], true); }
  });
});

// --- Health ----------------------------------------------------------------------------
// The product name comes from the API (ops/brand.py), so it is written in one place only.
// The logo sets one part in italic accent: the accent if the name contains it ("The <em>AI</em>telier"),
// otherwise the last word ("Fashion <em>Brief</em>").
function showName(name, accent) {
  document.title = name;
  $("#footer-name").textContent = name;
  let at = accent ? name.indexOf(accent) : -1;
  if (at < 0) { at = name.lastIndexOf(" ") + 1; accent = name.slice(at); }
  $("#logo").innerHTML = escapeHtml(name.slice(0, at)) + `<em>${escapeHtml(accent)}</em>` +
    escapeHtml(name.slice(at + accent.length));
}

async function loadHealth() {
  try {
    const h = await (await fetch("/api/health")).json();
    if (h.app_name) showName(h.app_name, h.app_name_accent);
    // Fresh data is the whole point: say how old it is, and warn when the refresh has stopped.
    const age = h.hours_since_ingest;
    const ago = age == null ? "never" : age < 1 ? "less than an hour ago"
      : age < 48 ? `${Math.round(age)} h ago` : `${Math.round(age / 24)} days ago`;
    const stale = age == null || age > 24;
    $("#health").classList.toggle("stale", stale);
    $("#health").innerHTML = `<span class="dot${stale ? " off" : ""}"></span>${fmtInt(h.tagged_articles)} articles · updated ${ago}` +
      (stale ? " · is the scheduled refresh running?" : "");
    // Like a magazine issue: the ISO week number of the latest week, and its month.
    const monday = new Date(h.latest_week + "T00:00:00");
    const thursday = new Date(monday); thursday.setDate(monday.getDate() + 3);
    const jan1 = new Date(thursday.getFullYear(), 0, 1);
    const weekNo = Math.ceil(((thursday - jan1) / 86400000 + 1) / 7);
    $("#issue-no").textContent = `Vol. I · No. ${weekNo}`;
    $("#issue-date").textContent = monday.toLocaleDateString("en-GB", { month: "long", year: "numeric" });
  } catch (_) {
    $("#health").innerHTML = '<span class="dot off"></span>API not reachable';
  }
}

// --- Ask (streams the agent's steps) ---------------------------------------------------
document.querySelectorAll("#examples .chip").forEach((chip) =>
  chip.addEventListener("click", () => { $("#question").value = chip.textContent; $("#question").focus(); }));
$("#question").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#ask-form").requestSubmit(); }
});

function addStep(kind, html, detail) {
  const step = document.createElement("div");
  step.className = `step ${kind}`;
  const icon = { sql: "Data", search: "Search", thinking: "…", stop: "Note" }[kind] || "";
  step.innerHTML = `<span class="icon" aria-hidden="true">${icon}</span><div class="body">${html}</div>`;
  if (detail) {
    const d = document.createElement("details");
    d.innerHTML = `<summary>${detail.summary}</summary><pre></pre>`;
    d.querySelector("pre").textContent = detail.text;   // textContent: never interpreted as HTML
    step.querySelector(".body").append(d);
  }
  $("#ask-steps").append(step);
  return step;
}

function setThinking(on, text = "Thinking…") {
  $("#ask-steps .thinking")?.remove();
  if (on) addStep("thinking", text).classList.add("thinking");
}

$("#ask-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const question = $("#question").value.trim();
  if (!question) return;
  $("#ask-btn").disabled = true;
  $("#ask-steps").innerHTML = ""; $("#ask-steps").hidden = false;
  $("#ask-answer").hidden = true; $("#ask-meta").hidden = true;
  setThinking(true, "Reading your question…");
  let lastStep = null;
  let settled = false;    // an answer, an error or a stop arrived: nothing left to wait for

  try {
    await streamAsk(question, (type, data) => {
      if (["answer", "error", "stopped"].includes(type)) settled = true;
      lastStep = handleEvent(type, data, lastStep);
    });
  } catch (err) {
    if (err instanceof RefusedError) {     // the server said no (bad input, no key): retrying won't help
      settled = true;
      setThinking(false);
      addStep("stop", `<b>Could not ask.</b> ${escapeHtml(err.message)}`);
    }
    // Anything else (connection cut, stream stalled) falls through to plan B below.
  }

  if (!settled) {
    // Plan B: the live stream broke (a tunnel or proxy can hold it back). Ask again without
    // streaming: no live steps, but the whole answer arrives in one ordinary response.
    setThinking(false);
    addStep("stop", "The live connection was interrupted, so the steps can't be shown. " +
                    "Asking again and waiting for the full answer (up to a couple of minutes)…");
    setThinking(true, "Thinking…");
    try {
      const r = await withTimeout(ASK_TIMEOUT_MS, (signal) => api("/api/ask", {
        method: "POST", body: JSON.stringify({ question }),
        headers: { "Content-Type": "application/json" }, signal,
      }));
      handleEvent("answer", { text: r.answer || "The agent did not produce an answer." });
      handleEvent("done", r);
    } catch (err) {
      setThinking(false);
      addStep("stop", `<b>No answer from the server.</b> ${escapeHtml(friendlyError(err))}`);
    }
  }
  $("#ask-btn").disabled = false;
});

// The server refused the request (4xx): show its reason, do not retry.
class RefusedError extends Error {}

const FIRST_BYTE_MS = 15000;   // the server says ": connected" within a second or two
const STALL_MS = 45000;        // then a heartbeat every 10 s: 45 s of silence = stuck
const ASK_TIMEOUT_MS = 180000; // plan B waits at most 3 minutes

async function withTimeout(ms, run) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), ms);
  try { return await run(ctrl.signal); } finally { clearTimeout(timer); }
}

function friendlyError(err) {
  if (err.name === "AbortError") return "It took too long. The server may be busy or the connection blocked; try again.";
  if (err instanceof TypeError) return "Could not reach the server. Is it running, and is the connection up?";
  return err.message;
}

// Read the reason of a failed response, even when its body is empty or not JSON
// (a proxy or tunnel can answer with an empty 502).
async function reasonOf(res) {
  if (res.status === 504) return GATEWAY_MESSAGE;
  const text = await res.text().catch(() => "");
  try { return JSON.parse(text).detail || `Server error (${res.status})`; }
  catch (_) { return `Server error (${res.status})` + (text ? `: ${text.slice(0, 120)}` : ""); }
}

// Server-Sent Events over fetch: blocks separated by a blank line, "event:" and "data:" lines.
// Lines starting with ":" are heartbeats: they carry no event, they only prove the line is alive.
async function streamAsk(question, onEvent) {
  const ctrl = new AbortController();
  let stall = setTimeout(() => ctrl.abort(), FIRST_BYTE_MS);
  const alive = () => { clearTimeout(stall); stall = setTimeout(() => ctrl.abort(), STALL_MS); };
  try {
    const res = await fetch("/api/ask/stream", {
      method: "POST", body: JSON.stringify({ question }),
      headers: headers({ "Content-Type": "application/json" }), signal: ctrl.signal,
    });
    if (res.status === 401) { askForKey(); throw new RefusedError("This API needs a key."); }
    if (res.status >= 400 && res.status < 500) throw new RefusedError(await reasonOf(res));
    if (!res.ok) throw new Error(await reasonOf(res));
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      alive();
      buffer += decoder.decode(value, { stream: true });
      let cut;
      while ((cut = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, cut); buffer = buffer.slice(cut + 2);
        const type = block.match(/^event: (.*)$/m)?.[1];
        if (!type) continue;                                   // heartbeat or comment
        onEvent(type, JSON.parse(block.match(/^data: (.*)$/m)?.[1] || "{}"));
      }
    }
  } finally {
    clearTimeout(stall);
  }
}

function handleEvent(type, data, lastStep) {
  if (type === "tool_call") {
    setThinking(false);
    const step = data.label === "SEARCH"
      ? addStep("search", `Searching the articles for <b>“${escapeHtml(data.text)}”</b>`)
      : addStep("sql", "<b>Querying the data</b>", { summary: "Show SQL", text: data.text });
    setThinking(true, "Reading the results…");
    return step;
  }
  if (type === "tool_result" && lastStep) {
    const rows = Math.max(0, data.lines - 2);   // header line + "(n rows)" line
    const d = document.createElement("details");
    d.innerHTML = `<summary>Result preview</summary><pre></pre>`;
    d.querySelector("pre").textContent = data.preview.join("\n") + (data.lines > data.preview.length ? "\n…" : "");
    const note = document.createElement("div");
    note.textContent = data.preview[0]?.startsWith("No articles") ? "No matching articles."
      : /^(SQL error|Query rejected|Search)/.test(data.preview[0] || "") ? "That did not work; trying again."
      : `${rows} result${rows === 1 ? "" : "s"}.`;
    lastStep.querySelector(".body").append(note, d);
    return lastStep;
  }
  if (type === "answer") {
    setThinking(false);
    $("#ask-answer").innerHTML = renderMarkdown(data.text);
    $("#ask-answer").hidden = false;
  }
  if (type === "stopped") { setThinking(false); addStep("stop", escapeHtml(data.reason)); }
  if (type === "error") { setThinking(false); addStep("stop", `<b>Could not answer.</b> ${escapeHtml(data.detail)}`); }
  if (type === "done") {
    setThinking(false);
    const cachePct = data.prompt_tokens ? Math.round(100 * data.cached_tokens / data.prompt_tokens) : 0;
    $("#ask-meta").textContent = `${data.llm_calls} model calls · ${fmtInt(data.prompt_tokens + data.completion_tokens)} tokens ` +
      `(${cachePct}% from cache) · ${fmtUSD(data.cost_usd)}`;
    $("#ask-meta").hidden = false;
  }
  return lastStep;
}

// --- Weekly brief ----------------------------------------------------------------------
async function loadWeeks(selectWeek) {
  try {
    const weeks = await api("/api/briefs");
    const select = $("#week-select");
    select.innerHTML = weeks.map((w) => `<option value="${w}">${fmtDate(w)}</option>`).join("");
    if (!weeks.length) {
      $("#brief-body").innerHTML = '<p class="empty">No brief yet. Write the first one with the button above.</p>';
      return;
    }
    select.value = selectWeek || weeks[0];
    loadBrief(select.value);
    explainNextBrief(weeks[0]);
  } catch (err) { showBriefStatus(err.message, true); }
}

// A brief covers a whole week, so the current one only gets its brief once Sunday is over.
// Say so, or an older brief looks like a stale page.
async function explainNextBrief(latestBrief) {
  try {
    const { weeks } = await api("/api/trends");
    const newer = weeks.filter((w) => w.week > latestBrief);
    if (!newer.length) return;
    const pending = newer[newer.length - 1];               // oldest week still without a brief
    const monday = new Date(pending.week + "T00:00:00");
    const next = new Date(monday); next.setDate(monday.getDate() + 7);
    showBriefStatus(pending.complete
      ? `The brief for the week of ${fmtDate(pending.week)} is due: the scheduled refresh writes it, or use the button above.`
      : `The brief for the week of ${fmtDate(pending.week)} will be written when the week ends, on Monday ${fmtDate(next.toISOString())}.`);   // full ISO: keep the local day
  } catch (_) { /* the note is a nicety: no note if trends fail */ }
}

async function loadBrief(week) {
  try {
    const brief = await api(`/api/briefs/${week}`);
    $("#brief-body").innerHTML = renderMarkdown(brief.markdown);
  } catch (err) { showBriefStatus(err.message, true); }
}

function showBriefStatus(text, isError = false) {
  const el = $("#brief-status");
  el.textContent = text; el.className = "notice" + (isError ? " error" : ""); el.hidden = !text;
}

$("#week-select").addEventListener("change", (e) => loadBrief(e.target.value));

// Writing a brief costs money: the first click asks for confirmation on the button itself.
let confirmTimer = null;
$("#brief-generate").addEventListener("click", async () => {
  const btn = $("#brief-generate");
  if (!btn.classList.contains("confirm")) {
    btn.classList.add("confirm"); btn.textContent = "Confirm · about $0.02";
    confirmTimer = setTimeout(() => { btn.classList.remove("confirm"); btn.textContent = "Write last week's brief"; }, 5000);
    return;
  }
  clearTimeout(confirmTimer);
  btn.classList.remove("confirm"); btn.disabled = true; btn.textContent = "Writing…";
  showBriefStatus("Writing the brief from this week's articles. This takes 10 to 30 seconds.");
  try {
    const r = await api("/api/briefs", { method: "POST", body: JSON.stringify({}),
                                          headers: { "Content-Type": "application/json" } });
    showBriefStatus(`Done: ${r.words} words, ${r.articles_cited} articles cited, ${fmtUSD(r.cost_usd)}.`);
    loadWeeks(r.week);
  } catch (err) {
    showBriefStatus(err.message, true);
  } finally {
    btn.disabled = false; btn.textContent = "Write last week's brief";
  }
});

// --- Search ----------------------------------------------------------------------------
$("#search-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = $("#search-input").value.trim();
  if (!q) return;
  const params = new URLSearchParams({ q, only_fashion: !$("#search-all").checked });
  const box = $("#search-results");
  box.innerHTML = '<p class="empty">Searching…</p>';
  try {
    const results = await api(`/api/search?${params}`);
    if (!results.length) {
      box.innerHTML = '<p class="empty">No articles match these words. Try other or fewer keywords.</p>';
      return;
    }
    box.innerHTML = results.map((r) => `
      <article class="card result">
        <div class="tags">
          <span class="tag">${escapeHtml(r.source)}</span>
          <span class="tag type">${escapeHtml(r.news_type)}</span>
          <span class="tag plain">week of ${fmtDate(r.published_week)}</span>
        </div>
        <h3>${/^https?:\/\//.test(r.link)
          ? `<a href="${escapeHtml(r.link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(r.title)}</a>`
          : escapeHtml(r.title)}</h3>
        <p>${escapeHtml(r.summary_en || "")}</p>
      </article>`).join("");
  } catch (err) {
    box.innerHTML = `<p class="notice error">${escapeHtml(err.message)}</p>`;
  }
});

// --- Costs -----------------------------------------------------------------------------
const RUN_TYPES = { agent_question: "Question", brief: "Weekly brief", tag: "Tagging", eval: "Evaluation" };
const STATUS = { ok: ["✓", "OK"], partial: ["!", "Partial"], error: ["✕", "Error"], interrupted: ["⏸", "Interrupted"] };

async function loadCosts() {
  if (!$("#kpis").children.length) $("#kpis").innerHTML = '<p class="hint">Loading…</p>';
  try {
    const { runs, totals, budget } = await api("/api/runs?limit=25");
    const spend = totals.reduce((s, t) => s + (t.cost_usd || 0), 0);
    const count = totals.reduce((s, t) => s + t.runs, 0);
    const notOk = totals.reduce((s, t) => s + t.not_ok, 0);
    const q = totals.find((t) => t.run_type === "agent_question");
    const b = totals.find((t) => t.run_type === "brief");
    const kpi = (label, value, sub) =>
      `<div class="card kpi"><div class="label">${label}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;
    const cap = budget.limit_usd;
    $("#kpis").innerHTML =
      kpi("Today", fmtUSD(budget.spent_today_usd), cap == null ? "daily cap not valid, check .env"
        : `of a ${fmtUSD(cap)} daily cap${budget.spent_today_usd >= cap ? " · reached" : ""}`) +
      kpi("Total spend", fmtUSD(spend), `${fmtInt(count)} runs recorded`) +
      kpi("Per question", q ? fmtUSD(q.cost_usd / q.runs) : "–", q ? `average of ${q.runs} questions` : "no questions yet") +
      kpi("Per brief", b ? fmtUSD(b.cost_usd / b.runs) : "–", b ? `average of ${b.runs} briefs` : "no briefs yet") +
      kpi("Runs not OK", fmtInt(notOk), count ? `${Math.round(100 * notOk / count)}% of all runs` : "–");

    $("#runs-table").innerHTML = "<thead><tr><th>When</th><th>Type</th><th>Status</th><th>Detail</th>" +
      '<th class="num">Calls</th><th class="num">Cost</th><th class="num">Time</th></tr></thead><tbody>' +
      runs.map((r) => {
        const [icon, label] = STATUS[r.status] || ["•", r.status];
        const detail = r.detail || "";
        return `<tr>
          <td class="muted nowrap">${fmtDate(r.started_at, true)}</td>
          <td class="nowrap">${RUN_TYPES[r.run_type] || escapeHtml(r.run_type)}</td>
          <td><span class="status ${escapeHtml(r.status)}"><span aria-hidden="true">${icon}</span>${label}</span></td>
          <td class="ellipsis" title="${escapeHtml(detail)}">${escapeHtml(detail)}</td>
          <td class="num">${fmtInt(r.llm_calls)}</td>
          <td class="num">${fmtUSD(r.cost_usd)}</td>
          <td class="num muted nowrap">${r.duration_s != null ? r.duration_s + " s" : "–"}</td></tr>`;
      }).join("") + "</tbody>";
    if (!runs.length) $("#runs-table").innerHTML = '<tr><td class="empty">No runs recorded yet.</td></tr>';
  } catch (err) {
    $("#kpis").innerHTML = `<p class="notice error">${escapeHtml(err.message)}</p>`;
  }
}

// --- This week (charts) ----------------------------------------------------------------
// Photos live in /static/img. Each one keeps its photographer's credit (see img/CREDITS.md).
const PHOTOS = [];   // filled in by img/photos.json if present

// The colour IS the data here, so swatches use the colour itself (with its name beside it).
const COLOUR_HEX = {
  "baby pink": "#f4c2c2", black: "#1c1a1d", "blu nettuno": "#1f4e8c", blue: "#2f6fd0",
  bronze: "#a8693a", brown: "#6b4226", cream: "#f3e9d2", "dark grey": "#4a4a4a",
  "deep royal blue": "#1d3f9a", "earth brown": "#7a5230", "emerald green": "#1b7f5a",
  "glacier blue": "#a9d3e6", gold: "#c9a13b", green: "#3f8f4a", grey: "#9a9a9a",
  gunmetal: "#53565b", "midnight emerald": "#0f4d3f", "off-white": "#f5f1e8", orange: "#e9822f",
  pink: "#e78bb0", red: "#c8202f", ruby: "#9b1b30", russet: "#80461b", "saddle tan": "#a0703c",
  sand: "#d8c29d", scarlet: "#e0301e", silver: "#c0c4c8", tan: "#c8a27a",
  tortoiseshell: "linear-gradient(135deg,#3b2414 25%,#a0642a 50%,#3b2414 75%)",
  "translucent green": "#b8dcb5", volt: "#cdf20f", wheat: "#e8d3a2", white: "#ffffff", yellow: "#f2cf3a",
  // Common fashion colours that appeared later.
  aqua: "#4fc3c8", beige: "#d9c7a7", berry: "#8a2e5a", biscuit: "#d6b98c", burgundy: "#6d1a2c",
  charcoal: "#36383b", cinnamon: "#a0582c", cocoa: "#5a3a29", khaki: "#b3a46e", navy: "#1f2d4d",
  olive: "#6b6b2f", peach: "#f3b38f", plum: "#6e3b5c", purple: "#6b3d86", rust: "#a4471f",
  truffle: "#6b5446", camel: "#c19a6b", ivory: "#f6f0dc", lilac: "#c8a2c8", teal: "#2a7f80",
  coffee: "#6f4e37", ecru: "#e6dcc3", golden: "#c9a13b", gray: "#9a9a9a", ironstone: "#6e6259",
  obsidian: "#1f1c22", slate: "#5a6a78", taupe: "#8b7d6b", vermilion: "#e34234",
  // Frequent in fashion copy, added ahead so new weeks rarely show an unknown swatch.
  champagne: "#f1e2c4", chocolate: "#4e2f1f", cobalt: "#1f4fbf", coral: "#f2786b", denim: "#3f5f8a",
  fuchsia: "#d6338a", indigo: "#33337a", lavender: "#b9a7d9", lime: "#a6d13a", magenta: "#c2187a",
  maroon: "#6a1b24", mauve: "#b08a9c", mint: "#a8dcc0", mustard: "#d4a52c", nude: "#e1bfa4",
  sage: "#a3b18a", stone: "#bdb3a2", terracotta: "#c8653f", turquoise: "#36b5b0",
};
// The model names colours freely ("tomato red", "soft pink"). If the exact name is unknown,
// use a basic colour named inside it, checking the last word first: "blue-green" -> green.
function colourHex(name) {
  if (COLOUR_HEX[name]) return COLOUR_HEX[name];
  const words = name.split(/[\s-]+/).reverse();
  const hit = words.find((w) => COLOUR_HEX[w]);
  return hit ? COLOUR_HEX[hit] : null;
}
const isLight = (hex) => {
  const m = /^#([\da-f]{2})([\da-f]{2})([\da-f]{2})$/i.exec(hex || "");
  if (!m) return false;
  const [r, g, b] = m.slice(1).map((h) => parseInt(h, 16));
  return 0.299 * r + 0.587 * g + 0.114 * b > 200;
};
const NEWS_TYPES = { business: "Business & retail", collaboration: "Collaborations", launch: "Launches",
  runway: "Runway", sale: "Sales & discounts", other: "Other fashion news" };
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// One tooltip for every chart, positioned next to the pointer (or the focused bar).
function tip(el, text) {
  const t = $("#tooltip");
  const show = (x, y) => { t.textContent = text; t.hidden = false;
    t.style.left = Math.min(x + 14, innerWidth - t.offsetWidth - 8) + "px"; t.style.top = (y + 14) + "px"; };
  el.addEventListener("mousemove", (e) => show(e.clientX, e.clientY));
  el.addEventListener("focus", () => { const r = el.getBoundingClientRect(); show(r.left + r.width / 2, r.bottom - 10); });
  el.addEventListener("mouseleave", () => { t.hidden = true; });
  el.addEventListener("blur", () => { t.hidden = true; });
}

// Clicking a bar searches for it: the chart is the way in to the articles.
function searchFor(text) {
  $("#search-input").value = text;
  showTab("search");
  $("#search-form").requestSubmit();
}

function caption(ranking, noun, total) {
  const shown = ranking.items.length;
  const more = ranking.distinct - shown;
  return `Fashion articles that mention each ${noun}, out of ${total}.` +
    (more > 0 ? ` Top ${shown} of ${ranking.distinct} ${noun}s; ties share a place.` : "");
}

// Horizontal bars: label, bar from a zero baseline, value at the end. One hue: one series.
function renderBars(box, items, { label = (x) => x.label, clickable = true, total } = {}) {
  box.innerHTML = "";
  if (!items.length) { box.innerHTML = '<p class="empty">Nothing tagged this week.</p>'; return; }
  const max = Math.max(...items.map((x) => x.articles));
  for (const item of items) {
    const row = document.createElement(clickable ? "button" : "div");
    row.className = item.outlets ? "bar-row with-outlets" : "bar-row";
    if (clickable) row.type = "button";
    const name = label(item);
    row.innerHTML = `<span class="bar-label"></span>
      <span class="bar-track"><span class="bar" style="width:${(100 * item.articles / max).toFixed(1)}%"></span></span>
      <span class="bar-value">${item.articles}</span>` +
      (item.outlets ? `<span class="bar-outlets">${plural(item.outlets, "source")}</span>` : "");
    row.querySelector(".bar-label").textContent = name;
    const share = (item.outlets ? ` in ${plural(item.outlets, "source")}` : "") +
      (total ? ` (${Math.round(100 * item.articles / total)}% of the week)` : "");
    row.setAttribute("aria-label", `${name}: ${plural(item.articles, "article")}${share}`);
    tip(row, `${name}: ${plural(item.articles, "article")}${share}${clickable ? " · click to see them" : ""}`);
    if (clickable) row.addEventListener("click", () => searchFor(name));
    box.append(row);
  }
}

function renderColours(ranking, total) {
  const items = ranking.items;
  const sum = items.reduce((s, x) => s + x.articles, 0);
  const strip = $("#colour-strip"), swatches = $("#swatches");
  strip.innerHTML = ""; swatches.innerHTML = "";
  if (!items.length) { swatches.innerHTML = '<p class="empty">No colours tagged this week.</p>'; return; }
  for (const c of items) {
    // A colour we cannot draw gets a hatched swatch, so it never passes for a real grey.
    const known = colourHex(c.key);
    const fill = known || "repeating-linear-gradient(45deg,#ece6ea 0 6px,#d9d2d8 6px 12px)";
    const light = !known || isLight(fill) ? " light" : "";
    const text = `${c.label}: ${plural(c.articles, "article")} · click to see them`;
    // A strip where each colour's width is its share: the week's palette at a glance.
    const seg = document.createElement("button");
    seg.type = "button"; seg.className = "seg" + light;
    seg.style.flexGrow = c.articles; seg.style.background = fill;
    seg.setAttribute("aria-label", `${c.label}: ${plural(c.articles, "article")}`);
    tip(seg, text); seg.addEventListener("click", () => searchFor(c.label));
    strip.append(seg);
    // And a swatch card per colour, with its name and count in text, never colour alone.
    const card = document.createElement("button");
    card.type = "button"; card.className = "swatch";
    card.innerHTML = `<span class="chip-colour${light}" style="background:${fill}"></span>
      <span class="swatch-name"></span><span class="swatch-count">${plural(c.articles, "article")}</span>`;
    card.querySelector(".swatch-name").textContent = c.label;
    tip(card, text); card.addEventListener("click", () => searchFor(c.label));
    swatches.append(card);
  }
  const more = ranking.distinct - items.length;
  $("#colour-caption").textContent = `Colours named in the week's ${total} fashion articles. ` +
    `The strip shows each colour's share of ${sum} mentions` + (more > 0 ? `; ${more} more colours mentioned once.` : ".");
}

function renderHero(d) {
  const top = (r) => r.items[0];
  const stat = (value, label) => `<div class="stat"><span class="stat-value"></span><span class="stat-label">${label}</span></div>`;
  $("#hero-week").textContent = `Week of ${fmtDate(String(d.week))}` + (d.complete ? "" : " · so far");
  const stats = [
    [fmtInt(d.fashion_articles), "fashion articles"],
    [top(d.brands)?.label, "most covered brand"],
    [top(d.colours)?.label, "colour of the week"],
    [top(d.materials)?.label, "top material"],
  ].filter(([v]) => v);
  $("#hero-stats").innerHTML = stats.map(([, l]) => stat("", l)).join("");
  $("#hero-stats").querySelectorAll(".stat-value").forEach((el, i) => { el.textContent = stats[i][0]; });
}

async function loadPhotos() {
  try {
    const photos = await (await fetch("/static/img/photos.json")).json();
    PHOTOS.push(...photos);
  } catch (_) { /* no photos yet: the hero keeps its gradient */ }
  // Clippings pinned to a board: each keeps its caption, like a cut-out with its label.
  $("#mood").innerHTML = PHOTOS.map((p, i) =>
    `<figure class="clip clip-${i}"><img src="/static/img/${encodeURIComponent(p.file)}" alt="${escapeHtml(p.alt || "")}">` +
    `<figcaption>${escapeHtml(p.caption || "")}</figcaption></figure>`).join("");
  $("#mood").hidden = !PHOTOS.length;
  const authors = [...new Map(PHOTOS.map((p) => [p.author, p])).values()];
  $("#photo-credits").innerHTML = PHOTOS.length ? "Images: " + authors.map((p) =>
    `<a href="${escapeHtml(p.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(p.author)}</a>`).join(" · ") +
    ". Sketches by Carven are public domain; all via Unsplash. Mood images only, not from the articles." : "";
}

async function loadTrends(week) {
  try {
    const d = await api("/api/trends" + (week ? `?week=${week}` : ""));
    const select = $("#trend-week");
    select.innerHTML = d.weeks.map((w) =>
      `<option value="${w.week}">${fmtDate(String(w.week))} · ${w.articles} articles${w.complete ? "" : " · in progress"}</option>`).join("");
    select.value = d.week;
    // Honest about weeks that are not over or thin: counts will change, or are too small to rank.
    const notes = [];
    if (!d.complete) notes.push("This week is still in progress: the counts cover Monday to today and will grow until Sunday.");
    if (d.fashion_articles < 50) notes.push(`Only ${d.fashion_articles} fashion articles, so the counts are small.`);
    $("#trend-note").className = "notice";
    $("#trend-note").hidden = !notes.length;
    $("#trend-note").textContent = notes.join(" ");

    renderHero(d);
    renderColours(d.colours, d.fashion_articles);
    renderBars($("#brand-bars"), d.brands.items, { total: d.fashion_articles });
    $("#brand-caption").textContent = caption(d.brands, "brand", d.fashion_articles) +
    " Sources: how many of the news sites we read mention it. Many articles in few sources is a niche topic; many sources, a shared one.";
    renderBars($("#material-bars"), d.materials.items, { total: d.fashion_articles });
    $("#material-caption").textContent = caption(d.materials, "material", d.fashion_articles);
    renderBars($("#garment-bars"), d.garments.items, { total: d.fashion_articles });
    $("#garment-caption").textContent = caption(d.garments, "garment", d.fashion_articles);
    renderBars($("#type-bars"), d.news_types, { label: (x) => NEWS_TYPES[x.key] || x.label, clickable: false,
                                                total: d.fashion_articles });
    $("#type-caption").textContent = `Each of the ${d.fashion_articles} fashion articles has one type, chosen by the tagging model.`;
  } catch (err) {
    $("#trend-note").hidden = false; $("#trend-note").className = "notice error"; $("#trend-note").textContent = err.message;
  }
}
$("#trend-week").addEventListener("change", (e) => loadTrends(e.target.value));

// --- Start -----------------------------------------------------------------------------
loadHealth();
showTab(["week", "ask", "brief", "search", "costs"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "week");

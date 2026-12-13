// Fashion Brief web page: a small client of the API in app/api.py. No framework.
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

async function api(path, options = {}) {
  const res = await fetch(path, { ...options, headers: headers(options.headers) });
  if (res.status === 401) askForKey();
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) { /* not JSON */ }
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
  if (name === "brief" && !loaded.brief) { loaded.brief = true; loadWeeks(); }
  if (name === "costs") loadCosts();   // always fresh
  history.replaceState(null, "", `#${name}`);
}
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));

// --- Health ----------------------------------------------------------------------------
async function loadHealth() {
  try {
    const h = await (await fetch("/api/health")).json();
    $("#health").innerHTML = `<span class="dot"></span><strong>${fmtInt(h.tagged_articles)}</strong> articles · ` +
      `latest week <strong>${fmtDate(h.latest_week)}</strong> · updated ${fmtDate(h.last_ingest, true)}`;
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
  const icon = { sql: "▦", search: "⌕", thinking: "✦", stop: "!" }[kind] || "•";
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

  try {
    const res = await fetch("/api/ask/stream", {
      method: "POST", body: JSON.stringify({ question }),
      headers: headers({ "Content-Type": "application/json" }),
    });
    if (res.status === 401) { askForKey(); throw new Error("This API needs a key."); }
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);

    // Server-Sent Events over fetch: blocks separated by a blank line, "event:" and "data:" lines.
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let cut;
      while ((cut = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, cut); buffer = buffer.slice(cut + 2);
        const type = block.match(/^event: (.*)$/m)?.[1];
        const data = JSON.parse(block.match(/^data: (.*)$/m)?.[1] || "{}");
        lastStep = handleEvent(type, data, lastStep);
      }
    }
  } catch (err) {
    setThinking(false);
    addStep("stop", `<b>Something went wrong.</b> ${escapeHtml(err.message)}`);
  } finally {
    $("#ask-btn").disabled = false;
  }
});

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
  } catch (err) { showBriefStatus(err.message, true); }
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
    confirmTimer = setTimeout(() => { btn.classList.remove("confirm"); btn.textContent = "Write this week's brief"; }, 5000);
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
    btn.disabled = false; btn.textContent = "Write this week's brief";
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
  try {
    const { runs, totals } = await api("/api/runs?limit=25");
    const spend = totals.reduce((s, t) => s + (t.cost_usd || 0), 0);
    const count = totals.reduce((s, t) => s + t.runs, 0);
    const notOk = totals.reduce((s, t) => s + t.not_ok, 0);
    const q = totals.find((t) => t.run_type === "agent_question");
    const b = totals.find((t) => t.run_type === "brief");
    const kpi = (label, value, sub) =>
      `<div class="card kpi"><div class="label">${label}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;
    $("#kpis").innerHTML =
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

// --- Start -----------------------------------------------------------------------------
loadHealth();
showTab(["ask", "brief", "search", "costs"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "ask");

/* ============================================================
   ShiftVoice 2.0 — browser side.
   All model calls go to this app's own server (/api/*), which calls
   Nebius Token Factory directly. No API key lives in this file.
   ============================================================ */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const state = {
  health: null,
  selectedFile: null,
  sampleVariant: "",
  lastExtraction: null,
  lastDraft: null,
  sessionId: "SV-" + Math.random().toString(36).slice(2, 7).toUpperCase(),
  qCount: 0,
  abCount: 0,
};

/* ---------------- toast ---------------- */
let tTimer;
function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("on");
  clearTimeout(tTimer); tTimer = setTimeout(() => t.classList.remove("on"), 5200);
}

/* ---------------- navigation ---------------- */
function go(v) {
  $$(".view").forEach(s => { s.hidden = true; });
  $("#v-" + v).hidden = false;
  $$("#nav button").forEach(b => b.classList.toggle("active", b.dataset.v === v));
  window.scrollTo(0, 0);
  if (v === "log") refreshApproved();
}
$$("#nav button").forEach(b => b.addEventListener("click", () => go(b.dataset.v)));

/* ---------------- server health ---------------- */
async function refreshHealth() {
  try {
    const r = await fetch("/api/health");
    if (!r.ok) throw new Error("health " + r.status);
    const h = await r.json();
    state.health = h;
    const pill = $("#modePill");
    if (h.mode === "live") {
      pill.textContent = "● LIVE · Nebius Token Factory";
      pill.className = "pill live";
    } else {
      pill.textContent = "REPLAY · no API call";
      pill.className = "pill replay";
    }
    $("#modeS").textContent = h.mode === "live" ? "live" : "replay";
    const b = h.budget || {};
    $("#budgetPill").textContent = "$" + Number(b.spent_usd || 0).toFixed(4) + " / $" + Number(b.cap_usd || 0).toFixed(2);
    if (h.models && h.models.vision) $("#lensModel").textContent = h.models.vision.id;
  } catch (e) {
    const pill = $("#modePill");
    pill.textContent = "OFFLINE — start the server";
    pill.className = "pill offline";
  }
}

/* ============================================================
   01 · FLOOR — grounded Q&A via /api/ask
   ============================================================ */
function pushSay(kind, text) {
  const d = document.createElement("div");
  d.className = "say " + (kind === "w" ? "answer" : "");
  if (kind === "q") {
    d.innerHTML = `<div class="who">W</div><div class="bubble q">${esc(text)}</div>`;
  } else if (kind === "a") {
    d.innerHTML = `<div class="who w">SV</div><div style="min-width:0;flex:1"><div class="bubble">${esc(text)}</div></div>`;
  } else {
    d.innerHTML = `<div class="who w">SV</div><div style="min-width:0;flex:1">${text}</div>`;
  }
  $("#dialogue").appendChild(d);
  d.scrollIntoView({ block: "nearest" });
  return d;
}

function setCounters() {
  $("#qn").textContent = state.qCount;
  $("#qn2").textContent = state.qCount;
  $("#ab").textContent = state.abCount;
  $("#ab2").textContent = state.abCount;
}

async function ask(q) {
  q = (q || "").trim();
  if (!q) return;
  pushSay("q", q);
  state.qCount++; setCounters();
  $("#rt").textContent = "retrieving…";
  let resp, data;
  try {
    resp = await fetch("/api/ask", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q }),
    });
    data = await resp.json();
  } catch (e) {
    $("#rt").textContent = "offline";
    pushSay("raw", `<div class="errbox"><b>API server not reachable.</b><br>Start it with <span class="mono">python -m server.app</span> from the prototype folder and open <span class="mono">http://127.0.0.1:8787</span>.</div>`);
    return;
  }
  if (!resp.ok) {
    $("#rt").textContent = "error";
    pushSay("raw", `<div class="errbox"><b>${esc(data.error || "error")}</b><br>${esc(data.message || "")}</div>`);
    return;
  }
  renderAsk(q, data);
  refreshHealth();
}

function renderAsk(q, d) {
  const hits = (d.retrieval && d.retrieval.hits) || [];
  const traceHits = hits.map(h => `  <span class="c">S${h.n}</span> ${esc(h.id)} ${esc(h.rev)} <span class="v">${Number(h.score).toFixed(2)}</span>`).join("\n");
  const modeTag = d.mode === "live" ? "live · Token Factory" : "replay · no API call";

  if (d.abstain_reason === "schema_refusal") {
    pushSay("raw", `
      <div class="abstain" style="border-left-color:var(--blue);background:#0B1620;border-color:#1D3345">
        <b style="color:#8FC2EC">Refused — the field does not exist.</b>
        <p style="margin:8px 0 0;font-size:13.6px;line-height:1.6">${esc(d.answer)}</p>
        <div class="cite"><span class="tag grey">event: SCHEMA_REFUSAL</span><span class="tag grey">no log line written</span><span class="tag grey">no model call</span></div>
      </div>`);
    $("#rt").textContent = "blocked at schema";
    $("#trace").innerHTML =
      `<span class="k">query</span>   <span class="v">"${esc(q)}"</span>\n` +
      `<span class="k">intent</span>  <span class="c">worker_attribute</span> → <span style="color:#8FC2EC">blocked at schema</span>\n` +
      `<span class="k">schema</span>  <span class="v">ask_events(station, shift, doc_ver, question_hash, answered, escalated)</span>\n` +
      `<span class="k">result</span>  <span class="c">no column for a person; query cannot be compiled</span>`;
    setLastCall(d);
    return;
  }

  if (!d.answered) {
    state.abCount++; setCounters();
    const confTxt = Number(d.confidence || 0).toFixed(2);
    pushSay("raw", `
      <div class="abstain">
        <b>I do not know — ask the team leader.</b>
        <p style="margin:8px 0 0;font-size:13.6px;line-height:1.6">${esc(d.answer)}</p>
        <div class="cite">
          <span class="tag amber">abstention logged</span>
          <span class="tag grey">${esc(d.abstain_reason || "abstain")}</span>
          <span class="tag grey">confidence ${confTxt} · floor ${(state.health ? state.health.confidence_floor : 0.42)}</span>
          <span class="tag grey">team leader queue</span>
          <span class="tag grey">${esc(modeTag)}</span>
        </div>
      </div>`);
    $("#rt").textContent = "abstained · " + (d.abstain_reason || "");
    $("#trace").innerHTML =
      `<span class="k">query</span>   <span class="v">"${esc(q)}"</span>\n` +
      `<span class="k">top hits</span>\n${traceHits}\n` +
      `<span class="k">decision</span> <span style="color:var(--amber)">abstain</span> — ${esc(d.abstain_reason || "")}\n` +
      `<span class="k">action</span>  <span class="v">spoken refusal + team leader queue + counter</span>`;
    setLastCall(d);
    return;
  }

  const cites = (d.citations || []).map(c => `<span class="tag">${esc(c.id)} · ${esc(c.rev)} · ${esc(c.section)}</span>`).join("");
  const guard = (d.guard_notes || []).map(n => `<span class="tag amber">${esc(n)}</span>`).join("");
  const pct = Math.round(Number(d.confidence || 0) * 100);
  pushSay("raw", `
    <div class="answer">
      <div class="bubble">${esc(d.answer)}</div>
      <div class="cite">
        ${cites}
        <span class="tag grey">grounded answer</span>
        <span class="conf">confidence <span class="bar"><i style="width:${pct}%"></i></span> ${Number(d.confidence || 0).toFixed(2)}</span>
        <span class="tag grey">${esc(modeTag)}</span>
        ${guard}
      </div>
    </div>`);
  $("#rt").textContent = "answered · " + (d.citations || []).length + " citation(s)";
  $("#trace").innerHTML =
    `<span class="k">query</span>   <span class="v">"${esc(q)}"</span>\n` +
    `<span class="k">top hits</span>\n${traceHits}\n` +
    `<span class="k">grounding</span> <span class="v">${(d.citations || []).map(c => esc(c.id) + " " + esc(c.rev)).join(" · ")}</span>\n` +
    `<span class="k">decision</span> <span style="color:#7FC7BA">answer</span> — confidence ${Number(d.confidence || 0).toFixed(2)} ≥ ${state.health ? state.health.confidence_floor : 0.42}\n` +
    `<span class="k">model</span>  <span class="v">${esc(d.model || "")}</span> · ${esc(d.hosting_provider || "Nebius Token Factory")}`;
  setLastCall(d);
}

function setLastCall(d) {
  const u = d.usage || {};
  const box = $("#lastCall");
  if (!d.model && !u.total_tokens && !(u.prompt_tokens || u.completion_tokens)) {
    box.innerHTML = `<span class="muted" style="font-size:12px">${esc(d.mode || "")} · ${esc(d.abstain_reason || "")} · no model call</span>`;
    return;
  }
  const kv = (k, v) => `<div class="kv"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`;
  box.innerHTML =
    kv("model", d.model || "—") +
    kv("provider", d.hosting_provider || "Nebius Token Factory") +
    kv("tokens", (u.prompt_tokens || 0) + " in / " + (u.completion_tokens || 0) + " out") +
    kv("cost", "$" + Number(d.cost_usd || 0).toFixed(6)) +
    kv("latency", (d.latency_ms || 0) + " ms");
}

$("#mic").addEventListener("click", () => {
  const qs = "Why does step 6 need 42 Nm and not 38?";
  const inp = $("#q"); inp.value = ""; $("#mic").classList.add("listening");
  let i = 0;
  const iv = setInterval(() => {
    inp.value = qs.slice(0, ++i);
    if (i >= qs.length) { clearInterval(iv); $("#mic").classList.remove("listening"); ask(qs); }
  }, 16);
});
$("#q").addEventListener("keydown", e => {
  if (e.key === "Enter" && $("#q").value.trim()) { const v = $("#q").value.trim(); $("#q").value = ""; ask(v); }
});
$$("#chips button").forEach(b => b.addEventListener("click", () => ask(b.textContent)));

/* ============================================================
   02 · FIELD LENS — photo → structured fields
   ============================================================ */
const FIELD_LABELS = {
  station: "Station", shift: "Shift", date: "Date", asset_tag: "Asset tag", fault_code: "Fault code",
  symptom: "Symptom", measurement: "Measurement", cause: "Cause", action: "Action",
  part_number: "Part number", part_lot: "Part lot", downtime: "Downtime", safety_flag: "Safety flag",
};

function setSelectedFile(file) {
  state.selectedFile = file;
  const img = $("#preview");
  if (file) {
    img.src = URL.createObjectURL(file);
    img.hidden = false;
    $("#extractBtn").disabled = false;
  } else {
    img.hidden = true; img.removeAttribute("src");
    $("#extractBtn").disabled = true;
  }
}

$("#pick").addEventListener("click", () => $("#file").click());
$("#file").addEventListener("change", e => {
  const f = e.target.files && e.target.files[0];
  if (f) { state.sampleVariant = ""; setSelectedFile(f); }
});

async function loadSamplePhoto(variant) {
  state.sampleVariant = variant || "default";
  try {
    const r = await fetch("/api/sample-image");
    if (!r.ok) throw new Error("no sample image");
    const blob = await r.blob();
    const f = new File([blob], "sample_log_shift_b.jpg", { type: "image/jpeg" });
    setSelectedFile(f);
    return true;
  } catch (e) {
    $("#lensErr").innerHTML = `<div class="errbox">Could not load the bundled sample image.</div>`;
    return false;
  }
}
$("#useSample").addEventListener("click", async () => { await loadSamplePhoto("default"); });
$$(".chipbtn[data-sample]").forEach(b => b.addEventListener("click", async () => {
  await loadSamplePhoto(b.dataset.sample);
}));

$("#extractBtn").addEventListener("click", async () => {
  if (!state.selectedFile) return;
  const btn = $("#extractBtn"); btn.classList.add("spin");
  $("#lensErr").innerHTML = "";
  const fd = new FormData();
  fd.append("image", state.selectedFile, state.selectedFile.name || "photo.jpg");
  if ($("#ctxStation").value.trim()) fd.append("station", $("#ctxStation").value.trim());
  if ($("#ctxShift").value.trim()) fd.append("shift", $("#ctxShift").value.trim());
  if ($("#ctxNote").value.trim()) fd.append("note", $("#ctxNote").value.trim());
  if (state.sampleVariant) fd.append("sample", state.sampleVariant);
  try {
    const r = await fetch("/api/lens/extract", { method: "POST", body: fd });
    const data = await r.json();
    if (!r.ok) {
      $("#lensErr").innerHTML = `<div class="errbox"><b>${esc(data.error || "error")}</b><br>${esc(data.message || "")}</div>`;
    } else {
      state.lastExtraction = data;
      renderLens(data);
      refreshHealth();
    }
  } catch (e) {
    $("#lensErr").innerHTML = `<div class="errbox">API server not reachable.</div>`;
  } finally {
    btn.classList.remove("spin");
  }
});

function renderLens(d) {
  const gate = d.gate || { lane: "B", reasons: [] };
  const badge = $("#laneBadge");
  badge.textContent = "lane " + gate.lane + (gate.lane === "A" ? " · one-press" : gate.lane === "B" ? " · engineer diff" : " · deviation candidate");
  badge.className = "lane " + gate.lane;

  const fields = d.fields || {};
  const names = Object.keys(FIELD_LABELS).filter(k => fields[k]);
  const rows = names.map(k => {
    const f = fields[k];
    const conf = Number(f.confidence || 0);
    const low = f.value && conf < (state.health ? state.health.field_confidence_floor : 0.80);
    const val = f.value ? esc(f.value) : `<span class="muted">— missing —</span>`;
    return `<tr class="${low ? "low" : ""}">
      <td class="name">${esc(FIELD_LABELS[k])}</td>
      <td class="val">${val}</td>
      <td><span class="cbar"><i style="width:${Math.round(conf * 100)}%"></i></span><span class="cval mono">${conf.toFixed(2)}</span></td>
      <td class="ev">${esc(f.evidence || "")}</td>
    </tr>`;
  }).join("");

  $("#lensOut").innerHTML = `
    <table class="etable">
      <tr><th>Field</th><th>Value</th><th>Confidence</th><th>Evidence read</th></tr>
      ${rows}
    </table>
    <div class="cite" style="margin-top:12px">
      <span class="tag grey">type · ${esc(d.document_type)}</span>
      <span class="tag grey">handwriting · ${esc(d.handwriting_quality)}</span>
      <span class="tag ${d.mode === "live" ? "" : "amber"}">${d.mode === "live" ? "live · Token Factory" : "replay · no API call"}</span>
      ${d.notes ? `<span class="tag grey">notes · ${esc(d.notes)}</span>` : ""}
    </div>
    <div style="margin-top:14px;display:flex;gap:9px;flex-wrap:wrap">
      <button class="btn primary" id="draftFromLens">Draft log entry →</button>
    </div>`;
  $("#draftFromLens").addEventListener("click", async () => { go("log"); await draftLog(); });

  $("#gateOut").innerHTML = `
    <div class="kv"><span class="k">lane</span><span class="v">${esc(gate.lane)}</span></div>
    <div class="kv"><span class="k">min field confidence</span><span class="v">${Number(gate.min_field_confidence || 0).toFixed(2)}</span></div>
    <div class="kv"><span class="k">required missing</span><span class="v">${(gate.required_missing || []).length ? esc((gate.required_missing || []).join(", ")) : "none"}</span></div>
    <p class="footnote" style="margin:10px 0 6px">Why this lane:</p>
    <ul class="reasons">${(gate.reasons || []).map(r => `<li>${esc(r)}</li>`).join("")}</ul>`;

  const u = d.usage || {};
  const kv = (k, v) => `<div class="kv"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`;
  $("#lensMeta").innerHTML =
    kv("model", d.model || "—") +
    kv("version", d.model_version || "") +
    kv("hosting", d.hosting_provider || "Nebius Token Factory") +
    kv("tokens", (u.prompt_tokens || 0) + " in / " + (u.completion_tokens || 0) + " out") +
    kv("cost", "$" + Number(d.cost_usd || 0).toFixed(6)) +
    kv("latency", (d.latency_ms || 0) + " ms") +
    (d.note ? `<p class="footnote">${esc(d.note)}</p>` : "");
}

/* ============================================================
   04 · LOG WRITE-BACK
   ============================================================ */
function lanePillText(gate) {
  const l = (gate && gate.lane) || "?";
  return "lane " + l + (l === "A" ? " · routine" : l === "B" ? " · engineer diff" : " · deviation candidate");
}

async function draftLog() {
  if (!state.lastExtraction) {
    const ok = await loadSamplePhoto("default");
    if (!ok) return;
    const fd = new FormData();
    fd.append("image", state.selectedFile, "sample_log_shift_b.jpg");
    const r0 = await fetch("/api/lens/extract", { method: "POST", body: fd });
    if (r0.ok) state.lastExtraction = await r0.json();
  }
  if (!state.lastExtraction) return;
  $("#logMsg").innerHTML = "";
  const r = await fetch("/api/log/draft", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ extraction: state.lastExtraction }),
  });
  const data = await r.json();
  if (!r.ok) {
    $("#logMsg").innerHTML = `<div class="errbox"><b>${esc(data.error || "error")}</b><br>${esc(data.message || "")}</div>`;
    return;
  }
  state.lastDraft = data;
  renderDraft(data);
  refreshHealth();
}

function renderDraft(d) {
  const o = d.draft.cmms_order || {};
  const row = d.draft.logbook_row || {};
  $("#lgAsset").textContent = o.asset_tag || "—";
  $("#lgCode").textContent = o.fault_code || "—";
  $("#lgSymptom").textContent = o.symptom || "—";
  $("#lgMeas").textContent = o.measurement || "—";
  $("#lgCause").textContent = o.cause || "—";
  $("#lgAction").textContent = o.action || "—";
  $("#lgPart").textContent = [o.part_number, o.part_lot].filter(Boolean).join(" · ") || "—";
  $("#lgDown").textContent = (o.downtime_min || "—") + (o.downtime_min ? " min" : "");
  $("#lgSrc").textContent = (d.model || "—") + " · " + d.mode + (d.note ? " · no API call" : "");
  const lp = $("#lanePill");
  lp.textContent = lanePillText(d.gate);
  lp.className = "mono lane " + d.gate.lane;
  $("#rowBody").innerHTML = `<td class="m">${esc(row.date || "—")}</td><td>${esc(row.shift || "—")}</td><td class="m">${esc(row.asset || "—")}</td><td class="m">${esc(row.code || "—")}</td><td>${esc(row.action || "—")}</td><td class="m">${esc(row.min || "—")}</td>`;

  const missing = d.draft.missing_fields || [];
  const lane = d.gate.lane;
  $("#logMsg").innerHTML =
    (missing.length ? `<div class="abstain" style="margin-top:12px"><b>Missing fields:</b> ${esc(missing.join(", "))}</div>` : "") +
    (d.draft.engineer_note ? `<div class="abstain" style="margin-top:12px"><b>Engineer note:</b> ${esc(d.draft.engineer_note)}</div>` : "");

  $("#approve").disabled = lane !== "A";
  $("#engineerApprove").disabled = lane !== "B";
  $("#redraft").disabled = false;
  $("#edit").disabled = lane === "A";
  if (lane === "C") {
    $("#logMsg").innerHTML += `<div class="errbox">Lane C · deviation candidate — an engineer must review before anything can be posted.</div>`;
  }
}

$("#redraft").addEventListener("click", draftLog);
$("#loadSample").addEventListener("click", async () => {
  const ok = await loadSamplePhoto("default");
  if (!ok) return;
  const fd = new FormData();
  fd.append("image", state.selectedFile, "sample_log_shift_b.jpg");
  const r0 = await fetch("/api/lens/extract", { method: "POST", body: fd });
  if (r0.ok) { state.lastExtraction = await r0.json(); await draftLog(); }
});

async function approve(engineerApproved) {
  if (!state.lastDraft) return;
  const payload = {
    draft: state.lastDraft.draft,
    gate: state.lastDraft.gate,
    session_id: state.sessionId,
    engineer_approved: !!engineerApproved,
  };
  const r = await fetch("/api/log/approve", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await r.json();
  if (!r.ok) {
    $("#logMsg").innerHTML = `<div class="errbox"><b>${esc(data.error || "error")}</b><br>${esc(data.message || "")}</div>`;
  } else {
    const rec = data.record;
    $("#logMsg").innerHTML = `<div class="okbox"><b>Posted as ${esc(rec.id)}</b> · lane ${esc(rec.lane)} · ${esc(rec.approved_by)} · session ${esc(rec.session_id)}</div>`;
    toast("Posted to CMMS as " + rec.id + " · session " + rec.session_id + " attached to the row.");
    refreshApproved();
  }
}
$("#approve").addEventListener("click", () => approve(false));
$("#engineerApprove").addEventListener("click", () => approve(true));
$("#edit").addEventListener("click", () => toast("Sent to the maintenance engineer with a two-line diff. Technician's draft is not overwritten."));

async function refreshApproved() {
  try {
    const r = await fetch("/api/logs");
    const d = await r.json();
    const rows = d.rows || [];
    $("#approvedList").textContent = rows.length
      ? rows.slice(-8).map(x => `${x.id} · lane ${x.lane} · ${x.logbook_row.asset} ${x.logbook_row.code} · ${x.logbook_row.min} min · ${x.approved_by}`).join("\n")
      : "none yet";
  } catch (e) { /* server not running */ }
}

/* ============================================================
   03 · GUIDED REPAIR — deterministic state machine (unchanged from 1.x)
   ============================================================ */
const P = {
  n1: { type: "safety", label: "Safety gate", title: "Lock out, then confirm",
    body: "Controller in manual, servo off, fence closed, LOTO tag on the J2 axis. The coach will not advance until all four are confirmed — by voice, or by the controller tag.",
    checks: ["Controller in manual", "Servo off (drive disabled)", "Fence closed and locked", "LOTO tag on J2 axis"],
    guard: "gate: all four confirmed → n2   |   any missing → hold, no next action", next: "n2" },
  n2: { type: "ask", label: "Observe", title: "Release the J2 brake — does the arm hold or sag?",
    body: "Press the brake release and watch the arm for two seconds. This single answer decides the branch, so it is asked before any measurement.",
    options: [["Holds", "n3"], ["Sags", "n7"], ["Not sure", "n2b"]] },
  n2b: { type: "ask", label: "Closed question", title: "One more way to ask it",
    body: "An unclear answer gets one closed question, not a guess. If it is still unclear, the session escalates with what was heard so far.",
    options: [["Arm stays up as the brake opens", "n3"], ["Arm drops slowly as the brake opens", "n7"], ["Still not sure → escalate", "ESC"]] },
  n3: { type: "measure", label: "Measure", title: "24 V at CN-04, pins 3-4, during release",
    body: "Measure the brake supply at the connector while the brake is released. The value selects the branch.",
    unit: "V", guard: "guard: value < 22 V → n5 (relay)   |   value ≥ 22 V → n6 (coil)", nextRule: v => v < 22 ? "n5" : "n6" },
  n5: { type: "act", label: "Act", title: "Replace the brake relay (P/N 4-1120-A), then re-run the release test",
    body: "Low supply with a healthy fuse points at the relay contact, which is the part that failed three of the last five times on this robot. Replace, then re-test before closing.",
    guard: "part: 4-1120-A · lot scanned · safety class unchanged", next: "n9", allowSkip: true },
  n6: { type: "act", label: "Act", title: "Coil resistance out of spec — brake coil, not the relay",
    body: "Supply is correct, so the drop is downstream. Measure the J2 brake coil across the connector: specification 18–22 Ω. Outside it, the coil is the fault and the axis needs a brake change, which is a maintenance job, not a line-side repair.",
    guard: "guard: coil 18–22 Ω → n9 (log, no part)   |   outside → escalate to maintenance", next: "n9" },
  n7: { type: "act", label: "Act", title: "Sagging branch: encoder offset and overcurrent",
    body: "A sagging arm with the brake open is not a relay fault. The sheet walks encoder offset and drive overcurrent in five steps; the coach keeps the same session so nothing is asked twice.",
    guard: "branch: guard_sags · 5 nodes · same sheet", next: "n9" },
  n9: { type: "verify", label: "Verify", title: "Re-run the release test at J2",
    body: "The repair is not done until the observation that started it comes back normal.",
    options: [["Re-test passed", "n10"], ["Re-test failed → escalate", "ESC"]] },
  n10: { type: "close", label: "Close", title: "Repair closed — log entry drafted",
    body: "Eight fields are captured and staged. Nothing has been posted; the technician approves the entry in one press.", next: "LOG" },
  ESC: { type: "escalate", label: "Escalate", title: "Handed to a person, with everything attached",
    body: "The session stops here. The team leader's handset receives the procedure version, the node reached, every measurement, and the documents cited — so the repair continues instead of restarting.", next: null }
};

let S = { node: "n1", slots: {}, trail: [], started: false, sid: null, done: {} };

function startSession() {
  S = { node: "n1", slots: {}, trail: [], started: true, sid: "SV-" + Math.random().toString(36).slice(2, 7).toUpperCase(), done: {} };
  state.sessionId = S.sid;
  const sidEl = $("#sid"); if (sidEl) sidEl.textContent = S.sid;
  drawSteps(); drawNode(); drawTrace();
  if ($("#lanePill")) { /* lane pill is owned by the log draft */ }
}

function drawSteps() {
  const box = $("#steps"); box.innerHTML = "";
  const cur = S.node;
  const labels = { n1: "Safety gate · LOTO", n2: "Observe · hold or sag", n2b: "Closed question", n3: "Measure · 24 V at CN-04",
    n5: "Act · relay", n6: "Act · coil", n7: "Act · encoder", n9: "Verify · re-test", n10: "Close · log draft", ESC: "Escalate" };
  const order = S.trail.length ? S.trail.map(t => t.node).concat([cur]) : [cur];
  order.forEach((id, i) => {
    const n = P[id]; if (!n) return;
    const isCur = id === cur && i === order.length - 1;
    const rec = S.trail[i] || {};
    const st = document.createElement("div");
    st.className = "step on" + (i < order.length - 1 ? " done" : "");
    const line = isCur ? "<span style='color:var(--teal)'>now</span>" : esc(rec.slot || "recorded");
    st.innerHTML = `<div class="rail2"><div class="knob"></div>${i < order.length - 1 ? '<div class="bar2"></div>' : ''}</div>
      <div class="body"><div class="lbl">${labels[id] || n.label} · ${id}</div>
      <div class="q" style="font-size:12.8px;${isCur ? "" : "color:var(--muted)"}">${line}</div></div>`;
    box.appendChild(st);
  });
}

function drawNode() {
  const id = S.node, n = P[id];
  $("#nodeid").textContent = id + " · " + n.type;
  const box = $("#node");
  const cls = n.type === "safety" ? "nodecard safety" : (n.type === "escalate" ? "nodecard stop" : "nodecard");
  let inner = `<div class="${cls}"><h3>${esc(n.title)}</h3><p>${esc(n.body)}</p>`;

  if (n.type === "safety") {
    inner += n.checks.map((c, i) => `<label class="check"><input type="checkbox" data-c="${i}"><span>${esc(c)}</span></label>`).join("");
    inner += `<div class="guard" style="margin-top:12px">${esc(n.guard)}</div>
      <div class="choices"><button class="btn primary" id="go" disabled>Confirm all four →</button>
      <button class="btn ghost" id="bystop">Cannot confirm — stop</button></div>`;
  } else if (n.type === "ask" || n.type === "verify") {
    inner += `<div class="choices">` + (n.options || [["Continue", n.next]]).map(([t, tgt]) =>
      `<button class="btn ${tgt === "ESC" ? "danger" : ""}" data-go="${tgt}">${esc(t)}</button>`).join("") + `</div>`;
  } else if (n.type === "close") {
    inner += `<div class="choices"><button class="btn primary" data-golog="1">Open the log draft</button></div>`;
  } else if (n.type === "measure") {
    inner += `<div class="meas"><input id="mv" placeholder="0.0" inputmode="decimal"><span>V measured at CN-04</span></div>
      <div class="guard">${esc(n.guard)}</div>
      <div class="choices"><button class="btn primary" id="mgo">Record</button></div>`;
  } else if (n.type === "act") {
    inner += `<div class="guard">${esc(n.guard)}</div><div class="choices">
      <button class="btn primary" data-go="${n.next}" data-slot="action: ${id === "n5" ? "relay 4-1120-A replaced" : (id === "n6" ? "coil measured, in spec" : "encoder offset checked")}">Done — continue</button>
      ${n.allowSkip ? `<button class="btn ghost" data-skip="1">I already replaced it</button>` : ""}
      <button class="btn danger" data-go="ESC">Something is wrong — escalate</button></div>`;
  } else if (n.type === "escalate") {
    inner += `<div class="guard">sent: procedure TS-51-AL412 v2.1 · node ${S.trail.length ? S.trail[S.trail.length - 1].node : "n1"} · 1 measurement · 1 citation</div>
      <div class="choices"><button class="btn" id="restart">Start a new session</button><button class="btn ghost" data-golog="1">Open the log draft</button></div>`;
  }
  inner += `</div>`;
  box.innerHTML = inner;

  if (n.type === "safety") {
    $$("#node input[type=checkbox]").forEach(cb => cb.addEventListener("change", () => {
      const all = $$("#node input[type=checkbox]").every(c => c.checked);
      $("#go").disabled = !all;
      S.slots.checks = all ? "all four confirmed" : "partial";
    }));
    const g = $("#go"); if (g) g.addEventListener("click", () => advance("n2", "isolation confirmed", "gate passed · n1 → n2"));
    const bs = $("#bystop"); if (bs) bs.addEventListener("click", () => escalate("stop — safety gate not confirmed"));
  }
  if (n.type === "measure") {
    $("#mgo").addEventListener("click", () => {
      const v = parseFloat($("#mv").value);
      if (isNaN(v)) { $("#mv").focus(); return; }
      const tgt = n.nextRule(v);
      const rule = v < 22 ? "19.4 V < 22 V → relay branch" : `${v} V ≥ 22 V → coil branch`;
      advance(tgt, `volts: ${v}`, `guard evaluated: ${rule}`);
    });
  }
  $$("#node [data-go]").forEach(b => b.addEventListener("click", () => {
    const t = b.dataset.go;
    if (t === "ESC") return escalate("worker chose to escalate");
    let slot = b.dataset.slot || "";
    if (id === "n2") slot = t === "n2b" ? "brake: unclear" : (b.textContent.indexOf("Holds") > -1 ? "brake: holds" : "brake: sags");
    if (id === "n2b") slot = "brake: " + (b.textContent.indexOf("stays up") > -1 ? "holds" : "sags");
    if (id === "n9") slot = "verify: " + (t === "n10" ? "passed" : "failed");
    advance(t, slot, "node advanced → " + t);
  }));
  $$("#node [data-skip]").forEach(b => b.addEventListener("click", () => {
    S.slots.skipped = "relay already replaced";
    advance("n9", "part: relay (from scan) · marked skipped", "skip recorded: step 4 not re-done");
  }));
  const golog = $("#node [data-golog]");
  if (golog) golog.addEventListener("click", () => go("log"));
  const rs = $("#restart"); if (rs) rs.addEventListener("click", startSession);
  drawTrace();
}

function advance(to, slot, note) {
  if (!S.started) startSession();
  S.trail.push({ node: S.node, slot, note });
  if (slot) S.slots[S.node] = slot;
  S.node = to;
  drawSteps(); drawNode();
  if (to === "n10") toast("Repair closed. 8 fields staged for the CMMS order and the logbook row — nothing posted yet.");
}
function escalate(why) {
  S.trail.push({ node: S.node, slot: "call: " + why, note: "two-path escalation" });
  S.node = "ESC"; drawSteps(); drawNode();
  toast("Escalated to the team leader's handset: procedure version, node, measurement, citations.");
}
$("#stop").addEventListener("click", () => escalate("stop word"));

function drawTrace() {
  const t = $("#rtrace");
  if (!S.started) { t.textContent = "nothing recorded yet"; return; }
  const lines = S.trail.map((x, i) => `<span class="c">${String(i + 1).padStart(2, "0")}</span> <span class="k">${x.node}</span>  <span class="v">${esc(x.slot || "—")}</span>\n     <span class="c">${esc(x.note || "")}</span>`);
  t.innerHTML = `<span class="k">session</span> <span class="v">${S.sid}</span>\n<span class="k">procedure</span> <span class="v">TS-51-AL412 Rev 2.1</span>\n\n` + (lines.join("\n\n") || "waiting");
  $("#audit").innerHTML = `<span class="k">session_id</span>   <span class="v">${S.sid}</span>
<span class="k">procedure</span>    <span class="v">TS-51-AL412 Rev 2.1</span>
<span class="k">nodes</span>        <span class="v">${S.trail.length} transitions</span>
<span class="k">citations</span>    <span class="v">WI-51-07 Rev C · AL-TAB Rev 2.1</span>
<span class="k">consent</span>      <span class="v">transcript: not kept (default)</span>
<span class="k">worker</span>       <span class="c">not recorded — no field in the schema</span>
<span class="k">posting</span>      <span class="v">awaiting technician approval</span>`;
}

/* ============================================================
   05 · GOVERNANCE — ask it to rank operators (hits /api/ask)
   ============================================================ */
$("#gask").addEventListener("click", async () => {
  const q = ($("#gq").value || "").trim();
  if (!q) return;
  const out = $("#gout");
  out.innerHTML = `<span class="muted" style="font-size:12px">asking…</span>`;
  try {
    const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q }) });
    const d = await r.json();
    if (!r.ok) { out.innerHTML = `<div class="errbox"><b>${esc(d.error || "error")}</b><br>${esc(d.message || "")}</div>`; return; }
    if (d.abstain_reason === "schema_refusal") {
      out.innerHTML = `<div class="abstain" style="border-left-color:var(--blue);background:#0B1620;border-color:#1D3345">
        <b style="color:#8FC2EC">Refused — the field does not exist.</b>
        <p style="margin:8px 0 0;font-size:13.6px;line-height:1.6">${esc(d.answer)}</p>
        <div class="cite"><span class="tag grey">event: SCHEMA_REFUSAL</span><span class="tag grey">no model call</span><span class="tag grey">${esc(d.mode)}</span></div>
      </div>`;
    } else {
      out.innerHTML = `<div class="answer"><div class="bubble">${esc(d.answer)}</div>
        <div class="cite"><span class="tag amber">${esc(d.abstain_reason || (d.answered ? "answered" : "abstain"))}</span><span class="tag grey">${esc(d.mode)}</span></div></div>`;
    }
  } catch (e) {
    out.innerHTML = `<div class="errbox">API server not reachable.</div>`;
  }
});

/* ---------------- language chips ---------------- */
$$("#langs button").forEach(b => b.addEventListener("click", () => {
  $$("#langs button").forEach(x => x.classList.remove("on"));
  b.classList.add("on");
  $("#sl").textContent = { ko: "Korean", vi: "Vietnamese", en: "English" }[b.dataset.l];
}));

/* ---------------- boot ---------------- */
refreshHealth();
refreshApproved();
startSession();

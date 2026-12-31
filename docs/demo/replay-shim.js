/* ============================================================
   ShiftVoice 2.0 — static replay preview (GitHub Pages).
   The same console (web/) runs here with no server: this shim intercepts
   /api/* and answers from transcript.json, which was recorded from the
   Flask service in replay mode. Every response is mode="replay" — no API
   call is made and no key exists on this page.
   The full live path is in the repository: python -m server.app
   ============================================================ */
(function () {
  const realFetch = window.fetch.bind(window);
  const transcript = realFetch("transcript.json").then(r => r.json());
  const rows = []; // approved rows for this page session (in memory only)

  function json(status, body) {
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  }
  function norm(q) { return String(q || "").trim().toLowerCase(); }
  const WORKER_RE = /operator|slowest|worker|rank|productiv|생산성|누가|비교/i;

  function variantForLane(lane) {
    return lane === "C" ? "conflict" : lane === "B" ? "low" : "default";
  }

  async function handleApi(path, opts) {
    const T = await transcript;
    opts = opts || {};
    const method = String(opts.method || "GET").toUpperCase();

    if (path.endsWith("/api/health")) return json(200, T.health);

    if (path.endsWith("/api/sample-image")) return realFetch("sample_log_shift_b.jpg");

    if (path.endsWith("/api/ask") && method === "POST") {
      const body = JSON.parse(opts.body || "{}");
      const q = norm(body.question);
      let res = T.ask[q];
      if (!res) {
        if (WORKER_RE.test(q)) {
          res = Object.values(T.ask).find(r => r && r.abstain_reason === "schema_refusal");
        }
        if (!res) res = T.ask_default;
        res = Object.assign({}, res, { question: body.question });
      }
      return json(200, res);
    }

    if (path.endsWith("/api/lens/extract")) {
      let variant = "default";
      const fd = opts.body;
      if (fd && typeof fd.get === "function") variant = fd.get("sample") || "default";
      if (!T.lens[variant]) variant = "default";
      return json(200, T.lens[variant]);
    }

    if (path.endsWith("/api/log/draft") && method === "POST") {
      const body = JSON.parse(opts.body || "{}");
      const lane = ((body.extraction || {}).gate || {}).lane || "A";
      return json(200, T.draft[variantForLane(lane)]);
    }

    if (path.endsWith("/api/log/approve") && method === "POST") {
      const body = JSON.parse(opts.body || "{}");
      const lane = (body.gate || {}).lane || "A";
      const variant = variantForLane(lane);
      const who = body.engineer_approved ? "engineer" : "tech";
      let entry = T.approve[variant + ":" + who];
      if (lane === "C" && who === "engineer") entry = T.approve["conflict:tech"]; // never postable from the floor
      if (!entry) entry = T.approve["default:tech"];
      const out = JSON.parse(JSON.stringify(entry.body));
      if (entry.status === 200 && out.record) {
        out.record.session_id = body.session_id || out.record.session_id;
        rows.push(out.record);
      }
      return json(entry.status, out);
    }

    if (path.endsWith("/api/logs")) return json(200, { rows: rows.slice(-20) });

    return json(404, { error: "not_found", message: "no such endpoint (static preview)" });
  }

  window.fetch = function (input, opts) {
    const raw = typeof input === "string" ? input : (input && input.url) || "";
    try {
      const u = new URL(raw, location.href);
      if (u.pathname.indexOf("/api/") !== -1) return handleApi(u.pathname, opts);
    } catch (e) { /* fall through */ }
    return realFetch(input, opts);
  };

  document.addEventListener("DOMContentLoaded", function () {
    const bar = document.createElement("div");
    bar.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:9999;background:#0d1b26;color:#9fd3e6;border-top:1px solid #1d3345;font:12px/1.5 ui-monospace,monospace;padding:6px 12px;text-align:center";
    bar.textContent = "Static replay preview (GitHub Pages) — recorded responses, no API call, no key on this page. Code, tests and the live Nebius Token Factory path: github.com/absz991013-blip/shiftvoice";
    document.body.appendChild(bar);
  });
})();

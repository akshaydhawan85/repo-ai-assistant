(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  let repoId = null;
  const session = Math.random().toString(36).slice(2, 12);
  let token = "";

  async function api(path, body) {
    const headers = body ? { "Content-Type": "application/json" } : {};
    if (token) headers["Authorization"] = "Bearer " + token;
    const res = await fetch(path, { method: body ? "POST" : "GET", headers, body: body ? JSON.stringify(body) : undefined });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) { $("token").hidden = false; throw new Error("This server needs an API token."); }
    if (!res.ok) throw new Error(data.error || "Request failed (" + res.status + ")");
    return data;
  }

  const status = (msg) => { $("status").textContent = msg || ""; };

  function addMessage(who, text, citations) {
    const wrap = document.createElement("div"); wrap.className = "msg";
    const w = document.createElement("div"); w.className = "who"; w.textContent = who;
    const t = document.createElement("div"); t.className = "text"; t.textContent = text;   // text only: never HTML
    wrap.append(w, t);
    if (citations && citations.length) {
      const c = document.createElement("div"); c.className = "cites";
      citations.forEach((ci) => {
        const b = document.createElement("button"); b.type = "button"; b.className = "cite";
        b.textContent = "[" + ci.n + "] " + ci.path + ":" + ci.start + "-" + ci.end;
        b.addEventListener("click", () => showSnippet(ci));
        c.append(b);
      });
      wrap.append(c);
    }
    $("log").append(wrap); $("log").scrollTop = $("log").scrollHeight;
  }

  async function showSnippet(ci) {
    try {
      const q = new URLSearchParams({ repo_id: repoId, path: ci.path, start: ci.start, end: ci.end });
      const s = await api("/api/snippet?" + q);
      $("viewer-title").textContent = s.path + ":" + s.start + "-" + s.end;
      const pre = $("viewer-code"); pre.textContent = "";
      s.lines.forEach((line, i) => {
        const n = document.createElement("span"); n.className = "ln"; n.textContent = String(s.start + i);
        pre.append(n, document.createTextNode(line + "\n"));
      });
    } catch (e) { status(e.message); }
  }

  function showOverview(o) {
    const langs = Object.entries(o.languages).map(([k, v]) => k + " " + v).join(", ");
    let text = o.root + ": " + o.files + " files, " + o.lines + " lines, " + o.chunks + " searchable chunks. " + langs + ".";
    if (o.entry_points.length) text += " Entry points: " + o.entry_points.join(", ") + ".";
    if (o.redactions) text += " " + o.redactions + " secret(s) redacted.";
    if (o.secret_files_skipped) text += " " + o.secret_files_skipped + " secret file(s) skipped.";
    $("overview").textContent = text; $("overview").hidden = false;
  }

  $("index-btn").addEventListener("click", async () => {
    token = $("token").value.trim();
    const v = $("source").value.trim();
    if (!v) return status("Enter a folder path or a GitHub URL.");
    status("Indexing… (cloning can take a moment)"); $("index-btn").disabled = true;
    try {
      const info = await api("/api/index", /^https?:\/\//.test(v) ? { git_url: v } : { path: v });
      repoId = info.repo_id; showOverview(info);
      $("question").disabled = false; $("ask-btn").disabled = false; $("question").focus();
      status("Ready. Ask a question.");
    } catch (e) { status(e.message); } finally { $("index-btn").disabled = false; }
  });

  $("ask-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const q = $("question").value.trim(); if (!q || !repoId) return;
    $("question").value = ""; addMessage("You", q); $("ask-btn").disabled = true; status("Searching…");
    try {
      const r = await api("/api/ask", { repo_id: repoId, question: q, session_id: session });
      addMessage("Assistant (" + r.mode + ")", r.answer, r.citations); status("");
    } catch (e) { status(e.message); } finally { $("ask-btn").disabled = false; }
  });

  api("/health").then((h) => { $("mode").textContent = h.mode === "model" ? "model connected" : "offline mode"; })
    .catch(() => { $("mode").textContent = "server unreachable"; });
})();

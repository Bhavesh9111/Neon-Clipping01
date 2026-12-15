// Neon Clipping — single-page studio UI (vanilla ES module).
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtDur = (s) => {
  s = Math.max(0, Math.round(Number(s) || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}` : `${m}:${String(sec).padStart(2, "0")}`;
};
const fmtNum = (n) => (Number(n) >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : Number(n) >= 1e3 ? `${(n / 1e3).toFixed(1)}K` : String(n || 0));
const fmtBytes = (b) => (!b ? "—" : b > 1e9 ? `${(b / 1e9).toFixed(2)} GB` : b > 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.round(b / 1e3)} KB`);
const timeAgo = (ts) => {
  const d = Date.now() / 1000 - Number(ts || 0);
  if (!ts) return "just now";
  if (d < 60) return "just now";
  if (d < 3600) return `${Math.floor(d / 60)} min ago`;
  if (d < 86400) return `${Math.floor(d / 3600)} h ago`;
  return new Date(ts * 1000).toLocaleDateString();
};
const ICONS = {
  grid: '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  trend: '<path d="m3 17 6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
  spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M18 6l-2.5 2.5M8.5 15.5 6 18"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
  download: '<path d="M12 4v11"/><path d="m7 11 5 5 5-5"/><path d="M5 20h14"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-2.9 1.2V21a2 2 0 1 1-4 0v-.1A1.7 1.7 0 0 0 7 19.4a1.7 1.7 0 0 0-1.9.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1A1.7 1.7 0 0 0 3 15H3a2 2 0 1 1 0-4h.1A1.7 1.7 0 0 0 4.6 7a1.7 1.7 0 0 0-.3-1.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1A1.7 1.7 0 0 0 9 3h0a2 2 0 1 1 4 0v.1A1.7 1.7 0 0 0 15 4.6a1.7 1.7 0 0 0 1.9-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1A1.7 1.7 0 0 0 21 9v0a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 4-6 8-6s8 2 8 6"/>',
  refresh: '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v5h-5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  play: '<path d="M8 5v14l11-7z"/>',
  trash: '<path d="M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13"/>',
  edit: '<path d="M4 20h4l10-10-4-4L4 16z"/><path d="M14 6l4 4"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8"/>',
  upload: '<path d="M12 20V9"/><path d="m7 13 5-5 5 5"/><path d="M5 4h14"/>',
  check: '<path d="m5 13 4 4L19 7"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
};
function icon(name) {
  const path = ICONS[name] || ICONS.grid;
  return `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${path}</svg>`;
}

// ── state + api ────────────────────────────────────────────────────────────
const state = {
  me: null,
  projects: [],
  videos: [],
  clips: [],
  jobs: {},
  events: {},
  ws: null,
  settings: null,
  server: null,
  view: "",
  params: [],
  onJob: null,
  pollTimer: null,
};

async function api(path, options = {}) {
  const opts = { credentials: "same-origin", headers: { "Content-Type": "application/json" }, ...options };
  if (opts.body && typeof opts.body !== "string" && !(opts.body instanceof FormData)) opts.body = JSON.stringify(opts.body);
  if (opts.body instanceof FormData) delete opts.headers["Content-Type"];
  const res = await fetch(`/api${path}`, opts);
  const text = await res.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { detail: text }; }
  if (!res.ok) throw new Error(data.detail || data.message || `Request failed (${res.status})`);
  return data;
}

function toast(message, kind = "") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), kind === "error" ? 7000 : 4200);
}

function modal(html) {
  const wrap = $("#modal");
  wrap.innerHTML = `<div class="modal-card">${html}</div>`;
  wrap.classList.remove("hidden");
  wrap.onclick = (e) => { if (e.target === wrap) closeModal(); };
  return wrap;
}
function closeModal() { $("#modal").classList.add("hidden"); $("#modal").innerHTML = ""; }

// ── auth ───────────────────────────────────────────────────────────────────
let authMode = "login";
function bindAuth() {
  $$(".auth-tab").forEach((tab) => tab.addEventListener("click", () => {
    authMode = tab.dataset.auth;
    $$(".auth-tab").forEach((t) => t.classList.toggle("active", t === tab));
    $$("[data-only='register']").forEach((el) => el.classList.toggle("hidden", authMode !== "register"));
    $("#auth-submit").textContent = authMode === "register" ? "Create account" : "Sign in";
    $("input[name=password]").autocomplete = authMode === "register" ? "new-password" : "current-password";
    $("#auth-error").textContent = "";
  }));
  $("#auth-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = new FormData(e.target);
    const body = Object.fromEntries(form.entries());
    $("#auth-submit").disabled = true;
    $("#auth-error").textContent = "";
    try {
      const path = authMode === "register" ? "/auth/register" : "/auth/login";
      const data = await api(path, { method: "POST", body });
      state.me = data.user;
      await enterApp();
    } catch (err) {
      $("#auth-error").textContent = err.message;
    } finally {
      $("#auth-submit").disabled = false;
    }
  });
  $("#forgot-btn").addEventListener("click", async () => {
    const email = $("input[name=email]").value.trim();
    if (!email) return toast("Type your email first.", "error");
    try {
      const data = await api("/auth/password/forgot", { method: "POST", body: { email } });
      $("#auth-note").textContent = data.message;
    } catch (err) { toast(err.message, "error"); }
  });
}

// ── boot + shell ───────────────────────────────────────────────────────────
async function boot() {
  $$("[data-icon]").forEach((el) => { el.innerHTML = icon(el.dataset.icon); });
  bindAuth();
  const params = new URLSearchParams(location.search);
  if (params.get("login") === "error") toast(`Google sign-in failed (${params.get("reason") || "unknown"}).`, "error");
  try {
    const data = await api("/auth/me");
    $("#google-btn").classList.toggle("hidden", !data.server?.google_login);
    if (!data.server?.google_login) $("#auth-note").textContent = "Google sign-in is not configured. Email sign-in works.";
    if (data.user) {
      state.me = data.user;
      state.server = data.server;
      await enterApp();
    } else {
      $("#boot").classList.add("hidden");
      $("#auth").classList.remove("hidden");
    }
  } catch {
    $("#boot").classList.add("hidden");
    $("#auth").classList.remove("hidden");
  }
}

async function enterApp() {
  $("#boot").classList.add("hidden");
  $("#auth").classList.add("hidden");
  $("#shell").classList.remove("hidden");
  renderUserChip();
  connectWs();
  await Promise.all([loadSettings().catch(() => {}), pollJobs()]);
  window.addEventListener("hashchange", route);
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[href^='#/']");
    if (a) { /* default hash navigation */ }
  });
  $("#refresh-btn").addEventListener("click", () => { loadJobs(true); route(true); });
  if (!location.hash) location.hash = "#/dashboard";
  route();
}

function renderUserChip() {
  const me = state.me || {};
  const initials = (me.name || me.email || "NC").split(/[\s@]/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  $("#user-chip").innerHTML = `
    ${me.avatar_url ? `<img src="${esc(me.avatar_url)}" alt="" onerror="this.remove()" />` : `<span class="avatar">${esc(initials)}</span>`}
    <span>${esc(me.name || me.email || "")}</span>`;
  $("#user-chip").onclick = () => { location.hash = "#/profile"; };
}

function connectWs() {
  try {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    state.ws = new WebSocket(`${proto}://${location.host}/api/ws`);
    state.ws.onmessage = (event) => {
      let msg;
      try { msg = JSON.parse(event.data); } catch { return; }
      if (msg.type === "job.update") onJobUpdate(msg.job);
      if (msg.type === "job.log") onJobLog(msg);
    };
    state.ws.onclose = () => setTimeout(connectWs, 4000);
  } catch { /* polling still works */ }
}

let pollTimer = null;
async function loadJobs(force = false) {
  try {
    const data = await api("/jobs?limit=12");
    (data.jobs || []).forEach((j) => { if (!state.jobs[j.id] || j.status !== "running") state.jobs[j.id] = { ...state.jobs[j.id], ...j }; });
    renderAgentCard();
  } catch { /* ignore */ }
}
function pollJobs() {
  loadJobs();
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    if (state.activeJobs?.size) {
      for (const id of state.activeJobs) {
        try {
          const data = await api(`/jobs/${id}`);
          onJobUpdate(data.job);
          if (data.job.events) state.events[id] = data.job.events;
        } catch { /* ignore */ }
      }
    }
  }, 2500);
}

const STAGES = ["Video discovered", "Analyzing", "Transcribing", "Finding highlights", "Generating clips", "Adding subtitles", "Rendering", "Ready to edit"];
function stageIndex(job) {
  if (!job) return -1;
  const s = (job.stage || "").toLowerCase();
  if (job.status === "done") return STAGES.length - 1;
  if (/render|export|packing/.test(s)) return 6;
  if (/subtitle|caption/.test(s)) return 5;
  if (/clip|highlight|scor/.test(s)) return 4;
  if (/transcri|speech|language/.test(s)) return 2;
  if (/download|reading|analys|prepar/.test(s)) return 1;
  return 0;
}
function onJobUpdate(job) {
  if (!job) return;
  const prev = state.jobs[job.id] || {};
  state.jobs[job.id] = { ...prev, ...job };
  if (job.status === "running" || job.status === "queued") {
    state.activeJobs = state.activeJobs || new Set();
    state.activeJobs.add(job.id);
  } else if (state.activeJobs) {
    state.activeJobs.delete(job.id);
  }
  renderAgentCard();
  if (state.onJob) state.onJob(job);
  if (job.status === "done" && prev.status && prev.status !== "done") {
    toast(`${job.title || "Job"} finished.`, "success");
    if (state.view === "dashboard" || state.view === "projects" || state.view === "project") route(true);
  }
  if (job.status === "error" && prev.status !== "error") {
    toast(`${job.title || "Job"} failed: ${job.error || "unknown error"}`, "error");
  }
}
function onJobLog(msg) {
  (state.events[msg.job_id] = state.events[msg.job_id] || []).push({ ts: msg.ts, level: msg.level, message: msg.message });
  if (state.onLog) state.onLog(msg);
}

function renderAgentCard() {
  const jobs = Object.values(state.jobs);
  const active = jobs.find((j) => j.status === "running") || jobs.find((j) => j.status === "queued");
  const dot = $("#agent-card .pulse");
  const line = $("#agent-line");
  const fill = $("#agent-fill");
  if (active) {
    dot.classList.add("busy");
    line.textContent = `${active.stage || active.title} · ${Math.round((active.progress || 0) * 100)}%`;
    fill.style.width = `${Math.round((active.progress || 0) * 100)}%`;
  } else {
    dot.classList.remove("busy");
    line.textContent = "Idle — ready for a new job";
    fill.style.width = "0%";
  }
}

// ── router ─────────────────────────────────────────────────────────────────
const TITLES = {
  dashboard: ["Dashboard", "Your clipping workspace"],
  discover: ["Discover videos", "Find videos by topic"],
  trending: ["Trending topics", "Verified charts and AI recommendations"],
  create: ["Create clips", "Paste a link and generate clips"],
  animation: ["Animation Studio", "Generate animated shorts from an idea"],
  projects: ["My projects", "Clip sets, versions and exports"],
  project: ["Project", "Clips, previews and versions"],
  editor: ["Video editor", "Trim, captions, effects, export"],
  exports: ["Export history", "Rendered files and subtitles"],
  settings: ["Settings", "Defaults for new clips"],
  profile: ["Profile", "Account and usage"],
};

async function route(force = false) {
  const hash = location.hash.replace(/^#\//, "") || "dashboard";
  const [name, ...params] = hash.split("/");
  if (!force && state.view === name && JSON.stringify(state.params) === JSON.stringify(params)) return;
  state.view = name;
  state.params = params;
  state.onJob = null;
  state.onLog = null;
  $$("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.route === (name === "project" ? "projects" : name)));
  const [title, sub] = TITLES[name] || TITLES.dashboard;
  $("#page-title").textContent = title;
  $("#page-sub").textContent = sub;
  const view = $("#view");
  view.innerHTML = `<div class="empty">Loading…</div>`;
  try {
    if (name === "dashboard") await viewDashboard(view);
    else if (name === "animation") await viewAnimation(view);
    else if (name === "discover") await viewDiscover(view);
    else if (name === "trending") await viewTrending(view);
    else if (name === "create") await viewCreate(view);
    else if (name === "projects") await viewProjects(view);
    else if (name === "project") await viewProject(view, params[0]);
    else if (name === "editor") await viewEditor(view, params[0]);
    else if (name === "exports") await viewExports(view);
    else if (name === "settings") await viewSettings(view);
    else if (name === "profile") await viewProfile(view);
    else view.innerHTML = `<div class="empty">Page not found.</div>`;
  } catch (err) {
    view.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
  }
  window.scrollTo({ top: 0 });
}

// ── dashboard ──────────────────────────────────────────────────────────────
async function viewAnimation(root) {
  let story = null;
  root.innerHTML = `
    <div class="card stack">
      <div class="card-head"><div><h3>AI Animation Studio</h3><p class="card-sub">Enter an idea, generate storyboard, and render MP4.</p></div></div>
      <form id="anim-form" class="stack">
        <label class="field"><span>Story / Video Idea</span><input name="topic" placeholder="e.g. Why the ocean is salty (stickman explainer)" required /></label>
        <div class="grid cols-3">
          <label class="field"><span>Style</span><select name="style"><option value="stickman">Stickman 2D/3D</option><option value="cartoon">Cartoon</option><option value="minimal">Minimal Explainer</option></select></label>
          <label class="field"><span>Aspect</span><select name="aspect"><option value="9:16">9:16</option><option value="16:9">16:9</option><option value="1:1">1:1</option></select></label>
          <label class="field"><span>Scenes</span><select name="scenes"><option>3</option><option selected>4</option><option>6</option></select></label>
        </div>
        <button class="btn primary" type="submit">Generate Story & Storyboard</button>
      </form>
      <div id="anim-board" class="stack"></div>
    </div>`;
  $("#anim-form").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const board = $("#anim-board");
    board.innerHTML = `<div class="empty">Generating story & storyboard…</div>`;
    try {
      const res = await api("/animation/story", { method: "POST", body: { topic: f.get("topic"), style: f.get("style"), scenes: Number(f.get("scenes")) } });
      story = res.story;
      board.innerHTML = `
        <div class="card flat"><strong>${esc(story.title)}</strong> · <span class="tiny muted">${esc(story.character?.name || "Hero")} (${esc(story.character?.style || "")})</span></div>
        ${(story.scenes || []).map((s) => `<div class="card flat"><div class="tiny muted">Scene ${s.scene_number} · ${s.duration}s · ${esc(s.camera)}</div><div>${esc(s.narration)}</div></div>`).join("")}
        <button class="btn primary" id="anim-render">Render & Download MP4</button>`;
      $("#anim-render").onclick = async () => {
        $("#anim-render").disabled = true;
        $("#anim-render").textContent = "Rendering MP4…";
        try {
          const out = await api("/animation/render", { method: "POST", body: { story, aspect: f.get("aspect") } });
          const a = document.createElement("a");
          a.href = out.download_url;
          a.download = out.metadata?.filename || "animation.mp4";
          document.body.appendChild(a); a.click(); a.remove();
          toast("Animation rendered & downloading!", "ok");
        } catch (err) { toast(err.message, "error"); }
        $("#anim-render").disabled = false;
        $("#anim-render").textContent = "Render & Download MP4";
      };
    } catch (err) { board.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
  };
}
async function viewDashboard(root) {
  const data = await api("/dashboard");
  state.projects = data.projects;
  const activeJobs = [...data.queue, ...(data.recent_jobs || [])];
  const active = activeJobs.find((j) => j.status === "running") || activeJobs.find((j) => j.status === "queued");
  root.innerHTML = `
    <div class="grid cols-4">
      ${statCard("Videos analysed", data.stats.videos, "trend")}
      ${statCard("Clips generated", data.stats.clips, "spark")}
      ${statCard("Completed exports", data.stats.exports, "download")}
      ${statCard("Projects", data.stats.projects, "folder")}
    </div>
    <div class="grid" style="grid-template-columns: minmax(0,1.45fr) minmax(0,1fr); align-items:start;">
      <div class="card">
        <div class="card-head">
          <div><h3>Live automation</h3><p class="card-sub">Every stage below is reported by the server.</p></div>
          <span class="badge ${active ? "cyan" : "grey"}">${active ? "Running" : "Idle"}</span>
        </div>
        <div id="live-body">${active ? liveJobHtml(active) : `<div class="empty">No job is running. Start one from Create clips.</div>`}</div>
      </div>
      <div class="card">
        <div class="card-head"><h3>Processing queue</h3><span class="badge grey">${data.queue.length}</span></div>
        ${data.queue.length ? `<div class="list">${data.queue.map(jobRow).join("")}</div>` : `<div class="empty">Queue is empty.</div>`}
      </div>
    </div>
    <div class="grid" style="grid-template-columns: minmax(0,1.6fr) minmax(0,1fr); align-items:start;">
      <div class="card">
        <div class="card-head"><h3>Recent projects</h3><a class="btn ghost small" href="#/projects">View all</a></div>
        ${data.projects.length ? `<div class="list">${data.projects.map(projectRow).join("")}</div>` : `<div class="empty">No projects yet. Paste a YouTube link to start.</div>`}
      </div>
      <div class="card">
        <div class="card-head"><h3>Completed exports</h3><a class="btn ghost small" href="#/exports">History</a></div>
        ${data.exports.length ? `<div class="list">${data.exports.map(exportRow).join("")}</div>` : `<div class="empty">Nothing exported yet.</div>`}
      </div>
    </div>
    <div class="grid cols-2">
      <div class="card">
        <div class="card-head"><div><h3>AI recommendations</h3><p class="card-sub">Topic suggestions. Not measured trending data.</p></div></div>
        <div class="list">
          ${data.recommendations.map((r) => `
            <div class="list-item">
              <div class="grow"><div class="item-title">${esc(r.topic)}</div><div class="item-meta"><span>${esc(r.category)}</span><span class="badge grey">AI suggestion</span></div></div>
              <button class="btn small" data-topic="${esc(r.topic)}">Discover</button>
            </div>`).join("")}
        </div>
      </div>
      <div class="card">
        <div class="card-head"><h3>Languages in your clips</h3></div>
        ${data.languages.length ? `<div class="list">${data.languages.map((l) => `
          <div class="list-item"><div class="grow"><div class="item-title">${esc(l.language === "hi" ? "Hindi (Devanagari)" : l.language === "hinglish" ? "Hinglish (Roman)" : l.language)}</div></div><span class="badge violet">${l.count} clips</span></div>`).join("")}</div>`
      : `<div class="empty">No clips yet.</div>`}
      </div>
    </div>`;
  $$("[data-topic]", root).forEach((btn) => btn.addEventListener("click", () => {
    location.hash = `#/discover?topic=${encodeURIComponent(btn.dataset.topic)}`;
  }));
  bindProjectActions(root);
  state.onJob = (job) => {
    if (!active || job.id !== active.id) return;
    const box = $("#live-body");
    if (box) box.innerHTML = liveJobHtml(job, state.events[job.id]);
    renderAgentCard();
  };
  state.onLog = (msg) => {
    const box = $("#live-log");
    if (box) box.insertAdjacentHTML("beforeend", logLine(msg));
  };
}
function statCard(label, value, iconName) {
  return `<div class="card stat"><div class="lbl">${label}</div><div class="num">${fmtNum(value)}</div><div class="muted tiny" style="margin-top:6px">${icon(iconName)}</div></div>`;
}
function jobRow(job) {
  return `<div class="list-item">
    <span class="badge ${job.status === "running" ? "cyan" : "grey"}">${esc(job.status)}</span>
    <div class="grow"><div class="item-title">${esc(job.title || job.kind)}</div><div class="item-meta"><span>${esc(job.stage)}</span></div></div>
    <span class="tiny muted">${Math.round((job.progress || 0) * 100)}%</span>
  </div>`;
}
function projectRow(p) {
  return `<div class="list-item" data-project="${p.id}">
    <img class="thumb" loading="lazy" src="${esc(p.video?.thumbnail || "")}" alt="" onerror="this.style.visibility='hidden'" />
    <div class="grow"><div class="item-title">${esc(p.title)}</div>
      <div class="item-meta"><span>${p.clips} clips</span><span>${p.video ? esc(p.video.channel || "") : ""}</span><span>${timeAgo(p.updated_at)}</span></div></div>
    <a class="btn small" href="#/project/${p.id}">Open</a>
  </div>`;
}
function exportRow(e) {
  return `<div class="list-item">
    <span class="badge green">${esc(e.preset)}</span>
    <div class="grow"><div class="item-title">${esc(e.label)}</div><div class="item-meta"><span>${fmtBytes(e.size_bytes)}</span><span>${timeAgo(e.created_at)}</span></div></div>
    <a class="btn small" href="/api/exports/${e.id}/file" download>Download</a>
  </div>`;
}
function liveJobHtml(job, events) {
  const active = stageIndex(job);
  const list = STAGES.map((name, i) => {
    const cls = job.status === "done" || i < active ? "done" : i === active ? "active" : "";
    return `<div class="stage ${cls}"><span class="dot">${cls === "done" ? "✓" : ""}</span>${name}<span class="time">${i < active || job.status === "done" ? "done" : i === active ? `${Math.round((job.progress || 0) * 100)}%` : "waiting"}</span></div>`;
  }).join("");
  return `
    <div class="between" style="margin-bottom:12px">
      <div><strong style="font-size:14px">${esc(job.title || job.kind)}</strong><div class="card-sub">${esc(job.stage)} · started ${timeAgo(job.created_at)}</div></div>
      <div class="row">
        ${(job.status === "running" || job.status === "queued") ? `<button class="btn danger small" onclick="stopJob('${esc(job.id)}')">Stop</button>` : ""}
        <span class="badge ${job.status === "error" || job.status === "cancelled" ? "red" : job.status === "done" ? "green" : "cyan"}">${esc(job.status)}</span>
      </div>
    </div>
    <div class="progress" style="margin-bottom:14px"><div style="width:${Math.round((job.progress || 0) * 100)}%"></div></div>
    <div class="pipeline">${list}</div>
    ${job.error ? `<p class="small" style="color:var(--red);margin-top:12px">${esc(job.error)}</p>` : ""}
    <div class="logs" id="live-log">${(events || []).slice(-60).map(logLine).join("") || "<div>Waiting for log output…</div>"}</div>`;
}
function logLine(msg) {
  const t = new Date((msg.ts || Date.now() / 1000) * 1000).toLocaleTimeString();
  return `<div class="${esc(msg.level || "info")}"><span class="t">${t}</span>${esc(msg.message)}</div>`;
}

// ── discover ───────────────────────────────────────────────────────────────
async function viewDiscover(root) {
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const preset = params.get("topic") || "";
  const topics = (await api("/topics")).topics;
  root.innerHTML = `
    <div class="card">
      <div class="card-head"><div><h3>Find videos by topic</h3><p class="card-sub">Public YouTube videos that match your topic, ranked by relevance.</p></div></div>
      <form id="discover-form" class="row" style="align-items:flex-end">
        <label class="field grow"><span>Topic</span><input type="text" name="topic" placeholder="e.g. Artificial Intelligence" value="${esc(preset)}" /></label>
        <label class="field" style="width:150px"><span>Results</span>
          <select name="limit"><option>6</option><option selected>8</option><option>12</option><option>16</option></select>
        </label>
        <button class="btn primary" type="submit">${icon("search")} Discover</button>
      </form>
      <div class="row" style="margin-top:14px" id="topic-chips">
        ${topics.map((t) => `<button class="chip clickable" data-chip="${esc(t.topic)}">${esc(t.topic)}</button>`).join("")}
      </div>
    </div>
    <div id="discover-results"><div class="empty">Enter a topic or pick a suggestion.</div></div>
    <div class="card hidden" id="analyse-panel">
      <div class="card-head"><div><h3>Generate clips</h3><p class="card-sub" id="analyse-target"></p></div><button class="btn ghost small" id="analyse-close">Close</button></div>
      ${analyseOptionsHtml()}
    </div>`;
  const form = $("#discover-form");
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const topic = form.topic.value.trim();
    if (!topic) return toast("Enter a topic.", "error");
    await runDiscover(topic, form.limit.value);
  });
  $$("[data-chip]", root).forEach((chip) => chip.addEventListener("click", () => { form.topic.value = chip.dataset.chip; runDiscover(chip.dataset.chip, 8); }));
  $("#analyse-close").onclick = () => $("#analyse-panel").classList.add("hidden");
  bindAnalysePanel();
  if (preset) runDiscover(preset, 8);
}

async function runDiscover(topic, limit) {
  const box = $("#discover-results");
  box.innerHTML = `<div class="empty">Searching YouTube for “${esc(topic)}”…</div>`;
  try {
    const data = await api("/discover", { method: "POST", body: { topic, limit: Number(limit) } });
    if (!data.videos.length) {
      box.innerHTML = `<div class="empty">No videos found. Try another topic.</div>`;
      return;
    }
    box.innerHTML = `
      <div class="between"><p class="small muted">${esc(data.note)}</p><span class="badge ${data.verified ? "green" : "amber"}">${data.verified ? "Verified metrics" : "Recommendations only"}</span></div>
      <div class="video-grid">${data.videos.map(discoverCard).join("")}</div>`;
    $$("[data-pick]", box).forEach((btn) => btn.addEventListener("click", () => {
      const video = data.videos.find((v) => v.youtube_id === btn.dataset.pick);
      openAnalyse({ url: video.url, title: video.title, thumbnail: video.thumbnail, channel: video.channel, duration: video.duration });
    }));
  } catch (err) {
    box.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
  }
}
function discoverCard(v) {
  return `<div class="video-card">
    <div class="cover">
      ${v.thumbnail ? `<img src="${esc(v.thumbnail)}" alt="" loading="lazy" />` : ""}
      <span class="dur">${fmtDur(v.duration)}</span>
    </div>
    <div class="body">
      <div class="title">${esc(v.title)}</div>
      <div class="item-meta"><span>${esc(v.channel || "")}</span>${v.view_count ? `<span>${fmtNum(v.view_count)} views</span>` : ""}</div>
      <p class="tiny muted">${esc(v.why || "")}</p>
      <button class="btn small primary" data-pick="${esc(v.youtube_id)}">${icon("spark")} Generate clips</button>
    </div>
  </div>`;
}

// ── trending ───────────────────────────────────────────────────────────────
async function viewTrending(root) {
  root.innerHTML = `<div class="empty">Loading trending data…</div>`;
  const data = await api("/trending?region=IN");
  root.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div><h3>Trending on YouTube (India)</h3><p class="card-sub">${esc(data.note)}</p></div>
        <button class="btn ghost small" id="trend-refresh">${icon("refresh")} Refresh</button>
      </div>
      ${data.verified_videos.length ? `<div class="video-grid">${data.verified_videos.map((v) => `
        <div class="video-card">
          <div class="cover">${v.thumbnail ? `<img src="${esc(v.thumbnail)}" loading="lazy" alt="" />` : ""}<span class="dur">${fmtDur(v.duration)}</span></div>
          <div class="body">
            <div class="title">${esc(v.title)}</div>
            <div class="item-meta"><span>${esc(v.channel)}</span><span>${fmtNum(v.view_count)} views</span></div>
            <div class="row"><span class="badge green">Verified</span><button class="btn small" data-url="${esc(v.url)}" data-title="${esc(v.title)}">Generate clips</button></div>
          </div>
        </div>`).join("")}</div>`
      : `<div class="empty">No verified trending chart. Set <span class="mono">YOUTUBE_API_KEY</span> on the server to load the official most-popular list.</div>`}
    </div>
    <div class="card">
      <div class="card-head"><div><h3>AI topic recommendations</h3><p class="card-sub">Rotated daily. These are suggestions from a category model, not measured trends.</p></div></div>
      <div class="grid cols-3">
        ${data.topics.map((t) => `<div class="card flat">
          <div class="between"><span class="badge violet">${esc(t.category)}</span><span class="badge grey">AI</span></div>
          <h3 style="margin-top:10px">${esc(t.topic)}</h3>
          <p class="tiny muted" style="margin:6px 0 12px">${esc(t.why)}</p>
          <div class="row"><button class="btn small" data-topic="${esc(t.topic)}">Discover videos</button></div>
        </div>`).join("")}
      </div>
    </div>`;
  $("#trend-refresh").onclick = () => route(true);
  $$("[data-topic]", root).forEach((b) => b.onclick = () => { location.hash = `#/discover?topic=${encodeURIComponent(b.dataset.topic)}`; });
  $$("[data-url]", root).forEach((b) => b.onclick = () => {
    location.hash = "#/create";
    setTimeout(() => openAnalyse({ url: b.dataset.url, title: b.dataset.title }), 120);
  });
}

// ── create ─────────────────────────────────────────────────────────────────
function analyseOptionsHtml() {
  const s = state.settings || {};
  return `
    <div class="grid cols-3">
      <label class="field"><span>Clips to generate</span>
        <select name="clip_count">${[2, 3, 4, 5, 6, 8, 10].map((n) => `<option ${Number(s.clip_count) === n ? "selected" : ""}>${n}</option>`).join("")}</select>
      </label>
      <label class="field"><span>Clip length</span>
        <select name="duration_preset">
          <option value="15-30" ${s.duration_preset === "15-30" ? "selected" : ""}>15–30 seconds</option>
          <option value="30-60" ${s.duration_preset === "30-60" ? "selected" : ""}>30–60 seconds</option>
          <option value="60-90" ${s.duration_preset === "60-90" ? "selected" : ""}>60–90 seconds</option>
          <option value="custom" ${s.duration_preset === "custom" ? "selected" : ""}>Custom range</option>
        </select>
      </label>
      <label class="field"><span>Subtitle language</span>
        <select name="language_mode">
          <option value="auto" ${s.language_mode === "auto" ? "selected" : ""}>Detect automatically</option>
          <option value="hi" ${s.language_mode === "hi" ? "selected" : ""}>Hindi (Devanagari)</option>
          <option value="hinglish" ${s.language_mode === "hinglish" ? "selected" : ""}>Hinglish (Roman)</option>
          <option value="en" ${s.language_mode === "en" ? "selected" : ""}>English</option>
          <option value="none" ${s.language_mode === "none" ? "selected" : ""}>No subtitles</option>
        </select>
      </label>
    </div>
    <div class="grid cols-2 hidden" id="custom-range">
      <label class="field"><span>Minimum seconds</span><input type="number" name="min_len" min="5" max="170" value="20" /></label>
      <label class="field"><span>Maximum seconds</span><input type="number" name="max_len" min="10" max="180" value="60" /></label>
    </div>
    <div class="row" style="margin-top:4px">
      <button class="btn primary" id="analyse-run">${icon("spark")} Analyse and generate clips</button>
      <span class="tiny muted">The AI transcribes in the spoken language. Captions are never forced into English.</span>
    </div>`;
}
function bindAnalysePanel() {
  const panel = $("#analyse-panel");
  if (!panel) return;
  const preset = panel.querySelector("[name=duration_preset]");
  preset?.addEventListener("change", () => $("#custom-range")?.classList.toggle("hidden", preset.value !== "custom"));
  $("#analyse-run")?.addEventListener("click", startAnalysis);
}

async function viewCreate(root) {
  root.innerHTML = `
    <div class="grid" style="grid-template-columns: minmax(0,1fr) minmax(0,1fr); align-items:start">
      <div class="card">
        <div class="card-head"><div><h3>Paste a YouTube link</h3><p class="card-sub">YouTube links and public uploads only. No access controls are bypassed.</p></div></div>
        <form id="url-form" class="stack">
          <label class="field"><span>Video URL</span>
            <input type="url" name="url" placeholder="https://www.youtube.com/watch?v=…" required />
          </label>
          <div class="row"><button class="btn primary" type="submit">${icon("search")} Read video info</button>
          </div>
        </form>
        <div id="url-result" style="margin-top:14px"></div>
      </div>
      <div class="card">
        <div class="card-head"><div><h3>How the engine works</h3><p class="card-sub">Real stages, real output.</p></div></div>
        <div class="pipeline">
          ${STAGES.map((s, i) => `<div class="stage ${i === 0 ? "active" : ""}"><span class="dot"></span>${s}</div>`).join("")}
        </div>
        <p class="help" style="margin-top:12px">Words come from YouTube's caption track when the video has one. Otherwise the server needs faster-whisper installed. Subtitles are written in the language that is spoken, with the active word highlighted.</p>
      </div>
    </div>
    <div class="card hidden" id="analyse-panel">
      <div class="card-head"><div><h3>Generate clips</h3><p class="card-sub" id="analyse-target"></p></div><button class="btn ghost small" id="analyse-close">Close</button></div>
      ${analyseOptionsHtml()}
    </div>
    <div class="card hidden" id="job-panel">
      <div class="card-head"><div><h3>Processing</h3><p class="card-sub">This panel updates from the server, not from a timer.</p></div></div>
      <div id="job-live"></div>
    </div>`;
  $("#url-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const url = e.target.url.value.trim();
    const box = $("#url-result");
    box.innerHTML = `<div class="empty">Reading video info…</div>`;
    try {
      const data = await api("/videos/resolve", { method: "POST", body: { url } });
      box.innerHTML = resolveCardHtml(data.video);
      openAnalyse(data.video);
    } catch (err) {
      box.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  });
  $("#analyse-close").onclick = () => $("#analyse-panel").classList.add("hidden");
  bindAnalysePanel();
  if (location.hash.includes("?url=")) {
    const url = decodeURIComponent(location.hash.split("?url=")[1]);
    $("#url-form").url.value = url;
    $("#url-form").dispatchEvent(new Event("submit"));
  }
}
function resolveCardHtml(v) {
  return `<div class="list-item">
    ${v.thumbnail ? `<img class="thumb" src="${esc(v.thumbnail)}" alt="" />` : ""}
    <div class="grow">
      <div class="item-title">${esc(v.title)}</div>
      <div class="item-meta"><span>${esc(v.channel || "")}</span><span>${fmtDur(v.duration)}</span>
        <span class="badge ${v.captions ? "green" : "amber"}">${v.captions ? "Caption track" : "No captions"}</span></div>
    </div>
  </div>`;
}
let analyseTarget = null;
function openAnalyse(video) {
  analyseTarget = video;
  const panel = $("#analyse-panel");
  if (!panel) return;
  panel.classList.remove("hidden");
  $("#analyse-target").textContent = `${video.title || ""} ${video.channel ? "· " + video.channel : ""}`;
  panel.scrollIntoView({ behavior: "smooth", block: "center" });
}
async function startAnalysis() {
  if (!analyseTarget) return toast("Pick a video first.", "error");
  const panel = $("#analyse-panel");
  const body = {
    url: analyseTarget.url,
    video_id: analyseTarget.id,
    clip_count: Number(panel.querySelector("[name=clip_count]").value),
    duration_preset: panel.querySelector("[name=duration_preset]").value,
    language_mode: panel.querySelector("[name=language_mode]").value,
    min_len: Number(panel.querySelector("[name=min_len]")?.value || 20),
    max_len: Number(panel.querySelector("[name=max_len]")?.value || 60),
  };
  $("#analyse-run").disabled = true;
  try {
    const data = await api("/analyze", { method: "POST", body });
    toast("Analysis started.", "success");
    showJobPanel(data.job);
  } catch (err) {
    toast(err.message, "error");
    $("#analyse-run").disabled = false;
  }
}
async function stopJob(jobId) {
  try {
    const data = await api(`/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
    $("#job-live").innerHTML = liveJobHtml(data.job, state.events[jobId]);
    toast("Process stopped", "info");
  } catch (err) { toast(err.message, "error"); }
}
function showJobPanel(job) {
  const panel = $("#job-panel");
  panel.classList.remove("hidden");
  $("#job-live").innerHTML = liveJobHtml(job, []);
  panel.scrollIntoView({ behavior: "smooth", block: "center" });
  state.onJob = (j) => {
    if (j.id !== job.id) return;
    $("#job-live").innerHTML = liveJobHtml(j, state.events[j.id]);
    if (j.status === "done") {
      location.hash = `#/project/${j.result.project_id}`;
    }
  };
  state.onLog = (msg) => {
    if (msg.job_id !== job.id) return;
    $("#live-log")?.insertAdjacentHTML("beforeend", logLine(msg));
  };
}

// ── projects ───────────────────────────────────────────────────────────────
async function viewProjects(root) {
  const data = await api("/projects");
  state.projects = data.projects;
  root.innerHTML = `
    <div class="between">
      <p class="small muted">${data.projects.length} project(s). Rename, open or delete.</p>
      <a class="btn primary small" href="#/create">${icon("plus")} New project</a>
    </div>
    <div class="grid cols-2" id="project-grid">
      ${data.projects.length ? data.projects.map((p) => `
        <div class="card">
          <div class="between">
            <div><h3>${esc(p.title)}</h3><p class="card-sub">${p.clips} clips · ${timeAgo(p.updated_at)}</p></div>
            <span class="badge violet">${esc(p.status)}</span>
          </div>
          <div class="row" style="margin-top:14px">
            <a class="btn small primary" href="#/project/${p.id}">Open</a>
            <button class="btn small" data-rename="${p.id}" data-title="${esc(p.title)}">Rename</button>
            <button class="btn small danger" data-delete="${p.id}">${icon("trash")} Delete</button>
          </div>
        </div>`).join("") : `<div class="empty">No projects yet. Go to Create clips.</div>`}
    </div>`;
  bindProjectActions(root);
}
function bindProjectActions(root) {
  $$("[data-rename]", root).forEach((btn) => btn.onclick = () => {
    const wrap = modal(`<h3>Rename project</h3>
      <label class="field"><span>Project name</span><input type="text" id="rename-input" value="${esc(btn.dataset.title)}" /></label>
      <div class="row" style="justify-content:flex-end"><button class="btn ghost" id="cancel">Cancel</button><button class="btn primary" id="save">Save</button></div>`);
    wrap.querySelector("#cancel").onclick = closeModal;
    wrap.querySelector("#save").onclick = async () => {
      try {
        await api(`/projects/${btn.dataset.rename}`, { method: "PATCH", body: { title: wrap.querySelector("#rename-input").value } });
        closeModal(); toast("Project renamed.", "success"); route(true);
      } catch (err) { toast(err.message, "error"); }
    };
  });
  $$("[data-delete]", root).forEach((btn) => btn.onclick = async () => {
    const wrap = modal(`<h3>Delete this project?</h3><p class="muted small">The clips and its edits are removed. Exported files stay in Export history.</p>
      <div class="row" style="justify-content:flex-end"><button class="btn ghost" id="cancel">Cancel</button><button class="btn danger" id="yes">Delete</button></div>`);
    wrap.querySelector("#cancel").onclick = closeModal;
    wrap.querySelector("#yes").onclick = async () => {
      try { await api(`/projects/${btn.dataset.delete}`, { method: "DELETE" }); closeModal(); toast("Project deleted."); route(true); }
      catch (err) { toast(err.message, "error"); }
    };
  });
}

async function viewProject(root, projectId) {
  if (!projectId) { root.innerHTML = `<div class="empty">Choose a project.</div>`; return; }
  const data = await api(`/projects/${projectId}`);
  const p = data.project;
  const clips = p.clip_list;
  root.innerHTML = `
    <div class="between">
      <div>
        <h3>${esc(p.title)}</h3>
        <p class="card-sub">${p.video_detail ? esc(p.video_detail.channel) + " · " + fmtDur(p.video_detail.duration) : ""} · ${clips.length} clips · ${esc(p.video_detail?.language_label || "")}</p>
      </div>
      <div class="row">
        <button class="btn small" id="rename-project">Rename</button>
        <a class="btn small ghost" href="#/projects">All projects</a>
        <button class="btn primary small" id="export-all">${icon("download")} Export all (ZIP)</button>
      </div>
    </div>
    ${clips.length ? `<div class="clip-grid">${clips.map(clipCard).join("")}</div>` : `<div class="empty">No clips in this project.</div>`}
    <div class="card hidden" id="export-panel"><div class="card-head"><div><h3>Export</h3><p class="card-sub" id="export-sub"></p></div></div><div id="export-live"></div></div>`;
  $("#rename-project").onclick = () => {
    const wrap = modal(`<h3>Rename project</h3><label class="field"><span>Name</span><input id="rn" value="${esc(p.title)}" /></label>
      <div class="row" style="justify-content:flex-end"><button class="btn ghost" id="c">Cancel</button><button class="btn primary" id="s">Save</button></div>`);
    wrap.querySelector("#c").onclick = closeModal;
    wrap.querySelector("#s").onclick = async () => { await api(`/projects/${p.id}`, { method: "PATCH", body: { title: wrap.querySelector("#rn").value } }); closeModal(); route(true); };
  };
  $("#export-all").onclick = () => startExport(clips.map((c) => c.id), p.id, true);
  bindClipCards(root, p.id);
}
function clipCard(clip) {
  const videoId = clip.video_id;
  return `<div class="clip-card" data-clip="${clip.id}">
    <div class="preview">
      <video preload="metadata" src="/api/videos/${videoId}/media#t=${clip.start.toFixed(2)}" data-start="${clip.start}" data-end="${clip.end}" muted playsinline></video>
      <div class="subtitle-overlay"><span data-sub></span></div>
      <span class="badge violet" style="position:absolute;top:8px;left:8px">${esc(clip.language || "auto")}</span>
      <span class="badge grey" style="position:absolute;top:8px;right:8px">v${clip.version}</span>
    </div>
    <div class="body">
      <div class="item-title">${esc(clip.title)}</div>
      <div class="item-meta"><span>${fmtDur(clip.duration)}</span><span class="score">◆ ${Math.round(clip.score)} score</span></div>
      <p class="tiny muted">${esc(clip.reason || "")}</p>
      <div class="row">
        <button class="btn small" data-play="${clip.id}">${icon("play")} Preview</button>
        <a class="btn small primary" href="#/editor/${clip.id}">${icon("edit")} Edit</a>
        <button class="btn small" data-dup="${clip.id}">${icon("copy")} Copy</button>
        <button class="btn small" data-export="${clip.id}">Export</button>
      </div>
    </div>
  </div>`;
}
function bindClipCards(root, projectId) {
  $$(".clip-card", root).forEach((card) => {
    const video = card.querySelector("video");
    if (!video) return;
    const start = Number(video.dataset.start), end = Number(video.dataset.end);
    const clipId = card.dataset.clip;
    const sub = card.querySelector("[data-sub]");
    video.addEventListener("loadedmetadata", () => { video.currentTime = start; });
    video.addEventListener("timeupdate", () => {
      if (video.currentTime > end || video.currentTime < start - 0.2) video.currentTime = start;
      const words = (state.clipWords && state.clipWords[clipId]) || [];
      const local = video.currentTime - start;
      const active = words.filter((w) => w.start <= local + 0.05 && w.end >= local);
      if (sub) sub.textContent = active.map((w) => w.text).join(" ");
    });
  });
  $$("[data-play]", root).forEach((btn) => btn.onclick = async (e) => {
    const card = e.target.closest(".clip-card");
    const video = card.querySelector("video");
    if (!state.clipWords) state.clipWords = {};
    if (!state.clipWords[btn.dataset.play]) {
      try { const d = await api(`/clips/${btn.dataset.play}`); state.clipWords[btn.dataset.play] = d.clip.words || []; } catch { state.clipWords[btn.dataset.play] = []; }
    }
    if (video.paused) { video.play().catch(() => toast("Click again to allow playback.")); } else video.pause();
  });
  $$("[data-dup]", root).forEach((btn) => btn.onclick = async () => {
    try { await api(`/clips/${btn.dataset.dup}/duplicate`, { method: "POST" }); toast("Clip copied as a new version."); route(true); }
    catch (err) { toast(err.message, "error"); }
  });
  $$("[data-export]", root).forEach((btn) => btn.onclick = () => startExport([btn.dataset.export], projectId, false));
}

function startExport(clipIds, projectId, zip) {
  const panel = $("#export-panel");
  const quality = (state.settings?.quality || "1080p");
  if (!panel) return toast("Open a project to export.", "error");
  panel.classList.remove("hidden");
  panel.scrollIntoView({ behavior: "smooth" });
  $("#export-sub").textContent = `${clipIds.length} clip(s) at ${quality}`;
  $("#export-live").innerHTML = `<div class="empty">Starting export…</div>`;
  api("/exports", { method: "POST", body: { clip_ids: clipIds, quality, include_srt: true, zip, project_id: projectId } })
    .then(({ job }) => {
      $("#export-live").innerHTML = liveJobHtml(job, []);
      state.onJob = (j) => {
        if (j.id !== job.id) return;
        $("#export-live").innerHTML = liveJobHtml(j, state.events[j.id]) + exportLinks(j);
      };
      state.onLog = (msg) => { if (msg.job_id === job.id) $("#live-log")?.insertAdjacentHTML("beforeend", logLine(msg)); };
    })
    .catch((err) => { $("#export-live").innerHTML = `<div class="empty">${esc(err.message)}</div>`; });
}
function exportLinks(job) {
  if (job.status !== "done") return "";
  const exports = job.result?.exports || [];
  const zip = job.result?.zip;
  return `<div class="row" style="margin-top:14px">
    ${exports.map((e) => `<a class="btn small primary" href="/api/exports/${e.id}/file" download>${icon("download")} ${esc(e.label.slice(0, 28))}</a>`).join("")}
    ${zip ? `<a class="btn small" href="${zip}" download>${icon("download")} Download ZIP</a>` : ""}
    <a class="btn small ghost" href="#/exports">Export history</a>
  </div>`;
}

// ── editor ─────────────────────────────────────────────────────────────────
const EDITOR_TABS = ["Video", "Captions", "Audio", "Overlays", "Export"];
let editorState = null;

async function viewEditor(root, clipId) {
  if (!clipId) {
    const data = await api("/clips");
    root.innerHTML = `<div class="card"><div class="card-head"><div><h3>Choose a clip to edit</h3><p class="card-sub">All clips in your projects.</p></div></div>
      ${data.clips.length ? `<div class="list">${data.clips.map((c) => `
        <div class="list-item"><div class="grow"><div class="item-title">${esc(c.title)}</div>
        <div class="item-meta"><span>${fmtDur(c.duration)}</span><span>${esc(c.language)}</span><span>v${c.version}</span></div></div>
        <a class="btn small primary" href="#/editor/${c.id}">Open editor</a></div>`).join("")}</div>`
      : `<div class="empty">No clips yet. Create some first.</div>`}
    </div>`;
    return;
  }
  const { clip } = await api(`/clips/${clipId}`);
  editorState = { clip, tab: "Video", words: [...(clip.words || [])], edit: { ...(clip.edit || {}) }, playing: false };
  const videoId = clip.video_id;
  root.innerHTML = `
    <div class="editor">
      <div class="stack" style="gap:14px">
        <div class="stage-preview">
          <div class="frame" id="frame">
            <video id="editor-video" src="/api/videos/${videoId}/media" preload="metadata" playsinline></video>
            <div class="subtitle-overlay" id="editor-subs"><span></span></div>
          </div>
          <div class="editor-bar">
            <button class="btn small" id="play-btn">${icon("play")} Play</button>
            <span class="mono" id="time-label">0:00 / ${fmtDur(clip.duration)}</span>
            <span class="grow"></span>
            <span class="badge cyan">${esc(clip.language || "auto")}</span>
            <span class="badge grey">v${clip.version}</span>
            <button class="btn small" id="save-btn">Save</button>
          </div>
        </div>
        <div class="timeline">
          <div class="ruler"><span>0:00</span><span>${fmtDur(clip.duration / 2)}</span><span>${fmtDur(clip.duration)}</span></div>
          <div>
            <div class="track-lbl">Subtitle timeline (drag the handles to retime)</div>
            <div class="track" id="sub-track" style="height:34px"></div>
          </div>
          <p class="help">The preview plays the source video between <span class="mono">${clip.start.toFixed(2)}s</span> and <span class="mono">${clip.end.toFixed(2)}s</span>. The burned-in result is produced on export.</p>
        </div>
        <div class="card">
          <div class="card-head"><div><h3>Clip details</h3><p class="card-sub">Title, hook and description used in exports.</p></div></div>
          <div class="grid cols-2">
            <label class="field"><span>Title</span><input id="clip-title" value="${esc(clip.title)}" /></label>
            <label class="field"><span>Hook</span><input id="clip-hook" value="${esc(clip.hook)}" /></label>
          </div>
          <label class="field" style="margin-top:12px"><span>Description</span><textarea id="clip-desc">${esc(clip.description)}</textarea></label>
          <div class="grid cols-3" style="margin-top:12px">
            <label class="field"><span>Start (s)</span><input type="number" id="clip-start" step="0.1" value="${clip.start}" /></label>
            <label class="field"><span>End (s)</span><input type="number" id="clip-end" step="0.1" value="${clip.end}" /></label>
            <div class="field"><span>Length</span><div class="mono" id="clip-length" style="padding-top:10px">${fmtDur(clip.duration)}</div></div>
          </div>
        </div>
      </div>
      <div class="side-panel">
        <div class="tabs" id="editor-tabs">${EDITOR_TABS.map((t) => `<button data-tab="${t}" class="${t === "Video" ? "active" : ""}">${t}</button>`).join("")}</div>
        <div id="editor-pane"></div>
      </div>
    </div>`;
  bindEditor(root);
}

function bindEditor(root) {
  const es = editorState;
  const video = $("#editor-video");
  const start = Number(es.clip.start), end = Number(es.clip.end);
  video.addEventListener("loadedmetadata", () => { video.currentTime = start; });
  video.addEventListener("timeupdate", () => {
    if (video.currentTime >= end || video.currentTime < start - 0.3) {
      video.currentTime = start;
    }
    const local = video.currentTime - start;
    $("#time-label").textContent = `${fmtDur(local)} / ${fmtDur(end - start)}`;
    const active = es.words.filter((w) => w.start <= local + 0.05 && w.end >= local);
    $("#editor-subs span").textContent = active.map((w) => w.text).join(" ");
    renderSubTimeline();
  });
  $("#play-btn").onclick = () => {
    if (video.paused) { video.play().catch(() => {}); $("#play-btn").innerHTML = `${icon("play")} Pause`; }
    else { video.pause(); $("#play-btn").innerHTML = `${icon("play")} Play`; }
  };
  $("#save-btn").onclick = saveClip;
  $$("#editor-tabs button").forEach((btn) => btn.onclick = () => {
    es.tab = btn.dataset.tab;
    $$("#editor-tabs button").forEach((b) => b.classList.toggle("active", b === btn));
    renderPane();
  });
  $("#clip-start").onchange = () => {
    const s = Number($("#clip-start").value), e = Number($("#clip-end").value);
    if (e - s < 1) { toast("End must be after start.", "error"); return; }
    es.clip.start = s; es.clip.end = e;
    $("#clip-length").textContent = fmtDur(e - s);
    renderSubTimeline();
  };
  $("#clip-end").onchange = () => $("#clip-start").onchange();
  renderPane();
  renderSubTimeline();
}
function renderSubTimeline() {
  const track = $("#sub-track");
  if (!track || !editorState) return;
  const dur = Math.max(0.1, editorState.clip.end - editorState.clip.start);
  track.innerHTML = editorState.words.map((w, i) => {
    const left = (w.start / dur) * 100;
    const width = Math.max(0.8, ((w.end - w.start) / dur) * 100);
    return `<div class="clipbar" style="left:${left.toFixed(2)}%;width:${width.toFixed(2)}%" title="${esc(w.text)} (${w.start.toFixed(2)}s)">${esc(w.text)}</div>`;
  }).join("");
}
function slider(label, key, min, max, step, value, unit = "") {
  return `<label class="field"><span>${label}: <b data-out="${key}">${value}</b>${unit}</span>
    <input type="range" data-range="${key}" min="${min}" max="${max}" step="${step}" value="${value}" /></label>`;
}
function renderPane() {
  const es = editorState;
  const pane = $("#editor-pane");
  const e = es.edit;
  const cap = e.captions || {};
  if (es.tab === "Video") {
    pane.innerHTML = `<div class="pane">
      <div class="field"><span>Aspect ratio</span>
        <div class="seg" data-seg="aspect">
          ${["9:16", "16:9", "1:1"].map((a) => `<button data-value="${a}" class="${(e.aspect || "9:16") === a ? "active" : ""}">${a}</button>`).join("")}
        </div>
      </div>
      <div class="grid cols-2">
        <label class="field"><span>Fit</span><select data-edit="fit">
          <option value="fill" ${(e.fit || "fill") === "fill" ? "selected" : ""}>Fill frame (crop)</option>
          <option value="blur" ${e.fit === "blur" ? "selected" : ""}>Blurred background</option>
        </select></label>
        <label class="field"><span>Filter</span><select data-edit="filter">
          ${["none", "cinematic", "vibrant", "noir", "warm", "cool"].map((f) => `<option value="${f}" ${(e.filter || "none") === f ? "selected" : ""}>${f}</option>`).join("")}
        </select></label>
      </div>
      <div class="grid cols-2">
        <label class="field"><span>Rotate</span><select data-edit="rotate">
          ${[0, 90, 180, 270].map((r) => `<option value="${r}" ${Number(e.rotate || 0) === r ? "selected" : ""}>${r}°</option>`).join("")}
        </select></label>
        <label class="field"><span>Zoom effect</span><select data-edit="zoom">
          ${[["none", "None"], ["slow", "Slow push"], ["punch", "Punch-in"]].map(([v, l]) => `<option value="${v}" ${(e.zoom || "none") === v ? "selected" : ""}>${l}</option>`).join("")}
        </select></label>
      </div>
      ${slider("Speed", "speed", 0.5, 2, 0.05, e.speed || 1, "×")}
      ${slider("Brightness", "brightness", -0.4, 0.4, 0.02, e.brightness || 0)}
      ${slider("Contrast", "contrast", 0.6, 1.8, 0.05, e.contrast || 1)}
      ${slider("Saturation", "saturation", 0, 2, 0.05, e.saturation || 1)}
      <div class="grid cols-2">
        ${slider("Fade in", "fade_in", 0, 3, 0.1, e.fade_in || 0, "s")}
        ${slider("Fade out", "fade_out", 0, 3, 0.1, e.fade_out || 0, "s")}
      </div>
      <label class="row small"><input type="checkbox" data-check="remove_silence" ${e.remove_silence ? "checked" : ""}/> Remove silence (auto cut pauses)</label>
      <p class="help">Crop, rotation and speed are applied at export. Smart reframing keeps the centre-top area, which suits talking-head videos.</p>
    </div>`;
  } else if (es.tab === "Captions") {
    pane.innerHTML = `<div class="pane">
      <label class="row small"><input type="checkbox" data-cap="enabled" ${cap.enabled !== false ? "checked" : ""}/> Burn subtitles into the video</label>
      <div class="grid cols-2">
        <label class="field"><span>Template</span><select data-cap="style">
          ${["mrbeast", "hormozi", "bold", "gta", "clean"].map((s) => `<option value="${s}" ${(cap.style || "mrbeast") === s ? "selected" : ""}>${s}</option>`).join("")}
        </select></label>
        <label class="field"><span>Font</span><select data-cap="font">
          <option value="">Noto Sans (default)</option>
          <option value="Noto Sans Devanagari">Noto Sans Devanagari</option>
        </select></label>
      </div>
      <div class="grid cols-2">
        <label class="field"><span>Text colour</span><input type="color" data-cap="color" value="${esc(cap.color || "#FFFFFF")}" /></label>
        <label class="field"><span>Highlight</span><input type="color" data-cap="highlight" value="${esc(cap.highlight || "#00E5FF")}" /></label>
      </div>
      ${slider("Size", "cap:size", 60, 160, 5, cap.size || 100, "%")}
      ${slider("Vertical position", "cap:position", 0.5, 0.92, 0.01, cap.position || 0.76)}
      ${slider("Outline", "cap:outline", 0, 10, 1, cap.outline ?? 4)}
      <label class="row small"><input type="checkbox" data-cap="background" ${cap.background ? "checked" : ""}/> Background box</label>
      <div class="between"><span class="small muted">${es.words.length} words (${esc(es.clip.language)})</span>
        <button class="btn small" id="retranscribe">${icon("refresh")} Re-transcribe</button></div>
      <div class="sub-list" id="sub-list">${es.words.map(subRow).join("") || `<div class="empty">No words. Re-transcribe if the model is installed.</div>`}</div>
    </div>`;
    $$("#sub-list [data-word]", pane).forEach((input) => input.onchange = () => {
      const i = Number(input.dataset.word);
      es.words[i].text = input.value;
    });
    $$("#sub-list [data-wstart], #sub-list [data-wend]", pane).forEach((input) => input.onchange = () => {
      const i = Number(input.dataset.wstart ?? input.dataset.wend);
      if (input.dataset.wstart) es.words[i].start = Math.max(0, Number(input.value));
      else es.words[i].end = Math.max(0.1, Number(input.value));
      renderSubTimeline();
    });
    $("#retranscribe").onclick = retranscribeClip;
  } else if (es.tab === "Audio") {
    pane.innerHTML = `<div class="pane">
      ${slider("Volume", "volume", 0, 2, 0.05, e.volume || 1)}
      <label class="row small"><input type="checkbox" data-check="mute" ${e.mute ? "checked" : ""}/> Mute original audio</label>
      <div class="card flat">
        <h3 style="font-size:13px">Background music</h3>
        <p class="help" style="margin:6px 0 10px">MP3, M4A, WAV, AAC or OGG, up to 30 MB.</p>
        <input type="file" id="music-input" accept="audio/*" class="small" />
        <div id="music-status" class="tiny muted" style="margin-top:8px">${e.music?.path ? "Music loaded" : "No music"}</div>
        ${slider("Music volume", "music:volume", 0, 0.6, 0.02, e.music?.volume || 0.18)}
      </div>
      <div class="grid cols-2">${slider("Audio fade in", "fade_in_a", 0, 3, 0.1, e.fade_in || 0, "s")}</div>
    </div>`;
    pane.querySelectorAll("[data-range=fade_in_a]").forEach((r) => r.dataset.range = "fade_in");
    $("#music-input").addEventListener("change", async (ev) => {
      const file = ev.target.files[0];
      if (!file) return;
      const form = new FormData();
      form.append("file", file);
      try {
        const data = await api("/assets/music", { method: "POST", body: form });
        editorState.edit.music = { ...(editorState.edit.music || {}), path: data.asset.path, volume: 0.18, fade_out: 1.5 };
        $("#music-status").textContent = `Music loaded: ${data.asset.name}`;
      } catch (err) { toast(err.message, "error"); }
    });
  } else if (es.tab === "Overlays") {
    pane.innerHTML = `<div class="pane">
      <h3 style="font-size:13px">Text overlays</h3>
      <div id="overlays">${(es.edit.text_overlays || []).map(overlayRow).join("") || `<p class="help">No overlays yet.</p>`}</div>
      <button class="btn small" id="add-overlay">${icon("plus")} Add text</button>
      <div class="card flat">
        <h3 style="font-size:13px">Watermark</h3>
        <label class="field" style="margin-top:8px"><span>Text</span><input data-wm="text" value="${esc(e.watermark?.text || "")}" placeholder="@yourhandle" /></label>
        <div class="grid cols-2" style="margin-top:8px">
          <label class="field"><span>Position</span><select data-wm="position">
            ${["top-left", "top-right", "bottom-left", "bottom-right", "center"].map((p) => `<option value="${p}" ${(e.watermark?.position || "top-right") === p ? "selected" : ""}>${p}</option>`).join("")}
          </select></label>
          <label class="field"><span>Opacity</span><input type="range" data-wm="opacity" min="0.1" max="1" step="0.05" value="${e.watermark?.opacity || 0.6}" /></label>
        </div>
      </div>
      <label class="row small"><input type="checkbox" data-check="progress_bar" ${e.progress_bar ? "checked" : ""}/> Progress bar at the bottom</label>
      <label class="row small"><input type="checkbox" data-check="smart_reframe" ${e.smart_reframe ? "checked" : ""}/> Smart reframe (centre on the speaker area)</label>
      <p class="help">Face detection is not available on this server, so reframing keeps the upper-centre area. Intro/outro text can be added as an overlay at 0:00.</p>
    </div>`;
    $("#add-overlay").onclick = () => {
      es.edit.text_overlays = [...(es.edit.text_overlays || []), { text: "New text", start: 0, end: 3, x: 0.5, y: 0.2, size: 54, color: "#FFFFFF" }];
      renderPane();
    };
    $$("[data-overlay]", pane).forEach((input) => input.onchange = () => {
      const i = Number(input.dataset.overlay);
      const key = input.dataset.key;
      const ov = es.edit.text_overlays[i];
      ov[key] = ["start", "end", "x", "y", "size"].includes(key) ? Number(input.value) : input.value;
      renderPane();
    });
    $$("[data-del-overlay]", pane).forEach((btn) => btn.onclick = () => {
      es.edit.text_overlays.splice(Number(btn.dataset.delOverlay), 1);
      renderPane();
    });
    $$("[data-wm]", pane).forEach((input) => input.onchange = () => {
      es.edit.watermark = { ...(es.edit.watermark || {}), [input.dataset.wm]: input.type === "range" ? Number(input.value) : input.value };
    });
  } else {
    const srv = state.server || {};
    pane.innerHTML = `<div class="pane">
      <div class="grid cols-2">
        <label class="field"><span>Resolution</span><select data-export="quality">
          ${["720p", "1080p", "4k"].map((q) => `<option value="${q}" ${(e.quality || state.settings?.quality || "1080p") === q ? "selected" : ""}>${q}</option>`).join("")}
        </select></label>
        <label class="field"><span>Frame rate</span><select data-export="fps">
          ${[24, 25, 30, 60].map((f) => `<option value="${f}" ${Number(e.fps || 30) === f ? "selected" : ""}>${f} fps</option>`).join("")}
        </select></label>
      </div>
      <label class="row small"><input type="checkbox" id="export-srt" checked /> Also write an .srt subtitle file</label>
      <button class="btn primary" id="render-btn">${icon("download")} Render and export MP4</button>
      <div class="help">Server: FFmpeg ready · fonts ${srv.font ? "ready" : "missing"} · transcription ${srv.transcription ? "ready" : "not installed"}.</div>
      <div id="render-live"></div>
      <div class="card flat">
        <h3 style="font-size:13px">Previous exports</h3>
        <div class="list" style="margin-top:8px">${(es.clip.exports || []).map((x) => `
          <div class="list-item"><div class="grow"><div class="item-title">${esc(x.label)}</div><div class="item-meta"><span>${esc(x.preset)}</span><span>${fmtBytes(x.size_bytes)}</span></div></div>
          <a class="btn small" href="/api/exports/${x.id}/file" download>Download</a></div>`).join("") || `<p class="help">No exports yet.</p>`}</div>
      </div>
    </div>`;
    $("#render-btn").onclick = renderClip;
  }
  bindPaneInputs();
}
function subRow(w, i) {
  return `<div class="sub-row">
    <input data-word="${i}" value="${esc(w.text)}" />
    <div class="sub-times">
      <input type="number" step="0.05" data-wstart="${i}" value="${Number(w.start).toFixed(2)}" />
      <input type="number" step="0.05" data-wend="${i}" value="${Number(w.end).toFixed(2)}" />
    </div>
  </div>`;
}
function overlayRow(o, i) {
  return `<div class="overlay-row">
    <div class="stack" style="gap:6px">
      <input value="${esc(o.text || "")}" data-overlay="${i}" data-key="text" />
      <div class="row" style="gap:6px">
        <input type="number" step="0.5" value="${o.start}" data-overlay="${i}" data-key="start" style="width:74px" />
        <input type="number" step="0.5" value="${o.end}" data-overlay="${i}" data-key="end" style="width:74px" />
        <input type="number" step="0.1" value="${o.y}" data-overlay="${i}" data-key="y" style="width:60px" title="vertical 0-1" />
        <input type="color" value="${esc(o.color || "#FFFFFF")}" data-overlay="${i}" data-key="color" style="width:44px;height:30px" />
      </div>
    </div>
    <button class="btn small danger" data-del-overlay="${i}">${icon("x")}</button>
  </div>`;
}
function bindPaneInputs() {
  const es = editorState;
  const pane = $("#editor-pane");
  pane.querySelectorAll("[data-edit]").forEach((input) => input.onchange = () => {
    es.edit[input.dataset.edit] = Number.isNaN(Number(input.value)) || input.type === "text" ? input.value : (input.tagName === "SELECT" && isNaN(Number(input.value)) ? input.value : Number(input.value));
    if (input.dataset.edit === "fit" || input.dataset.edit === "filter" || input.dataset.edit === "zoom") es.edit[input.dataset.edit] = input.value;
  });
  pane.querySelectorAll("[data-range]").forEach((input) => input.oninput = () => {
    const key = input.dataset.range;
    const value = Number(input.value);
    if (key.startsWith("cap:")) es.edit.captions = { ...(es.edit.captions || {}), [key.slice(4)]: value };
    else if (key.startsWith("music:")) es.edit.music = { ...(es.edit.music || {}), [key.slice(6)]: value };
    else es.edit[key] = value;
    const out = pane.querySelector(`[data-out="${key}"]`);
    if (out) out.textContent = value;
  });
  pane.querySelectorAll("[data-check]").forEach((input) => input.onchange = () => { es.edit[input.dataset.check] = input.checked; });
  pane.querySelectorAll("[data-cap]").forEach((input) => input.onchange = () => {
    es.edit.captions = { ...(es.edit.captions || {}), [input.dataset.cap]: input.type === "checkbox" ? input.checked : (isNaN(Number(input.value)) || input.type === "color" || input.tagName === "SELECT" ? input.value : Number(input.value)) };
  });
  pane.querySelectorAll("[data-export]").forEach((input) => input.onchange = () => {
    const key = input.dataset.export;
    es.edit[key] = key === "quality" ? input.value : Number(input.value);
  });
  pane.querySelectorAll("[data-seg]").forEach((seg) => seg.querySelectorAll("button").forEach((btn) => btn.onclick = () => {
    es.edit.aspect = btn.dataset.value;
    seg.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b === btn));
    const frame = $("#frame");
    frame.classList.toggle("horizontal", btn.dataset.value === "16:9");
    frame.classList.toggle("square", btn.dataset.value === "1:1");
  }));
}
async function saveClip() {
  const es = editorState;
  const body = {
    title: $("#clip-title").value,
    hook: $("#clip-hook").value,
    description: $("#clip-desc").value,
    start: Number($("#clip-start").value),
    end: Number($("#clip-end").value),
    words: es.words,
    edit: es.edit,
  };
  try {
    const data = await api(`/clips/${es.clip.id}`, { method: "PUT", body });
    es.clip = data.clip;
    toast("Clip saved.", "success");
    $("#time-label").textContent = `0:00 / ${fmtDur(data.clip.duration)}`;
  } catch (err) { toast(err.message, "error"); }
}
async function retranscribeClip() {
  const es = editorState;
  try {
    const data = await api(`/clips/${es.clip.id}/transcribe`, { method: "POST", body: { language: es.clip.language } });
    toast("Speech recognition started.", "success");
    const job = data.job;
    const box = $("#editor-pane");
    box.insertAdjacentHTML("afterbegin", `<div class="card flat" id="transcribe-live">${liveJobHtml(job, [])}</div>`);
    state.onJob = (j) => {
      if (j.id !== job.id) return;
      $("#transcribe-live").innerHTML = liveJobHtml(j, state.events[j.id]);
      if (j.status === "done") setTimeout(() => route(true), 900);
    };
  } catch (err) { toast(err.message, "error"); }
}
async function renderClip() {
  const es = editorState;
  const quality = $("#editor-pane [data-export=quality]")?.value || "1080p";
  es.edit.quality = quality;
  es.edit.fps = Number($("#editor-pane [data-export=fps]")?.value || 30);
  await saveClip();
  const srt = $("#export-srt")?.checked !== false;
  $("#render-btn").disabled = true;
  try {
    const data = await api("/exports", { method: "POST", body: { clip_ids: [es.clip.id], quality, include_srt: srt, project_id: es.clip.project_id } });
    const job = data.job;
    $("#render-live").innerHTML = liveJobHtml(job, []);
    state.onJob = (j) => {
      if (j.id !== job.id) return;
      $("#render-live").innerHTML = liveJobHtml(j, state.events[j.id]) + exportLinks(j);
      if (j.status === "done") {
        $("#render-btn").disabled = false;
        const first = (j.result?.exports || [])[0];
        if (first?.id) {
          const a = document.createElement("a");
          a.href = `/api/exports/${first.id}/file`;
          a.download = "";
          document.body.appendChild(a);
          a.click();
          a.remove();
          toast("Export complete — downloading MP4", "ok");
        }
      } else if (j.status === "error" || j.status === "cancelled") {
        $("#render-btn").disabled = false;
      }
    };
    state.onLog = (msg) => { if (msg.job_id === job.id) $("#live-log")?.insertAdjacentHTML("beforeend", logLine(msg)); };
  } catch (err) { toast(err.message, "error"); $("#render-btn").disabled = false; }
}

// ── exports ────────────────────────────────────────────────────────────────
async function viewExports(root) {
  const data = await api("/exports");
  root.innerHTML = `<div class="card">
    <div class="card-head"><div><h3>Export history</h3><p class="card-sub">${data.exports.length} file(s). Download MP4 and SRT directly — nothing is posted anywhere.</p></div></div>
    ${data.exports.length ? `<div style="overflow-x:auto"><table class="table">
      <thead><tr><th>Clip</th><th>Quality</th><th>Size</th><th>Duration</th><th>Created</th><th></th></tr></thead>
      <tbody>${data.exports.map((e) => `<tr>
        <td>${esc(e.label)}</td>
        <td><span class="badge violet">${esc(e.preset)}</span></td>
        <td>${fmtBytes(e.size_bytes)}</td>
        <td>${fmtDur(e.duration)}</td>
        <td class="muted">${timeAgo(e.created_at)}</td>
        <td class="row">
          <a class="btn small" href="/api/exports/${e.id}/file" download>MP4</a>
          ${e.has_srt ? `<a class="btn small" href="/api/exports/${e.id}/file?subtitle=true" download>SRT</a>` : ""}
          <button class="btn small danger" data-del="${e.id}">${icon("trash")}</button>
        </td></tr>`).join("")}</tbody></table></div>`
    : `<div class="empty">No exports yet. Render a clip from the editor.</div>`}
  </div>`;
  $$("[data-del]", root).forEach((btn) => btn.onclick = async () => {
    try { await api(`/exports/${btn.dataset.del}`, { method: "DELETE" }); toast("Export deleted."); route(true); }
    catch (err) { toast(err.message, "error"); }
  });
}

// ── settings ───────────────────────────────────────────────────────────────
async function loadSettings() {
  const data = await api("/settings");
  state.settings = data.settings;
  state.server = data.server;
  return data;
}
async function viewSettings(root) {
  const [data, aiProv, aiUse, hw] = await Promise.all([
    loadSettings(),
    api("/ai/providers").catch(() => ({ providers: {} })),
    api("/ai/usage").catch(() => ({ usage: {} })),
    api("/hardware").catch(() => ({ hardware: {} })),
  ]);
  const s = data.settings;
  const prov = aiProv.providers || {};
  const use = aiUse.usage || {};
  const h = hw.hardware || {};
  root.innerHTML = `
    <div class="grid" style="grid-template-columns: minmax(0,1.3fr) minmax(0,1fr); align-items:start">
      <form class="card stack" id="settings-form">
        <div class="card-head"><div><h3>Clipping defaults</h3><p class="card-sub">Used by new analyses and exports.</p></div></div>
        <div class="grid cols-2">
          <label class="field"><span>Clips per video</span><select name="clip_count">
            ${[2, 3, 4, 5, 6, 8, 10].map((n) => `<option ${Number(s.clip_count) === n ? "selected" : ""}>${n}</option>`).join("")}
          </select></label>
          <label class="field"><span>Clip length</span><select name="duration_preset">
            ${[["15-30", "15–30 s"], ["30-60", "30–60 s"], ["60-90", "60–90 s"], ["custom", "Custom"]].map(([v, l]) => `<option value="${v}" ${s.duration_preset === v ? "selected" : ""}>${l}</option>`).join("")}
          </select></label>
        </div>
        <div class="grid cols-2">
          <label class="field"><span>Default aspect</span><select name="aspect">
            ${["9:16", "16:9", "1:1"].map((a) => `<option ${s.aspect === a ? "selected" : ""}>${a}</option>`).join("")}
          </select></label>
          <label class="field"><span>Default quality</span><select name="quality">
            ${["720p", "1080p", "4k"].map((q) => `<option ${s.quality === q ? "selected" : ""}>${q}</option>`).join("")}
          </select></label>
        </div>
        <div class="grid cols-2">
          <label class="field"><span>Subtitle language</span><select name="language_mode">
            ${[["auto", "Detect automatically"], ["hi", "Hindi"], ["mr", "Marathi"], ["hinglish", "Hinglish"], ["en", "English"], ["none", "No subtitles"]].map(([v, l]) => `<option value="${v}" ${s.language_mode === v ? "selected" : ""}>${l}</option>`).join("")}
          </select></label>
          <label class="field"><span>Caption template</span><select name="caption_style">
            ${["mrbeast", "hormozi", "bold", "gta", "clean"].map((c) => `<option ${s.caption_style === c ? "selected" : ""}>${c}</option>`).join("")}
          </select></label>
        </div>
        <div class="grid cols-2">
          <label class="field"><span>Caption colour</span><input type="color" name="caption_color" value="${esc(s.caption_color)}" /></label>
          <label class="field"><span>Highlight colour</span><input type="color" name="caption_highlight" value="${esc(s.caption_highlight)}" /></label>
        </div>
        <button class="btn primary" type="submit">Save defaults</button>
      </form>
      <div class="stack">
        <div class="card">
          <div class="card-head"><h3>Server capabilities</h3></div>
          <div class="list">
            ${capRow("FFmpeg", true, "Rendering and probing")}
            ${capRow("Subtitle fonts", data.server.font, data.server.font ? "Bundled Noto Sans + Devanagari" : "Set NEON_FONT")}
            ${capRow("Speech recognition", data.server.transcription, data.server.transcription ? "faster-whisper installed" : "Install faster-whisper")}
            ${capRow("Google sign-in", data.server.google_login, data.server.google_login ? "OAuth configured" : "Set GOOGLE_CLIENT_ID and SECRET")}
            ${capRow("YouTube API", data.server.youtube_api, data.server.youtube_api ? "Verified trending + search" : "Set YOUTUBE_API_KEY")}
          </div>
        </div>
        <div class="card">
          <div class="card-head"><h3>Account</h3></div>
          <p class="small muted">${esc(state.me.email)}</p>
          <a class="btn small" href="#/profile" style="margin-top:10px">Profile and password</a>
        </div>
        <div class="card stack">
          <div class="card-head"><div><h3>AI Providers & Hardware</h3><p class="card-sub">Multi-agent routing, local GPU, and token usage.</p></div></div>
          <div class="row" style="flex-wrap:wrap;gap:8px">
            <span class="badge ${prov.openai ? "green" : "amber"}">OpenAI: ${prov.openai ? "READY" : "MISSING"}</span>
            <span class="badge ${prov.anthropic ? "green" : "amber"}">Claude: ${prov.anthropic ? "READY" : "MISSING"}</span>
            <span class="badge ${prov.gemini ? "green" : "amber"}">Gemini: ${prov.gemini ? "READY" : "MISSING"}</span>
            <span class="badge ${h.ollama ? "green" : "amber"}">Ollama: ${h.ollama ? "READY" : "OFFLINE"}</span>
          </div>
          <p class="tiny muted">Hardware: ${esc(h.os || "")} · ${h.cpu_count || 1} CPU · GPU: ${esc(h.gpu || "none")}${h.vram_mb ? ` (${h.vram_mb} MB)` : ""}</p>
          <p class="tiny muted">Tokens: ${use.total_tokens || 0} · Cache hits: ${use.cache_hits || 0} · Est. cost: $${Number(use.estimated_cost_usd || 0).toFixed(4)}</p>
          <div class="row" style="gap:6px;flex-wrap:wrap">
            ${[["anthropic", "Claude"], ["gemini", "Gemini"], ["openai", "OpenAI"]].map(([p, lbl]) => prov[p]
              ? `<button class="btn small ghost" type="button" data-ai-disc="${p}">Disconnect ${lbl}</button>`
              : `<button class="btn small primary" type="button" data-ai-conn="${p}">Connect ${lbl}</button>`).join("")}
          </div>
        </div>
      </div>
    </div>`;
  $$("[data-ai-conn]", root).forEach((b) => b.onclick = async () => {
    const p = b.dataset.aiConn;
    const key = prompt(`Enter your ${p.toUpperCase()} API key (stored server-side only):`);
    if (!key) return;
    try { await api("/ai/connect", { method: "POST", body: { provider: p, api_key: key.trim() } }); toast(`${p} connected`, "ok"); route(true); }
    catch (err) { toast(err.message, "error"); }
  });
  $$("[data-ai-disc]", root).forEach((b) => b.onclick = async () => {
    try { await api("/ai/disconnect", { method: "POST", body: { provider: b.dataset.aiDisc } }); toast("Disconnected"); route(true); }
    catch (err) { toast(err.message, "error"); }
  });
  $("#settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = new FormData(e.target);
    const settings = Object.fromEntries(form.entries());
    try {
      const data = await api("/settings", { method: "PUT", body: { settings } });
      state.settings = data.settings;
      toast("Defaults saved.", "success");
    } catch (err) { toast(err.message, "error"); }
  });
}
function capRow(label, ok, detail) {
  return `<div class="list-item"><span class="badge ${ok ? "green" : "amber"}">${ok ? "Ready" : "Missing"}</span>
    <div class="grow"><div class="item-title">${label}</div><div class="item-meta"><span>${detail}</span></div></div></div>`;
}

// ── profile ────────────────────────────────────────────────────────────────
async function viewProfile(root) {
  const data = await api("/profile");
  const u = data.user;
  root.innerHTML = `
    <div class="grid" style="grid-template-columns: minmax(0,1fr) minmax(0,1fr); align-items:start">
      <div class="card">
        <div class="row">
          ${u.avatar_url ? `<img src="${esc(u.avatar_url)}" class="avatar" style="width:52px;height:52px" alt="" />` : `<span class="avatar" style="width:52px;height:52px;font-size:18px">${esc((u.name || u.email)[0].toUpperCase())}</span>`}
          <div><h3>${esc(u.name || "Studio user")}</h3><p class="card-sub">${esc(u.email)}</p></div>
        </div>
        <div class="grid cols-3" style="margin-top:18px">
          ${statCard("Videos", data.usage.videos, "grid")}
          ${statCard("Clips", data.usage.clips, "spark")}
          ${statCard("Exports", data.usage.exports, "download")}
        </div>
        <p class="help" style="margin-top:14px">Signed in with ${esc(u.provider)}. Session expires after ${30} days.</p>
      </div>
      <div class="stack">
        <form class="card stack" id="password-form">
          <div class="card-head"><div><h3>Change password</h3><p class="card-sub">Only for email accounts.</p></div></div>
          <label class="field"><span>Current password</span><input type="password" name="current_password" autocomplete="current-password" /></label>
          <label class="field"><span>New password</span><input type="password" name="new_password" autocomplete="new-password" /></label>
          <button class="btn" type="submit">Update password</button>
        </form>
        <button class="btn danger" id="logout-btn">Log out</button>
      </div>
    </div>`;
  $("#password-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target).entries());
    try { await api("/auth/password", { method: "POST", body }); toast("Password updated.", "success"); e.target.reset(); }
    catch (err) { toast(err.message, "error"); }
  });
  $("#logout-btn").onclick = async () => {
    await api("/auth/logout", { method: "POST" });
    location.reload();
  };
}

// go
boot();

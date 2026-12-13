// Headless UI smoke test for web/app.js using jsdom and mocked API responses.
// Run: NODE_PATH=/tmp/node_modules node scripts/ui_check.mjs
import { JSDOM, VirtualConsole } from "jsdom";
import fs from "node:fs";

const ROOT = new URL("..", import.meta.url).pathname;
const html = fs.readFileSync(`${ROOT}/web/index.html`, "utf8").replace('<script type="module" src="/assets/app.js"></script>', "");
const js = fs.readFileSync(`${ROOT}/web/app.js`, "utf8");

const errors = [];
const vc = new VirtualConsole();
vc.on("jsdomError", (e) => errors.push("jsdomError: " + e.message));
vc.on("error", (...a) => errors.push("console.error: " + a.join(" ")));

const now = Date.now() / 1000;
const video = { id: "v1", youtube_id: "abc", url: "https://youtu.be/abc", title: "Demo video title", channel: "Demo channel", thumbnail: "", duration: 600, language: "hi", language_label: "Hindi (Devanagari)", transcript_source: "youtube_captions", transcript_available: true, word_count: 100, status: "ready", created_at: now };
const clip = { id: "c1", project_id: "p1", video_id: "v1", title: "A strong moment", hook: "Listen to this", description: "d", start: 12, end: 42, duration: 30, score: 88, reason: "Strong hook", language: "hi", words: [{ start: 0.2, end: 1, text: "नमस्ते" }, { start: 1, end: 2, text: "दोस्तों" }], edit: { aspect: "9:16", captions: { enabled: true, style: "mrbeast", position: 0.76, size: 100 } }, status: "draft", version: 1, created_at: now, updated_at: now, exports: [] };
const project = { id: "p1", title: "Demo project", video_id: "v1", status: "active", settings: {}, clips: 2, created_at: now, updated_at: now, video: { id: "v1", title: video.title, channel: video.channel, thumbnail: "", duration: 600, language: "hi" } };
const job = { id: "j1", kind: "analyze", title: "Analyse video and generate clips", project_id: "p1", status: "running", stage: "Transcribing", progress: 0.55, error: "", result: {}, created_at: now, updated_at: now, events: [{ ts: now, level: "info", message: "Reading the spoken content" }] };
const server = { google_login: false, youtube_api: false, transcription: false, font: true, ffmpeg: true };

const routes = {
  "/api/auth/me": { user: { id: "u1", email: "owner@neonclipping.app", name: "Studio Owner", avatar_url: "", provider: "password" }, server },
  "/api/dashboard": { stats: { videos: 2, clips: 5, exports: 3, projects: 1 }, projects: [project], queue: [job], recent_jobs: [job], exports: [{ id: "e1", label: "Clip one", preset: "1080p", size_bytes: 1000000, duration: 30, created_at: now, has_srt: true }], languages: [{ language: "hi", count: 3 }], recommendations: [{ topic: "AI tools for creators", category: "Artificial Intelligence", source: "ai_recommendation", why: "x" }] },
  "/api/jobs?limit=12": { jobs: [job] },
  "/api/jobs/j1": { job },
  "/api/settings": { settings: { caption_style: "mrbeast", clip_count: 4, duration_preset: "30-60", aspect: "9:16", quality: "1080p", language_mode: "auto", caption_color: "#FFFFFF", caption_highlight: "#00E5FF" }, server },
  "/api/projects": { projects: [project] },
  "/api/projects/p1": { project: { ...project, clip_list: [clip, { ...clip, id: "c2", version: 2, title: "Second version" }], video_detail: video } },
  "/api/clips": { clips: [clip] },
  "/api/clips/c1": { clip },
  "/api/exports": { exports: [{ id: "e1", clip_id: "c1", project_id: "p1", label: "Clip one", preset: "1080p", size_bytes: 1000000, duration: 30, has_srt: true, created_at: now }] },
  "/api/profile": { user: { id: "u1", email: "owner@neonclipping.app", name: "Studio Owner", avatar_url: "", provider: "password" }, usage: { videos: 2, clips: 5, exports: 3 } },
  "/api/topics": { topics: [{ topic: "AI tools", category: "AI", source: "ai_recommendation", why: "x" }] },
  "/api/trending?region=IN": { region: "IN", verified_videos: [], topics: [{ topic: "AI tools", category: "AI", source: "ai_recommendation", why: "x" }], verified: false, note: "No API key." },
  "/api/discover": { topic: "AI", videos: [{ youtube_id: "abc", url: "https://youtu.be/abc", title: "Found video", channel: "Ch", thumbnail: "", duration: 300, view_count: 1000, relevance: 0.8, why: "matches", rank_score: 0.5 }], note: "n", verified: false },
};

const dom = new JSDOM(html, { url: "http://localhost:3000/", runScripts: "dangerously", pretendToBeVisual: true, virtualConsole: vc });
const { window } = dom;
window.fetch = async (url) => {
  const path = String(url).replace("http://localhost:3000", "");
  const payload = routes[path];
  return { ok: payload !== undefined, status: payload !== undefined ? 200 : 404, text: async () => JSON.stringify(payload ?? {}) };
};
window.HTMLMediaElement.prototype.play = () => Promise.resolve();
window.HTMLMediaElement.prototype.pause = () => {};
window.HTMLElement.prototype.scrollIntoView = () => {};
window.onerror = (msg) => errors.push("window.onerror: " + msg);
window.addEventListener("unhandledrejection", (e) => errors.push("unhandledrejection: " + (e.reason?.message || e.reason)));

const script = window.document.createElement("script");
script.textContent = js;
window.document.body.appendChild(script);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
await sleep(700);

const results = [];
const text = () => window.document.body.textContent;
results.push(["app shell visible", !window.document.getElementById("shell").classList.contains("hidden")]);
results.push(["navigation labels", text().includes("Discover videos") && text().includes("Create clips")]);
results.push(["dashboard stats", text().includes("Videos analysed") && text().includes("Live automation")]);
results.push(["live job stage", /Transcribing|Finding highlights/.test(text())]);

for (const [hash, expect] of [["#/projects", "Demo project"], ["#/project/p1", "A strong moment"], ["#/exports", "Clip one"], ["#/settings", "Clipping defaults"], ["#/profile", "owner@neonclipping.app"], ["#/trending", "AI topic recommendations"], ["#/discover", "Find videos by topic"], ["#/create", "Paste a YouTube link"], ["#/editor/c1", "Clip details"]]) {
  window.location.hash = hash;
  window.dispatchEvent(new window.HashChangeEvent("hashchange"));
  await sleep(350);
  results.push([hash, text().includes(expect)]);
}

results.push(["editor tabs", !!window.document.getElementById("editor-tabs")]);
for (const tab of ["Captions", "Audio", "Overlays", "Export"]) {
  const btn = [...window.document.querySelectorAll("#editor-tabs button")].find((b) => b.textContent === tab);
  btn?.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
  await sleep(150);
  results.push(["tab " + tab, window.document.getElementById("editor-pane").textContent.trim().length > 20]);
}

let failed = 0;
for (const [name, ok] of results) { if (!ok) failed++; console.log((ok ? "PASS " : "FAIL ") + name); }
console.log("ERRORS:", errors.length ? errors.slice(0, 10) : "none");
process.exit(failed || errors.length ? 1 : 0);

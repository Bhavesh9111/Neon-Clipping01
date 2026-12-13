# Neon Clipping

AI video clipping and editing studio. Paste a YouTube link, pick a topic or open a trending
video, and Neon Clipping finds the strongest moments, writes subtitles in the spoken
language, and gives you a professional editor to finish and export the clips.

- **No automatic posting.** Nothing is uploaded to YouTube, Instagram, Facebook, TikTok or
  any other platform. You download MP4 and SRT files to your own device.
- **Google sign-in** plus email/password accounts, with server-side sessions.
- **Language-aware subtitles:** Hindi stays in Devanagari, English stays English, mixed
  Hindi–English speech becomes readable Hinglish.
- **Real job states:** the live automation panel reads the same task records the worker
  writes, over a WebSocket. There are no fake progress bars.

## Stack

| Layer | Choice |
|---|---|
| Web API | FastAPI + Uvicorn (`neon/`) |
| Database | SQLite (users, videos, projects, clips, jobs, exports) |
| Video | FFmpeg (system binary, or the bundled `imageio-ffmpeg` binary) |
| Speech | YouTube caption track first, Faster-Whisper when installed |
| Frontend | Vanilla ES modules in `web/` (dark studio UI, no build step) |
| Jobs | Thread pool worker, persisted job + event log, WebSocket push |

## Run it

Requirements: Python 3.10+ and FFmpeg on `PATH` (or `pip install imageio-ffmpeg`, which
is already in `requirements.txt` and ships a static FFmpeg build).

```bash
cd neonclipping-main
./run.sh                      # creates .venv, installs, copies .env.example, starts
```

Then open <http://localhost:3000>.

Manual start:

```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
cp .env.example .env          # edit it
./.venv/bin/python -m neon.main
```

### First account

Either set `NEON_SEED_EMAIL` and `NEON_SEED_PASSWORD` in `.env` before the first start
(an account is created only when the database has no users), or create an account in the
UI.

### Google sign-in

Visitors only click **Continue with Google**. They never edit files or set variables.
The server owner does this once, before the site goes public:

1. In Google Cloud Console, create an OAuth 2.0 Client ID of type **Web application**.
2. Add both authorised redirect URIs:
   `http://localhost:3000/api/auth/google/callback` and
   `https://<your-domain>/api/auth/google/callback`.
3. Download the client JSON file and save it in the project folder as
   `client_secret.json`. The app reads it on its own. Alternatively put
   `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in `.env`.

The callback address is taken from each request, so no URL setting is needed.
Behind HTTPS, keep the proxy headers on (the built-in server already does).
The app creates the account on the first Google sign-in, then opens the studio.

The client secret is used only on the server. The authorization code is exchanged
server-side, the identity token is verified, and its audience is checked against your
client ID. Sessions are random 256-bit tokens; only a SHA-256 hash is stored.

### Optional keys

| Variable | Effect when set |
|---|---|
| `YOUTUBE_API_KEY` | Verified most-popular chart and search metrics. Without it, discovery still works but is labelled as a recommendation, not trending data. |
| `NEON_WHISPER_MODEL` | Whisper model size for videos without captions (`small` by default; `base` is faster but mixes Hindi with Urdu). Needs `pip install faster-whisper`. |
| `NEON_FONT` | A `.ttf` for text overlays when the bundled fonts are not enough. |
| `NEON_FFMPEG` / `NEON_FFPROBE` | Use a specific FFmpeg build. |

## How clipping works

1. **Read the video** — yt-dlp fetches public metadata. Private, age-restricted or
   region-locked videos are refused with an explanation, not bypassed.
2. **Transcript** — the YouTube caption track (word-timed) is used when present.
   Otherwise Faster-Whisper runs on the audio, locally.
3. **Language** — script analysis decides Hindi, English or Hinglish. Subtitles are
   written in the spoken language, never machine-translated to English by default.
4. **Highlights** — sentences are grouped into windows inside your length preset, scored
   on hooks, emotion, questions, explanations and audio energy, then de-duplicated by
   text similarity and overlap.
5. **Clips** — every clip carries its word-level subtitle track, start/end time, score and
   the reason it was chosen.

## Editor

- Aspect: 9:16, 16:9, 1:1 or a custom resolution; fill or blurred-background framing.
- Trim, rotate, crop area, playback speed, brightness, contrast, saturation, colour presets.
- Captions: template, size, colour, highlight colour, vertical position, outline,
  background box, plus a per-word text and timing editor.
- Audio: original volume, mute, background music with its own volume and fade, fades.
- Overlays: timed text, watermark, progress bar, silence removal (auto cut pauses).
- Export: 720p, 1080p, 4K; frame rate; burned-in subtitles plus a separate SRT; ZIP for
  several clips.

Exports and subtitle files are served from `/api/exports/{id}/file`.

## Project layout

```
neon/
  main.py        app factory, static files, startup
  api.py         all REST routes + /api/ws
  auth.py        PBKDF2 passwords, sessions, Google OAuth 2.0
  db.py          SQLite schema and helpers
  jobs.py        background queue, persisted states, event log
  pipeline.py    analyse + export pipelines
  analysis.py    transcript, language detection, highlight scoring
  render.py      edit spec -> FFmpeg filter graph, ASS/SRT writers
  youtube.py     URL parsing, metadata, discovery, downloads
  trending.py    topic recommendations (clearly labelled)
  ffmpeg.py      binary discovery, probe, audio envelope
  fonts/         bundled subtitle fonts + fontconfig
web/             single-page studio UI (index.html, app.css, app.js)
tests/           unit + API + real-render tests
```

## Tests

```bash
./.venv/bin/python -m unittest discover -s tests -v
```

The suite covers language detection, clip selection rules, URL validation, edit-spec
clamping, subtitle timing, auth, protected routes, the absence of publishing endpoints,
and two real FFmpeg renders (subtitles + SRT, silence removal).

## Changes from the original project

Removed: every automatic uploader (YouTube, Instagram and supporting account managers),
the publishing scheduler, the agent swarm, the trend-intelligence engine and the old
single-page UI. Kept and rebuilt: clipping, transcription, subtitles, editing and
export, on a new FastAPI + SQLite backend with authentication and a new studio UI.

## Limits

- Highlights come from transcript text and audio energy. They are good candidates, not a
  guarantee of virality. Review every clip.
- Text overlays need a font file. The repo bundles Noto Sans and Noto Sans Devanagari;
  `NEON_FONT` overrides them.
- Face detection is not implemented. "Smart reframe" keeps the upper-centre area, which
  suits most talking-head videos.
- 4K export depends on the source and the machine. The renderer will scale up, but it
  cannot add detail.
- Without `faster-whisper`, videos with no caption track still produce clips, chosen from
  audio energy, with an explicit warning and no subtitles.

## License

MIT. See [LICENSE](LICENSE).

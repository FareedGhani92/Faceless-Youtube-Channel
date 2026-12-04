# Faceless YouTube Autopilot 🎬🤖

Fully automated, **free**, faceless YouTube channel. It picks a topic, writes a
script with an LLM, narrates it with a neural voice, pulls matching stock
footage / AI images, burns captions, assembles a finished MP4 with a thumbnail,
and uploads it to your channel — on a schedule, hands-off.

Built entirely on **free / open-source tools**. No paid APIs required.

```
topic  ->  script (LLM)  ->  voiceover (TTS)  ->  visuals (stock/AI)
      ->  captions (Whisper)  ->  assemble (FFmpeg)  ->  thumbnail  ->  YouTube
```

---

## What each piece uses (all free)

| Stage | Tool | Needs a key? |
|-------|------|--------------|
| Script | Groq (Llama 3.3 70B) → Pollinations → Ollama | Groq key optional (free) |
| Voice | edge-tts (Microsoft neural voices) | No |
| Visuals | Pexels + Pixabay video → Pollinations AI images | Pexels/Pixabay keys optional (free) |
| Captions | faster-whisper (local, CPU) | No |
| Assembly | FFmpeg | No (installed separately) |
| Thumbnail | Pillow | No |
| Upload | YouTube Data API v3 | One-time Google OAuth |

> **It runs with zero API keys** using the keyless fallbacks (Pollinations for
> both text and images). Adding the free Groq + Pexels keys massively improves
> script and footage quality — do that before going live.

---

## 1. Install

```powershell
cd faceless-youtube
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

FFmpeg is already installed on this machine (verified). If you move to another
PC, get it from https://ffmpeg.org and ensure `ffmpeg` is on PATH.

## 2. Add your free API keys (recommended)

```powershell
copy .env.example .env
notepad .env
```

- **Groq** (script quality): https://console.groq.com → API Keys → paste into `GROQ_API_KEY`
- **Pexels** (real stock footage): https://www.pexels.com/api/ → `PEXELS_API_KEY`
- **Pixabay** (backup footage): https://pixabay.com/api/docs/ → `PIXABAY_API_KEY`

## 3. Make your first video (no upload)

```powershell
python run.py
```

The finished video + thumbnail + metadata land in `output/`. Watch it, tweak
`config.yaml` (voice, length, captions, music), and re-run until you like it.

Force a specific topic:
```powershell
python run.py --title "Why Nvidia Became a Trillion-Dollar Company"
```

## 4. (Optional) Background music

Drop a few royalty-free `.mp3` tracks into `assets/music/`. A random one is
mixed in low under the narration. Good free sources: YouTube Audio Library,
Pixabay Music, Incompetech. Leave the folder empty to skip music.

---

## 5. YouTube upload setup (one time)

1. Go to https://console.cloud.google.com → create a project.
2. **APIs & Services → Enable APIs** → enable **YouTube Data API v3**.
3. **OAuth consent screen** → External → add yourself as a **Test user**.
4. **Credentials → Create credentials → OAuth client ID → Desktop app** →
   download the JSON → save it as `credentials/client_secret.json`.
5. Authorize once (opens a browser):
   ```powershell
   python authorize.py
   ```
   This creates `credentials/token.json`. Uploads now run unattended.
6. In `config.yaml` set:
   ```yaml
   upload:
     enabled: true
     privacy: "private"   # keep private until you've reviewed a few, then "public"
   ```
7. Test a real upload:
   ```powershell
   python run.py --upload
   ```

> Quota: an upload costs ~1600 of the free 10,000 units/day → **≈6 uploads/day
> max**. Three per day is safe.

---

## 6. Go fully autonomous (3 videos/day)

### Option A — your Windows PC (simplest)
Runs when the PC is on. In an **Admin** PowerShell:
```powershell
./register_task.ps1
```
This schedules one upload at 09:00, 14:00, and 19:00. Manage it:
```powershell
Start-ScheduledTask -TaskName FacelessYouTubeAutopilot     # test now
Unregister-ScheduledTask -TaskName FacelessYouTubeAutopilot -Confirm:$false
```

### Option B — GitHub Actions (runs even when your PC is off)
1. Push this folder to a private GitHub repo.
2. Repo **Settings → Secrets and variables → Actions** → add:
   `GROQ_API_KEY`, `PEXELS_API_KEY`, `PIXABAY_API_KEY`,
   `YT_CLIENT_SECRET` (paste the whole `client_secret.json`),
   `YT_TOKEN` (paste the whole `token.json`).
3. Set `upload.enabled: true` in `config.yaml`, commit, push.
4. The workflow in `.github/workflows/daily.yml` fires 3×/day automatically.
   (Cron times are **UTC** — adjust them in that file.)

---

## Configuration cheatsheet (`config.yaml`)

| Setting | What it does |
|---------|--------------|
| `channel.niches` | Which topic pool(s) to draw from. One = focused growth. |
| `video.target_seconds` / `script.words_target` | Video length. |
| `video.captions` | Burn word-timed subtitles (needs faster-whisper). |
| `video.background_music` | Mix music from `assets/music/`. |
| `voice.name` | edge-tts voice (`edge-tts --list-voices` to browse). |
| `visuals.sources` | Order of footage sources to try. |
| `upload.enabled` | **Master safety switch** for uploading. |
| `upload.privacy` | `private` / `unlisted` / `public`. |
| `schedule.videos_per_day` | Batch size for `daily.py`. |

## Project layout

```
faceless-youtube/
├── run.py            # make ONE video (testing)
├── daily.py          # make the daily batch
├── authorize.py      # one-time YouTube OAuth
├── register_task.ps1 # Windows scheduler
├── config.yaml       # all settings
├── .env              # your API keys (you create this)
├── src/
│   ├── topics.py         # topic pick + dedup + auto-expand
│   ├── script_writer.py  # LLM script (Groq/Pollinations/Ollama)
│   ├── tts.py            # edge-tts voiceover
│   ├── visuals.py        # Pexels/Pixabay/Pollinations footage
│   ├── captions.py       # faster-whisper subtitles
│   ├── assemble.py       # FFmpeg video build
│   ├── thumbnail.py      # thumbnail
│   ├── youtube_upload.py # upload
│   └── pipeline.py       # orchestrates it all
├── data/             # topic pool + used-topics log
├── assets/music/     # your royalty-free tracks
└── output/           # finished videos
```

## Troubleshooting

- **All script providers failed** → add a free `GROQ_API_KEY`, or run Ollama, or
  check your internet (Pollinations is the keyless fallback).
- **Placeholder visuals only** → add `PEXELS_API_KEY` for real footage.
- **No captions** → `pip install faster-whisper` (first run downloads a ~150 MB
  model). Or set `video.captions: false`.
- **Thumbnail not set on YouTube** → your channel must be phone-verified.
- **FFmpeg failed** → run the printed command manually to see the full error.

## A word on strategy

YouTube's 2025 policies discourage *mass-produced, repetitive* content for
**monetization**. This pipeline is built to make genuinely watchable, varied
videos (real scripts, real footage, captions) — but treat it as a base to
iterate on, review outputs regularly, and lean into one niche. Automation gets
you volume; quality + consistency get you subscribers.
```


## Daily publication and laptop catch-up

The Mac scheduler checks every five minutes and has 17:00 and 18:00 triggers.
It prepares three videos from 17:00 PKT and requests publication at 18:00 PKT.
If the laptop is off, asleep, offline, or production fails, unfinished slots
remain pending and retry when it is awake, logged in, and online. Late videos
publish as soon as production/upload succeeds, without four-hour release gaps.
A file lock prevents overlapping scheduled batches. Each accepted YouTube ID is
saved so later retries skip successful uploads; upload failures reuse finished
renders. Progress is stored in `data/scheduled_batches.json`.

The laptop must have time to render and upload; waking it at 18:00 cannot make
an unfinished video publish instantly. Existing uploads already scheduled on
YouTube keep their prior release times.

## Viewer interaction (added 17 Nov 2026)

Controlled by the `engagement:` block in `config.yaml`:

- **Spoken question**: every Short ends by asking viewers a short question they can answer in the comments.
- **First comment**: the channel posts that question as the first comment, with a subscribe link. Scheduled Shorts are private until 18:00, so the comment is queued (`data/pending_engagement.json`) and posted once the Short goes public.
- **Series playlists**: each Short is added to a per-niche playlist (created automatically, IDs cached in `data/playlists.json`).
- **Subscribe link**: descriptions include a one-click `?sub_confirmation=1` link.

Comments and playlists need the `youtube.force-ssl` permission. Run `.venv/bin/python authorize.py` once and approve it in the browser. Until then those two steps are skipped and uploads continue as normal. The API can't pin comments, so pin a good viewer reply by hand in YouTube Studio.

`schedule.max_catchup_days` (default 1) stops a long outage from flooding the channel with backlog uploads.
# automate-youtube

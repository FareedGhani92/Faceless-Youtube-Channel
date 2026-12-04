# FACT-FACTORY Autopilot: showcase site

A portfolio site for the FACT-FACTORY automated YouTube Shorts pipeline.

- **Frontend:** `index.html`, one self-contained page (no build step).
- **Backend:** two Python serverless functions on Vercel, standard library only:
  - `GET /api/trends`: live Trend Radar (Google Trends PK + US, Wikipedia most-read).
  - `GET /api/title_lab?subject=...&title=...`: live Title Lab (YouTube search
    suggestions + the pipeline's title score; AI alternatives if `GROQ_API_KEY` is set).

The full video pipeline (FFmpeg rendering, local voice model, uploads) runs on
the Mac on a schedule; it does not fit serverless limits, so the site shows how
it works and runs its lightweight stations live.

This folder contains **no secrets**. Deploy only this folder, never the parent
project (it holds `.env` and `credentials/`).

## Deploy to Vercel

Option A, Vercel CLI (from this `showcase` folder):

```bash
npm i -g vercel
cd showcase
vercel            # first run: log in, accept defaults
vercel --prod     # gives you the public link
```

Option B, GitHub:

1. Put **only this `showcase` folder** in a new GitHub repository.
2. On vercel.com: **Add New → Project → Import** that repository → Deploy.

Optional: in the Vercel project, **Settings → Environment Variables**, add
`GROQ_API_KEY` (free at console.groq.com) to switch on AI title alternatives.

## Refresh the channel numbers

```bash
python3 showcase/build_data.py
```

Reads the project's `data/` and `output/` folders and rewrites the data block
inside `index.html`. To show your name in the footer, fill in `AUTHOR` at the
top of `build_data.py` first. Then redeploy (`vercel --prod`).

## Credits

Trend Radar, Title Lab scoring and parts of the pipeline's fallback design are
adapted from [YAAS: YouTube Agentic AI Studio](https://github.com/raunakpatil/youtube-agentic-ai-studio) (MIT).

# YouTube Policy Compliance — how this channel stays monetizable

This channel is automated, but automation ≠ policy violation. The risk for
AI channels is one specific rule: **"inauthentic / mass-produced & repetitive
content"** (YouTube's July 2025 monetization update). Everything below is built
to satisfy that rule *and* the wider Community Guidelines, Spam, and Copyright
policies. Read this before flipping `upload.enabled: true`.

---

## 1. Original & transformative content (the big one)
YouTube demonetizes content that is *mass-produced, repetitive, or reused with
no meaningful original input*. Our defenses:

| Risk | What the pipeline does |
|------|------------------------|
| Every video feels the same | **6 rotating story angles** (`script.angles`) → different structure each time |
| Same topic repeated | **3 niches rotated** + **de-dup tracking** (`data/topics_used.json`) never repeats a title |
| Generic filler script | LLM writes an **original narration** per video with a unique angle + hook |
| Reused third-party video | We only use **licensed stock / AI-generated** visuals — never someone else's uploaded video |
| Identical intros/outros | Hooks and CTAs are generated per video, not copy-pasted |

> ⚠️ The offline **template fallback** *is* repetitive by nature. It exists so a
> run never crashes — it is **not** meant for daily publishing at scale. Add a
> free **GROQ_API_KEY** so real, varied scripts are written every time. Relying
> on the template for hundreds of uploads is exactly what the policy targets.

## 2. AI disclosure (transparency)
- Every description auto-appends an **AI-voiceover disclosure** (`upload.disclose_ai: true`).
- In YouTube Studio, also set **"Altered or synthetic content"** disclosure when
  a video could be mistaken for real footage of real people/events. Our
  storytelling + stock/AI visuals usually don't depict realistic fabricated
  events, but disclosing is the safe default.

## 3. Copyright — only clean assets
- **Visuals:** Pexels & Pixabay (free license, commercial + YouTube OK) and
  Pollinations AI images. No scraping, no ripped clips, no other creators' video.
- **Music:** you add your own **royalty-free** tracks to `assets/music/`
  (YouTube Audio Library, Pixabay Music, Incompetech). Do **not** drop in
  commercial songs — that triggers Content ID claims/strikes.
- **Voice:** synthetic (edge-tts) — no third-party voice rights issues.

## 4. Honest metadata (no misleading spam)
- Titles are generated to be curiosity-driven **but not clickbait lies** — the
  prompt explicitly forbids false claims.
- Thumbnails use the video's own footage — no fake/borrowed imagery.
- Tags are topical, not keyword-stuffed with unrelated terms.
- The title must match what the Short actually covers.

## 5. Community Guidelines (safe niche = low risk)
- Niches (AI/tech, business, history) are inherently **advertiser-friendly** and
  non-violative. No hate, harassment, violence, adult, or dangerous content.
- **Accuracy:** LLMs can occasionally state a wrong fact. For history/business
  claims, spot-check outputs — a serious factual error on a sensitive topic can
  fall under misinformation. See the review workflow below.

## 6. Spam & posting cadence
- **3 Shorts/day is fine** — it's consistent, not spam. YouTube penalizes
  *duplicate/near-identical* uploads, which de-dup + angle rotation prevent.
- Don't mass-upload identical videos or re-upload the same one.

## 7. Shorts specifics
- Vertical **9:16**, under **60s**, `#Shorts` in title/description → correct
  Shorts classification.
- `made_for_kids: false` (set true only if you truly target kids — it changes
  data/monetization rules).

---

## Recommended human-in-the-loop (first 2–4 weeks)
Full autonomy is the goal, but season the model first:
1. Keep `upload.privacy: "private"` (or `"unlisted"`).
2. Let `daily.py` generate; **watch each Short**, check the facts and the hook.
3. Publish the good ones manually; delete weak/inaccurate ones.
4. Once quality is consistently good, switch to `"public"` and let it run.

## Pre-publish checklist (the autopilot handles ★, you verify the rest)
- ★ Original script with a unique angle
- ★ Licensed/AI visuals only
- ★ AI disclosure in description
- ★ Honest, non-duplicate title
- ☐ Facts are correct (spot-check)
- ☐ Royalty-free music only (if you added any)
- ☐ 2FA enabled + AdSense linked (for monetization eligibility)

Meeting the subscriber/watch-hour thresholds gets you *eligible*; the items above
are what keep you *approved and monetized*.

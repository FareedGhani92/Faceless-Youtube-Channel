# Channel reach improvement plan

The production changes prioritize specific subjects, useful first sentences,
complete payoffs and usable footage. They cannot guarantee more views.

## First: restore measurement

YouTube Data API access was restored on 18 October 2026. Across 252 locally
recorded uploads, lifetime views total 44,422 (median 44). Football has 17,405
views across 67 uploads (259 average); sports has 9,421 across 38 (247 average);
AI/tech has 4,456 across 65 (68 average). Spider-Man averages 470 across 14,
and wildlife 306 across 10. These are unequal-age lifetime totals, not causal
evidence or a complete channel inventory.

The daily campaign now tests football / sports / football through 31 October
2026, replacing the tech slot. Existing three-per-day cadence is unchanged.
After that date the configured general niche rotation resumes unless extended.
Review the final uploads after seven full days before deciding what to retain.

Run `python stats.py --top 30` to refresh lifetime results. YouTube Analytics API is now enabled in Google Cloud project 558687063059,
and the audience report was successfully verified on 18 October 2026.
For 20 September–18 October, approximately 86% of reported device views were
on mobile and 89% of reported traffic came from the Shorts feed; search
contributed about 10%. Prioritize the opening frame, readable mobile captions
and specific searchable subjects. Pakistan led the returned country rows.
Country rows are limited and privacy-filtered, so their summed views are not
a channel-wide total and their displayed shares are not channel-wide shares.

In YouTube Studio, compare Shorts using the same first-seven-day window:

| Signal | What to investigate |
| --- | --- |
| Stayed to watch / swiped away | First frame, subject clarity, opening sentence |
| Engaged views | Whether people continued watching beyond the opening |
| Average view duration and percentage viewed | Confusing explanations, filler, weak payoff |
| Subscribers gained | Whether viewers want more of this particular subject |
| Search terms | Specific questions viewers already ask |

Public Shorts views include starts and replays. Do not equate them with
engaged views. Compare similar lengths and publication ages; lifetime totals
and one unusually successful upload are weak grounds for picking a niche.

## Run a focused experiment

1. Use the restored data to choose one audience and two related repeatable
   series. If sports wins, test football history and cricket turning points;
   avoid unrelated AI stories during that experiment.
2. Keep a sustainable schedule for two weeks. Timing and frequency are
   experiments, not guaranteed distribution tricks.
3. Change one thing per comparison: concrete fact hook versus question hook,
   for example. Record subject, duration and opening sentence.
4. Wait seven days per Short before comparing the same window. Compare
   several uploads per series and medians rather than choosing one outlier.
5. Make original follow-ups to consistently strong subjects, answering a new
   question each time. Review the footage: generic stock must not pretend to
   document a real person or event. Research citations do not prove every
   generated claim; check the narration against the cited source.

## Preview before publishing

`python run.py --niche football` now renders locally. Add `--upload` only when
publication is intended. `python daily.py --no-upload --count 1` also stays
local, including the backlog step. Existing scheduled public uploads retain
their configured behavior.

Production now stops for missing research, mismatched opening hook, extreme
script length, narration outside the configured 18–45 seconds, or placeholder
footage. Failures are logged and can be retried after fixing the cause.

References:
- https://support.google.com/youtube/answer/11914225
- https://support.google.com/youtube/answer/12942217
- https://support.google.com/youtube/answer/10059070

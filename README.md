# signal-finder

![Ecosystem: Antigravity / Studio](https://img.shields.io/badge/ecosystem-Antigravity%20%2F%20Studio-4285F4)

> **Sandbox mode:** No. It reads live public pages, with no logins and no model calls.

Finds public threads where a business's tracking is broken and someone might pay to fix it.

It reads the Shopify Community, WordPress.org support forums for the main GA4, GTM and Meta
plugins, Hacker News and Stack Overflow. No logins, no scraping of signed-in pages, and no model
calls. Each thread gets a 0–10 score from named rules, so every score explains itself:

| rule | points | examples |
|---|---|---|
| tracking is broken | 3 | "purchase event missing", "not recorded", "fires twice", "0 revenue", "mismatch" |
| an area we fix | 2, +1 for two or more | GA4, GTM, Consent Mode, Meta Pixel/CAPI, conversion tracking |
| wants paid help | 2 | "budget", "hire", "freelancer", "looking for someone" |
| a live business | 1 | store, WooCommerce, Shopify, client, ad spend, revenue |
| posted in the last 72 hours | 1 | |

Nothing is ever posted or sent. It hands a person a short list to reply to.

![signal-finder live run: five sources, one blocked, five threads at or above the cut-off](docs/demo.gif)

That run is real (27 November 2026, last 7 days). Three of the five are good leads. "Marketing for
shopify apps" and the Site Kit permissions error are false positives, which is about the rate the
benchmark below predicts.

## Results

I labelled 191 threads from one snapshot (`bench/RUBRIC.md` was written before reading any of
them): a **lead** is broken measurement on the author's own site plus a real business or a request
for help. Scores were hidden while labelling.

**Held-out set** (70 threads, 21 leads, labelled after the last rule change):

| rule | flagged | true leads | precision | recall |
|---|---|---|---|---|
| keyword alert (any GA4/GTM/Pixel/consent mention) | 44 | 21 | 48% | 100% |
| score ≥ 4 | 22 | 13 | 59% | 62% |
| **score ≥ 6 (default)** | 14 | 9 | **64%** | **43%** |
| score ≥ 7 | 6 | 5 | 83% | 24% |

On the development set (121 threads, 27 leads) the same rules give 78% precision and 67% recall at
≥ 6. The drop on held-out data is the honest number. Scoring all 191 threads takes about 0.1 s.

A keyword alert finds every lead but more than half of what it flags is noise. The score halves the
reading list and keeps roughly two thirds of what it flags worth replying to, at the cost of
missing more than half the leads.

## What broke

The rules came from my agency hub, where the cut-off was 8. **Run 1 on the development set: at ≥ 8
it kept 1 of 27 real leads.** The hub had been throwing away 96% of them. Two causes:

- Forum posters don't write "not firing". They write "purchase event **missing**", "Google **not
  reporting** all sales", "**never fires**", "**0 revenue**", "product ID **mismatch**". Those were
  added to the breakage rule.
- "Wants paid help" matched the word *paid*, which fired on "Stripe-**paid** orders". It now needs
  "paid help".

The cut-off moved to 6, which is exactly "broken + one area + a business". Run 1 is kept in
`bench/results_run1.json`.

**What still misses** on held-out data: new wordings ("counted twice", "not being recorded",
"don't appear"), a post in Spanish, and consent problems described as compliance ("cookie set
before consent"). A phrase list won't keep up with that. The next step would be a small model as a
second stage, run only on the half of threads the rules already surface at ≥ 3 (100% recall on
the development set, 90% held out), which halves the model calls compared with classifying everything.

**Sources.** Reddit now answers anonymous clients with 404 and 429 for these feeds, so it is
reported as failed rather than silently dropped. Stack Overflow is almost silent for these tags in
2026 (five GA4 questions all year). The WordPress.org feeds have no date filter, so `--days` trims
them in code after a live run surfaced four-month-old topics.

## Use it

```bash
uv sync
uv run signal-finder run --days 7            # live: fetch, score, print threads at >= 6
uv run signal-finder run --min 4 --json      # wider net, machine-readable (CRM, Slack, n8n)
uv run signal-finder fetch snap.jsonl --days 30
uv run signal-finder score snap.jsonl --min 6
```

Exit code 2 means a source failed; the run still scores what it got.

## Reproduce

```bash
uv run pytest            # 27 tests, 97% coverage
uv run python bench/run.py dev
uv run python bench/run.py heldout
```

`bench/labels*.csv` and `bench/results*.json` hold every label, score and reason, with titles and
URLs. The thread text itself is not committed, because it is other people's writing, so the
benchmark needs a fresh `fetch` to rerun. Content may have changed since 27 November 2026.

## Limits

- I labelled every thread myself (Claude, acting for the author) against the rubric. No second
  labeller, so no agreement figure.
- English phrase rules only. One snapshot, one week of feeds; Shopify Community text is the
  matching post, which is often a reply rather than the question.
- Scores are a reading order, not a verdict. A person decides whether to reply.

## Where it came from

A TypeScript version runs every six hours in my agency's operator hub and sends its top threads to
Telegram. This is a Python rewrite with new sources, fixed rules, a lower cut-off and the first
measurement it has had. MIT licence.

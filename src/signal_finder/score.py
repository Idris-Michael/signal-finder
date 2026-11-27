"""Score a public thread 0-10 for "someone's tracking is broken and they might pay to fix it".

Every point comes from a named rule, so each score explains itself and costs nothing to compute.

    broken tracking   3   "not firing", "discrepancy", "double counting", "0 conversions" ...
    a fixable area    2   GA4, GTM, Consent Mode, Meta Pixel/CAPI, conversion tracking
    two or more areas +1
    wants paid help   2   "hire", "budget", "freelancer", "looking for someone" ...
    a live business   1   store, client, ad spend, ROAS, revenue ...
    posted recently   1   within 72 hours of the run
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

DEFAULT_MIN_SCORE = 6  # was 8 in the hub: kept 1 of 27 labelled leads (bench run 1)
RECENT = timedelta(hours=72)

BREAKAGE = re.compile(
    r"\b(not (tracking|firing|recording|showing|working)|stopped (tracking|working|firing)|broken|"
    r"missing (data|conversions|events)|discrepanc\w*|duplicat\w*|double[- ]count\w*|"
    r"(doesn'?t|don'?t|won'?t|isn'?t|aren'?t) (match|fire|firing|track|tracking|work|working)|"
    r"zero conversions|0 conversions|inflated|undercount\w*|no data|"
    # added after run 1: how support-forum posters actually describe it
    r"(event|events|purchases?|conversions?|sales) (is |are )?missing|missing (purchase|event)s?|"
    r"not (reporting|recorded|recording|sent|shown|showing up|getting recorded)|"
    r"(doesn'?t|does not|never|not) (fire|fires|show up|appear|record)|fires? (twice|multiple times)|"
    r"0 revenue|zero revenue|no events|mismatch\w*|wrong (value|revenue|product[_ ]id|id)s?)\b",
    re.I,
)
AREAS: list[tuple[str, re.Pattern[str]]] = [
    ("GA4", re.compile(r"\b(ga4|google analytics 4|google analytics)\b", re.I)),
    ("GTM", re.compile(r"\b(gtm|google tag manager|tag manager)\b", re.I)),
    ("Consent Mode", re.compile(r"\bconsent mode\b|\bcookie (banner|consent)\b", re.I)),
    ("Meta Pixel/CAPI", re.compile(r"\b(meta|facebook) pixel\b|\bcapi\b|\bconversions? api\b", re.I)),
    (
        "Conversion tracking",
        re.compile(
            r"\b(conversion tracking|enhanced conversions|"
            r"server[- ]side (tagging|tracking)|purchase event)\b",
            re.I,
        ),
    ),
]
COMMERCIAL = re.compile(
    # bare "paid" removed after run 1: it fired on "Stripe-paid orders", which is not buying intent
    r"\b(hire|hiring|paid help|pay (someone|for)|budget|freelanc\w*|agency|consultant|"
    r"looking for (someone|help|an expert)|will pay|\[hiring\]|\[task\])\b",
    re.I,
)
BUSINESS = re.compile(
    r"\b(store|shop|shopify|woocommerce|ecommerce|e-commerce|client|ad spend|campaigns?|roas|revenue)\b", re.I
)


@dataclass(frozen=True)
class Thread:
    source: str
    channel: str
    title: str
    url: str
    posted_at: str | None
    text: str


@dataclass(frozen=True)
class Scored:
    score: int
    reasons: tuple[str, ...]


def _parse_time(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def score_thread(t: Thread, now: datetime | None = None) -> Scored:
    body = f"{t.title}\n{t.text}"
    reasons: list[str] = []
    score = 0
    if BREAKAGE.search(body):
        score += 3
        reasons.append("tracking broken")
    areas = [name for name, rx in AREAS if rx.search(body)]
    if areas:
        score += 2 + (1 if len(areas) > 1 else 0)
        reasons.append(" + ".join(areas))
    if COMMERCIAL.search(body):
        score += 2
        reasons.append("wants paid help")
    if BUSINESS.search(body):
        score += 1
        reasons.append("live business")
    posted = _parse_time(t.posted_at)
    if posted and (now or datetime.now(UTC)) - posted <= RECENT:
        score += 1
        reasons.append("recent")
    return Scored(score, tuple(reasons))

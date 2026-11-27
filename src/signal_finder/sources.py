"""Public, login-free sources: Reddit's Atom feeds and the Hacker News Algolia API.

No account cookies and no scraping of logged-in pages. Each source reports success or its error,
so a blocked feed shows up in the run report instead of silently shrinking the result.
"""

from __future__ import annotations

import gzip
import html
import json
import re
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

from signal_finder.score import Thread

USER_AGENT = "signal-finder/0.1 (+https://github.com/Idris-Michael/signal-finder)"
TIMEOUT_S = 20
SUBREDDITS = ["GoogleAnalytics", "GoogleTagManager", "FacebookAds", "PPC", "shopify"]
HN_QUERIES = ["GA4 tracking", "conversion tracking", "Google Tag Manager", "Consent Mode"]
SO_TAGS = ["google-analytics-4", "google-tag-manager", "facebook-pixel"]
# Small businesses asking for help with the tracking plugins they actually run.
WP_PLUGINS = [
    "google-site-kit",
    "woocommerce-google-analytics-integration",
    "duracelltomi-google-tag-manager",
    "facebook-for-woocommerce",
    "pixelyoursite",
]
SHOPIFY_QUERIES = ["GA4", "conversion tracking", "Google Tag Manager", "Meta pixel", "purchase event"]

Fetch = Callable[[str], str]


def fetch_text(url: str) -> str:
    if not url.startswith("https://"):
        raise ValueError(f"refusing non-https url: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310 - https only, checked above
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:  # noqa: S310
        body: bytes = r.read()
        if r.headers.get("Content-Encoding") == "gzip":  # the Stack Exchange API always gzips
            body = gzip.decompress(body)
    return body.decode("utf-8", "replace")


def to_plain_text(fragment: str) -> str:
    """Feed HTML to plain text: entities decoded twice (feeds escape their HTML), tags dropped."""
    s = html.unescape(html.unescape(fragment))
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"submitted by\s+/u/\S+\s+to\s+r/\S+", " ", s, flags=re.I)
    s = re.sub(r"\[(link|comments)\]", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def _tag(block: str, name: str) -> str | None:
    m = re.search(rf"<{name}[^>]*>([\s\S]*?)</{name}>", block)
    return m.group(1) if m else None


def parse_atom(xml: str, source: str = "reddit") -> list[Thread]:
    out = []
    for e in re.findall(r"<entry>([\s\S]*?)</entry>", xml):
        link = re.search(r'<link[^>]*href="([^"]+)"', e)
        cat = re.search(r'<category[^>]*label="([^"]+)"', e)
        out.append(
            Thread(
                source=source,
                channel=cat.group(1) if cat else source,
                title=html.unescape(_tag(e, "title") or "").strip(),
                url=link.group(1) if link else "",
                posted_at=_tag(e, "updated") or _tag(e, "published"),
                text=to_plain_text(_tag(e, "content") or ""),
            )
        )
    return out


def reddit(fetch: Fetch = fetch_text, subs: list[str] | None = None) -> list[Thread]:
    # One combined feed: a long list of separate requests gets an unauthenticated client a 403.
    # Reddit rate-limits anonymous clients hard (429), so treat this source as best effort.
    names = "+".join(subs or SUBREDDITS)
    return parse_atom(fetch(f"https://www.reddit.com/r/{names}/new.rss?limit=100"))


def parse_rss(xml: str, source: str, channel: str) -> list[Thread]:
    out = []
    for item in re.findall(r"<item>([\s\S]*?)</item>", xml):
        raw = _tag(item, "description") or ""
        raw = re.sub(r"<!\[CDATA\[|\]\]>", "", raw)
        raw = re.sub(r"<p>\s*Replies:\s*\d+\s*</p>", " ", raw)  # WordPress.org prefixes a reply count
        posted = _tag(item, "pubDate")
        out.append(
            Thread(
                source=source,
                channel=channel,
                title=html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", _tag(item, "title") or "")).strip(),
                url=(_tag(item, "link") or "").strip(),
                posted_at=parsedate_to_datetime(posted).isoformat() if posted else None,
                text=to_plain_text(raw),
            )
        )
    return out


def wordpress_forums(
    fetch: Fetch = fetch_text,
    days: int | None = None,
    now: datetime | None = None,
    plugins: list[str] | None = None,
) -> list[Thread]:
    """Newest support topics for tracking plugins on WordPress.org (public RSS, 30 per plugin).

    The feed has no date filter, so a quiet plugin's 30 topics can go back months: ``days`` trims them.
    """
    since = (now or datetime.now(UTC)) - timedelta(days=days) if days else None
    out: list[Thread] = []
    for slug in plugins or WP_PLUGINS:
        for th in parse_rss(
            fetch(f"https://wordpress.org/support/plugin/{slug}/feed/"), "wordpress.org", slug
        ):
            if since and th.posted_at and datetime.fromisoformat(th.posted_at) < since:
                continue
            out.append(th)
    return out


def shopify_community(
    fetch: Fetch = fetch_text, days: int = 7, now: datetime | None = None, queries: list[str] | None = None
) -> list[Thread]:
    """Shopify Community (Discourse) search, newest first. Text is the first matching post's blurb."""
    since = (now or datetime.now(UTC)) - timedelta(days=days)
    out: list[Thread] = []
    seen: set[int] = set()
    for q in queries or SHOPIFY_QUERIES:
        url = "https://community.shopify.com/search.json?q=" + urllib.parse.quote(f"{q} order:latest")
        d = json.loads(fetch(url))
        blurbs: dict[int, str] = {}
        for p in d.get("posts", []):
            blurbs.setdefault(p["topic_id"], p.get("blurb", ""))
        for t in d.get("topics", []):
            created = datetime.fromisoformat(t["created_at"].replace("Z", "+00:00"))
            if t["id"] in seen or created < since:
                continue
            seen.add(t["id"])
            out.append(
                Thread(
                    source="shopify-community",
                    channel="Shopify Community",
                    title=html.unescape(t.get("title", "")),
                    url=f"https://community.shopify.com/t/{t.get('slug', 'topic')}/{t['id']}",
                    posted_at=created.isoformat(),
                    text=to_plain_text(blurbs.get(t["id"], "")),
                )
            )
    return out


def stack_overflow(
    fetch: Fetch = fetch_text, days: int = 7, now: datetime | None = None, tags: list[str] | None = None
) -> list[Thread]:
    """Newest Stack Overflow questions per tag, from the public API (no key, 300 requests a day)."""
    since = int(((now or datetime.now(UTC)) - timedelta(days=days)).timestamp())
    out: list[Thread] = []
    seen: set[int] = set()
    for tag in tags or SO_TAGS:
        url = (
            "https://api.stackexchange.com/2.3/questions?order=desc&sort=creation&site=stackoverflow"
            f"&filter=withbody&pagesize=100&fromdate={since}&tagged={urllib.parse.quote(tag)}"
        )
        for q in json.loads(fetch(url)).get("items", []):
            if q["question_id"] in seen:
                continue
            seen.add(q["question_id"])
            out.append(
                Thread(
                    source="stackoverflow",
                    channel=tag,
                    title=html.unescape(q.get("title", "")),
                    url=q.get("link", ""),
                    posted_at=datetime.fromtimestamp(q["creation_date"], UTC).isoformat(),
                    text=to_plain_text(q.get("body", "")),
                )
            )
    return out


def hacker_news(
    fetch: Fetch = fetch_text, days: int = 7, now: datetime | None = None, queries: list[str] | None = None
) -> list[Thread]:
    since = int(((now or datetime.now(UTC)) - timedelta(days=days)).timestamp())
    out: list[Thread] = []
    seen: set[str] = set()
    for q in queries or HN_QUERIES:
        url = (
            "https://hn.algolia.com/api/v1/search_by_date?query="
            + urllib.parse.quote(q)
            + f"&tags=(story,ask_hn)&numericFilters=created_at_i>{since}&hitsPerPage=50"
        )
        for h in json.loads(fetch(url)).get("hits", []):
            if h["objectID"] in seen:
                continue
            seen.add(h["objectID"])
            out.append(
                Thread(
                    source="hackernews",
                    channel="HN",
                    title=h.get("title") or "",
                    url=f"https://news.ycombinator.com/item?id={h['objectID']}",
                    posted_at=h.get("created_at"),
                    text=to_plain_text(h.get("story_text") or ""),
                )
            )
    return out


@dataclass
class SourceReport:
    name: str
    ok: bool
    count: int
    error: str | None = None


@dataclass
class Harvest:
    threads: list[Thread] = field(default_factory=list)
    sources: list[SourceReport] = field(default_factory=list)


def harvest(
    pulls: dict[str, Callable[[], list[Thread]]],
    gap_s: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
) -> Harvest:
    """Run each source, record its result or error, and pause between them (Reddit throttles bursts)."""
    h = Harvest()
    for i, (name, pull) in enumerate(pulls.items()):
        if i:
            sleep(gap_s)
        try:
            got = pull()
        except Exception as e:
            h.sources.append(SourceReport(name, False, 0, f"{type(e).__name__}: {e}"))
            continue
        h.threads.extend(got)
        h.sources.append(SourceReport(name, True, len(got)))
    return h

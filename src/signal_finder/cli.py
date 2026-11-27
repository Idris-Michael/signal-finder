"""signal-finder: find threads where a business's tracking is broken.

    signal-finder run [--min 8] [--days 7] [--json]   fetch Reddit + HN, print leads at or above --min
    signal-finder fetch OUT.jsonl [--days 30]           save a snapshot (for labelling or re-scoring)
    signal-finder score IN.jsonl [--min 8] [--json]     score a saved snapshot, no network

Nothing is ever posted or sent. Replying to a thread is a person's job.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from signal_finder.score import DEFAULT_MIN_SCORE, Thread, score_thread
from signal_finder.sources import (
    Harvest,
    hacker_news,
    harvest,
    reddit,
    shopify_community,
    stack_overflow,
    wordpress_forums,
)


def _pull(days: int) -> Harvest:
    return harvest(
        {
            "shopify-community": lambda: shopify_community(days=days),
            "wordpress.org": lambda: wordpress_forums(days=days),
            "hackernews": lambda: hacker_news(days=days),
            "stackoverflow": lambda: stack_overflow(days=days),
            "reddit": reddit,
        }
    )


def _ranked(threads: list[Thread], min_score: int, now: datetime | None) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    seen: set[str] = set()
    for t in threads:
        if not t.url or t.url in seen:
            continue
        seen.add(t.url)
        s = score_thread(t, now)
        if s.score >= min_score:
            rows.append({"score": s.score, "reasons": list(s.reasons), "title": t.title, "url": t.url})
    return sorted(rows, key=lambda r: -int(str(r["score"])))


def _print(rows: list[dict[str, object]], as_json: bool) -> None:
    if as_json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return
    for r in rows:
        reasons = ", ".join(str(x) for x in r["reasons"])  # type: ignore[attr-defined]
        print(f"{r['score']:>2}/10  {r['title']}\n       {reasons}\n       {r['url']}")
    print(f"\n{len(rows)} lead(s)")


def load(path: Path) -> list[Thread]:
    return [Thread(**json.loads(x)) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="signal-finder", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--min", type=int, default=DEFAULT_MIN_SCORE)
    r.add_argument("--days", type=int, default=7)
    r.add_argument("--json", action="store_true")
    f = sub.add_parser("fetch")
    f.add_argument("out", type=Path)
    f.add_argument("--days", type=int, default=30)
    s = sub.add_parser("score")
    s.add_argument("snapshot", type=Path)
    s.add_argument("--min", type=int, default=DEFAULT_MIN_SCORE)
    s.add_argument("--now", help="ISO time to score 'recent' against (default: now)")
    s.add_argument("--json", action="store_true")
    a = p.parse_args(argv)

    if a.cmd == "score":
        now = datetime.fromisoformat(a.now) if a.now else None
        _print(_ranked(load(a.snapshot), a.min, now), a.json)
        return 0

    h = _pull(a.days)
    for src in h.sources:
        status = f"{src.count} threads" if src.ok else f"FAILED ({src.error})"
        print(f"{src.name}: {status}", file=sys.stderr)
    if a.cmd == "fetch":
        with a.out.open("w", encoding="utf-8", newline="\n") as fh:
            for t in h.threads:
                fh.write(json.dumps(asdict(t), ensure_ascii=False) + "\n")
        print(
            f"saved {len(h.threads)} threads to {a.out} at {datetime.now(UTC).isoformat()}", file=sys.stderr
        )
    else:
        _print(_ranked(h.threads, a.min, None), a.json)
    return 0 if all(src.ok for src in h.sources) else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

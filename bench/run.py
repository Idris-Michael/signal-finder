"""Score the 121 labelled threads and report precision and recall at every cut-off.

Compares the rule score with a keyword alert (any GA4/GTM/Pixel/consent mention), which is what a
plain search or Google Alert would give you. Recency is scored against the snapshot time, so a
rerun gives the same numbers.

    uv run python bench/run.py [dev|heldout]

Needs bench/sample.jsonl and bench/heldout.jsonl, which are not committed: they hold people's posts.
"""

from __future__ import annotations

import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "src"))

from signal_finder.score import AREAS, Thread, score_thread  # noqa: E402

SNAPSHOT_AT = datetime.fromisoformat("2026-11-27T15:53:34+00:00")


def prf(pred: list[bool], gold: list[bool]) -> dict[str, float | int]:
    tp = sum(p and g for p, g in zip(pred, gold, strict=True))
    fp = sum(p and not g for p, g in zip(pred, gold, strict=True))
    fn = sum(g and not p for p, g in zip(pred, gold, strict=True))
    return {
        "flagged": tp + fp,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(tp / (tp + fp), 3) if tp + fp else 0.0,
        "recall": round(tp / (tp + fn), 3) if tp + fn else 0.0,
    }


SETS = {
    "dev": ("labels.csv", "sample.jsonl", "results.json"),
    "heldout": ("labels_heldout.csv", "heldout.jsonl", "results_heldout.json"),
}


def main() -> None:
    which = sys.argv[1] if len(sys.argv) > 1 else "dev"
    label_file, sample_file, out_file = SETS[which]
    labels = {int(r["sid"]): r for r in csv.DictReader((HERE / label_file).open(encoding="utf-8"))}
    rows = [json.loads(x) for x in (HERE / sample_file).read_text(encoding="utf-8").splitlines()]
    gold, scores, keyword, per = [], [], [], []
    t0 = time.perf_counter()
    for r in rows:
        t = Thread(r["source"], r["channel"], r["title"], r["url"], r["posted_at"], r["text"])
        s = score_thread(t, SNAPSHOT_AT)
        body = f"{t.title}\n{t.text}"
        lab = labels[r["sid"]]
        assert lab["url"] == t.url, f"label/sample mismatch at {r['sid']}"
        gold.append(lab["label"] == "lead")
        scores.append(s.score)
        keyword.append(any(rx.search(body) for _, rx in AREAS))
        per.append(
            {
                "sid": r["sid"],
                "source": t.source,
                "url": t.url,
                "title": t.title,
                "label": lab["label"],
                "score": s.score,
                "reasons": list(s.reasons),
            }
        )
    ms = (time.perf_counter() - t0) * 1000

    curve = {str(k): prf([s >= k for s in scores], gold) for k in range(3, 11)}
    out = {
        "set": which,
        "threads": len(rows),
        "leads": sum(gold),
        "snapshot_at": SNAPSHOT_AT.isoformat(),
        "score_ms_total": round(ms, 2),
        "model_calls": 0,
        "keyword_alert": prf(keyword, gold),
        "rule_score_by_cutoff": curve,
        "per_thread": per,
    }
    (HERE / out_file).write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", "utf-8")

    print(f"{len(rows)} threads, {sum(gold)} labelled leads, scored in {ms:.1f} ms, 0 model calls\n")
    print("| rule | flagged | true leads | precision | recall |")
    print("|---|---|---|---|---|")
    k = out["keyword_alert"]
    print(f"| keyword alert | {k['flagged']} | {k['tp']} | {k['precision']:.0%} | {k['recall']:.0%} |")
    for cut, m in curve.items():
        print(f"| score >= {cut} | {m['flagged']} | {m['tp']} | {m['precision']:.0%} | {m['recall']:.0%} |")


if __name__ == "__main__":
    main()

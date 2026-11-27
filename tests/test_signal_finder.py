import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from signal_finder.cli import main
from signal_finder.score import Thread, score_thread
from signal_finder.sources import (
    fetch_text,
    hacker_news,
    harvest,
    parse_atom,
    reddit,
    shopify_community,
    stack_overflow,
    to_plain_text,
    wordpress_forums,
)

NOW = datetime(2026, 11, 27, 12, tzinfo=UTC)


def t(title: str, text: str = "", posted: str | None = None) -> Thread:
    return Thread("reddit", "r/test", title, f"https://example.test/{abs(hash(title))}", posted, text)


def test_a_paying_business_with_broken_tracking_scores_top_marks():
    s = score_thread(
        t(
            "GA4 purchase event not firing since GTM update",
            "Our Shopify store spends £4k a month on ads. Happy to pay someone to fix it.",
            "2026-11-27T08:00:00Z",
        ),
        NOW,
    )
    assert s.score == 10
    assert s.reasons == (
        "tracking broken",
        "GA4 + GTM + Conversion tracking",
        "wants paid help",
        "live business",
        "recent",
    )


def test_a_curiosity_question_scores_low():
    # Mentions GA4 but nothing is broken and nobody is buying: not a lead.
    s = score_thread(t("What's the difference between GA4 and Universal Analytics?"), NOW)
    assert s.score == 2
    assert s.reasons == ("GA4",)


def test_broken_tracking_alone_is_not_enough_to_pass_the_default_cut():
    assert score_thread(t("Meta pixel not firing on my blog"), NOW).score == 5


@pytest.mark.parametrize(
    "phrase",
    [
        "isn't tracking",
        "conversions aren't firing",
        "double counting",
        "a discrepancy between",
        "0 conversions",
    ],
)
def test_breakage_phrasings(phrase):
    assert "tracking broken" in score_thread(t(f"GA4 {phrase}"), NOW).reasons


@pytest.mark.parametrize(
    "title",
    [
        "Purchase event missing after PayPal payments",
        "Google not reporting all sales",
        "purchase event never fires on order-received page",
        "Purchase events reach GA4 with 0 revenue",
        "GA4 and Merchant Center product ID mismatch",
        "generate_lead fires twice per form submission",
    ],
)
def test_run_1_misses_now_count_as_broken(title):
    # Real lead titles from the dev set that run 1 scored as "nothing broken".
    assert "tracking broken" in score_thread(t(title), NOW).reasons


def test_stripe_paid_orders_are_not_buying_intent():
    assert "wants paid help" not in score_thread(t("Purchase not sent for Stripe-paid orders"), NOW).reasons
    assert "wants paid help" in score_thread(t("Looking for paid help with GA4"), NOW).reasons


def test_the_default_cut_off_is_broken_plus_area_plus_business():
    from signal_finder import DEFAULT_MIN_SCORE

    s = score_thread(t("WooCommerce purchases not recorded in GA4"), NOW)
    assert s.score == DEFAULT_MIN_SCORE == 6


def test_old_or_undated_posts_get_no_recency_point():
    assert "recent" not in score_thread(t("GTM broken", posted="2026-10-01T00:00:00Z"), NOW).reasons
    assert "recent" not in score_thread(t("GTM broken", posted="not a date"), NOW).reasons
    assert "recent" in score_thread(t("GTM broken", posted="2026-11-27T10:00:00"), NOW).reasons


ATOM = """<feed><entry><title>GA4 &amp; GTM not tracking</title>
<link href="https://www.reddit.com/r/GoogleAnalytics/comments/abc/x/"/>
<updated>2026-11-27T09:00:00+00:00</updated><category term="GoogleAnalytics" label="r/GoogleAnalytics"/>
<content type="html">&lt;p&gt;Purchases missing &amp;amp; we will pay&lt;/p&gt; submitted by /u/someone to r/GoogleAnalytics
[link] [comments]</content></entry></feed>"""


def test_reddit_atom_is_parsed_to_plain_text():
    (th,) = reddit(lambda url: ATOM)
    assert th.title == "GA4 & GTM not tracking"
    assert th.channel == "r/GoogleAnalytics"
    assert th.text == "Purchases missing & we will pay"
    assert parse_atom("<feed></feed>") == []


def test_hacker_news_dedupes_across_queries():
    hit = {
        "objectID": "42",
        "title": "Ask HN: GA4 broken?",
        "story_text": "<p>help</p>",
        "created_at": "2026-11-26T00:00:00Z",
    }
    calls: list[str] = []

    def fake(url: str) -> str:
        calls.append(url)
        return json.dumps({"hits": [hit]})

    threads = hacker_news(fake, now=NOW, queries=["a", "b"])
    assert len(calls) == 2 and len(threads) == 1
    assert threads[0].url == "https://news.ycombinator.com/item?id=42" and threads[0].text == "help"


def test_a_failing_source_is_reported_not_fatal():
    def boom() -> list[Thread]:
        raise TimeoutError("slow")

    slept: list[float] = []
    h = harvest({"reddit": boom, "hn": lambda: [t("x")]}, gap_s=5, sleep=slept.append)
    assert [s.ok for s in h.sources] == [False, True]
    assert h.sources[0].error == "TimeoutError: slow"
    assert len(h.threads) == 1 and slept == [5]


def test_only_https_is_fetched():
    with pytest.raises(ValueError, match="non-https"):
        fetch_text("file:///etc/passwd")


def test_entities_are_decoded_twice():
    assert to_plain_text("&amp;lt;b&amp;gt;hi&amp;lt;/b&amp;gt;") == "hi"


def test_score_command_ranks_a_snapshot_offline(tmp_path: Path, capsys):
    snap = tmp_path / "s.jsonl"
    rows = [
        {
            "source": "reddit",
            "channel": "r",
            "title": "GA4 purchase not firing, will pay a freelancer",
            "url": "https://a",
            "posted_at": None,
            "text": "our store",
        },
        {
            "source": "reddit",
            "channel": "r",
            "title": "Nice weather",
            "url": "https://b",
            "posted_at": None,
            "text": "",
        },
        {
            "source": "reddit",
            "channel": "r",
            "title": "GA4 purchase not firing, will pay a freelancer",
            "url": "https://a",
            "posted_at": None,
            "text": "duplicate url",
        },
    ]
    snap.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    assert main(["score", str(snap), "--min", "8", "--json", "--now", "2026-11-27T12:00:00+00:00"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [r["url"] for r in out] == ["https://a"]
    assert main(["score", str(snap), "--min", "0"]) == 0
    assert "2 lead(s)" in capsys.readouterr().out


def test_run_and_fetch_report_source_failures(tmp_path: Path, monkeypatch, capsys):
    from signal_finder import cli
    from signal_finder.sources import Harvest, SourceReport

    h = Harvest(
        [t("GA4 not tracking, need a freelancer for our store")],
        [SourceReport("reddit", True, 1), SourceReport("hackernews", False, 0, "HTTPError: 403")],
    )
    monkeypatch.setattr(cli, "_pull", lambda days: h)
    assert main(["run"]) == 2
    captured = capsys.readouterr()
    assert "FAILED (HTTPError: 403)" in captured.err and "1 lead(s)" in captured.out
    out = tmp_path / "snap.jsonl"
    assert main(["fetch", str(out)]) == 2
    assert len(out.read_text(encoding="utf-8").splitlines()) == 1


RSS = """<rss><channel><item><title>[Plugin] Purchase event not firing</title>
<link>https://wordpress.org/support/topic/x/</link><pubDate>Thu, 26 Nov 2026 10:30:49 +0000</pubDate>
<description><![CDATA[<p>Replies: 4</p><p>Our WooCommerce store lost purchases.</p>]]></description></item></channel></rss>"""


def test_wordpress_forum_rss_is_parsed():
    (th,) = wordpress_forums(lambda url: RSS, plugins=["google-site-kit"])
    assert th.channel == "google-site-kit" and th.url == "https://wordpress.org/support/topic/x/"
    assert th.text == "Our WooCommerce store lost purchases."
    assert th.posted_at == "2026-11-26T10:30:49+00:00"
    # The feed has no date filter of its own; --days trims old topics.
    assert wordpress_forums(lambda url: RSS, days=7, now=NOW, plugins=["a"]) != []
    assert (
        wordpress_forums(lambda url: RSS, days=7, now=datetime(2027, 1, 1, tzinfo=UTC), plugins=["a"]) == []
    )


def test_shopify_community_keeps_recent_topics_once_with_their_blurb():
    page = {
        "topics": [
            {"id": 1, "slug": "ga4-broken", "title": "GA4 broken", "created_at": "2026-11-26T00:00:00.000Z"},
            {"id": 2, "slug": "old", "title": "Old", "created_at": "2025-01-01T00:00:00.000Z"},
        ],
        "posts": [{"topic_id": 1, "blurb": "purchases missing"}, {"topic_id": 1, "blurb": "later reply"}],
    }
    threads = shopify_community(lambda url: json.dumps(page), now=NOW, queries=["a", "b"])
    assert [x.url for x in threads] == ["https://community.shopify.com/t/ga4-broken/1"]
    assert threads[0].text == "purchases missing"


def test_stack_overflow_questions_are_mapped():
    page = {
        "items": [
            {
                "question_id": 9,
                "title": "GA4 &amp; GTM",
                "link": "https://stackoverflow.com/q/9",
                "creation_date": 1795000000,
                "body": "<p>not firing</p>",
            }
        ]
    }
    (th,) = stack_overflow(lambda url: json.dumps(page), now=NOW, tags=["x", "y"])
    assert th.title == "GA4 & GTM" and th.text == "not firing"

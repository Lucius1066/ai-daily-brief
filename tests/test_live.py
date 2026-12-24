import contextlib
import html
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import brief_cli as cli
from scripts import fetch_candidates as fetch

NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)


def row(name, rank=1, **kwargs):
    return fetch.row(name, kwargs.pop("url", f"https://example.org/{name.replace(' ', '-')}"), rank, **kwargs)


def boards_for(entries, previous=None, now=NOW):
    def read(source, _now):
        value = entries.get(source["id"], [])
        if isinstance(value, Exception):
            raise value
        return [dict(r) for r in value]
    with patch.object(fetch, "fetch_source", side_effect=read):
        return fetch.collect_boards(previous or {}, now)


class NativeBoardsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        self.paths = {
            "LIVE_JSON_PATH": base / "live.json",
            "QUEUE_PATH": base / "queue.json",
            "ANALYSES_PATH": base / "analyses.json",
            "SUMMARIES_PATH": base / "summaries.json",
            "HISTORY_DIR": base / "source-history",
            "SEEN_PATH": base / "seen.json",
            "LEGACY_SEED_PATH": base / "source_history_seed.json",
        }
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.multiple(fetch, **self.paths))
        self.stack.enter_context(patch.multiple(cli, LIVE_JSON=self.paths["LIVE_JSON_PATH"],
            QUEUE_PATH=self.paths["QUEUE_PATH"], SUMMARIES_PATH=self.paths["SUMMARIES_PATH"],
            ANALYSES_PATH=self.paths["ANALYSES_PATH"], HISTORY_DIR=self.paths["HISTORY_DIR"]))

    def read(self, key):
        return json.loads(self.paths[key].read_text())

    def history(self, sid):
        return fetch.read_json(self.paths["HISTORY_DIR"] / f"{sid}.json", {})["items"]

    def refresh(self, entries, when=NOW):
        prior = fetch.read_json(self.paths["LIVE_JSON_PATH"], {})
        return fetch.export_live(boards_for(entries, prior, when), prior, when)

    def test_primary_native_order_and_shared_identity(self):
        paper = "https://arxiv.org/abs/2612.11111"
        entries = {
            "hackernews": [row("HN first", 1), row("Native HN title", 2, url=paper), row("HN third", 3)],
            "alphaxiv": [row("AX first", 1), row("Native AX title", 2, url="https://www.alphaxiv.org/abs/2612.11111")],
            "huggingface": [row("HF first", 1, url=paper), row("HF second", 2)],
        }
        fetch.write_json(self.paths["SUMMARIES_PATH"], {"summaries": {"arxiv:2612.11111": {"tldr": "核实"}}})
        out = self.refresh(entries)
        hn, ax, hf = out["boards"][:3]
        self.assertEqual([b["id"] for b in out["boards"][:3]], ["hackernews", "alphaxiv", "huggingface"])
        self.assertEqual([r["title"] for r in hn["items"]], ["HN first", "Native HN title", "HN third"])
        self.assertEqual([r["rank"] for r in hf["items"]], [1, 2])
        self.assertEqual(hn["items"][1]["id"], ax["items"][1]["id"])
        self.assertEqual(ax["items"][1]["id"], hf["items"][0]["id"])
        shared = next(it for it in out["items"] if it["id"] == "arxiv:2612.11111")
        self.assertEqual(shared["zh_summary"]["tldr"], "核实")
        self.assertEqual(len(shared["placements"]), 3)
        self.assertNotIn("heat_index", shared)
        self.assertNotIn("rank_delta", shared)

    def test_same_source_dedup_without_filling(self):
        out = self.refresh({"hackernews": [row("A", 1, url="https://example.org/a"),
            row("Repeat", 2, url="https://example.org/a?utm_source=test"), row("B", 3),
            row("C", 4), row("D", 5), row("Do not backfill", 6)]})
        self.assertEqual([r["rank"] for r in out["boards"][0]["items"]], [1, 3, 4, 5])
        self.assertEqual(len(self.history("hackernews")), 4)

    def test_history_persists_after_queue_expires_and_top5_changes(self):
        old = [row(f"old{i}", i+1, published_at=(NOW-timedelta(days=i+1)).isoformat()) for i in range(5)]
        self.refresh({"hackernews": old})
        new = [row(f"new{i}", i+1, published_at=(NOW+timedelta(days=4)).isoformat()) for i in range(5)]
        out = self.refresh({"hackernews": new}, NOW + timedelta(days=5))
        self.assertEqual(len(out["boards"][0]["items"]), 5)
        self.assertTrue(all(r["title"].startswith("new") for r in out["boards"][0]["items"]))
        hist = self.history("hackernews")
        self.assertEqual(len(hist), 10)
        self.assertTrue(all(r["title"].startswith("new") for r in hist[:5]))
        self.assertNotIn("url:https://example.org/old0", self.read("QUEUE_PATH")["items"])
        self.assertIn("url:https://example.org/old0", {r["id"] for r in hist})
        out = self.refresh({"hackernews": []}, NOW + timedelta(days=80))
        self.assertEqual(out["boards"][0]["items"], [])
        self.assertEqual(len(self.history("hackernews")), 10)

    def test_reobserved_repo_keeps_first_collection_and_native_unknown_date(self):
        sid = "github_trending"
        url = "https://github.com/org/project"
        self.refresh({sid: [row("First repo", 1, url=url)]})
        self.refresh({sid: [row("Second repo", 1, url="https://github.com/org/second")]}, NOW + timedelta(days=3))
        self.refresh({sid: [row("First again", 1, url=url)]}, NOW + timedelta(days=4))
        hist = self.history(sid)
        self.assertEqual([r["title"] for r in hist], ["Second repo", "First again"])
        self.assertEqual(hist[1]["first_collected_at"], NOW.isoformat())
        self.assertEqual(hist[1]["last_observed_at"], (NOW + timedelta(days=4)).isoformat())
        self.assertEqual(hist[1]["published_at"], "")

    def test_original_publication_date_not_changed_by_reobservation(self):
        pub = (NOW-timedelta(days=2)).isoformat()
        self.refresh({"hackernews": [row("A", published_at=pub)]})
        self.refresh({"hackernews": [row("A", published_at=NOW.isoformat())]}, NOW+timedelta(hours=4))
        self.assertEqual(self.history("hackernews")[0]["published_at"], pub)

    def test_loss_and_empty_source_no_crossfill(self):
        self.refresh({"hackernews": [row("HN")], "alphaxiv": [row("AX")]})
        out = self.refresh({"hackernews": RuntimeError("down"), "alphaxiv": [row("NEW AX")]}, NOW + timedelta(hours=4))
        hn, ax = out["boards"][:2]
        self.assertEqual(hn["state"], "stale")
        self.assertEqual(hn["observed_at"], NOW.isoformat())
        self.assertEqual(hn["items"][0]["title"], "HN")
        self.assertEqual(ax["items"][0]["title"], "NEW AX")
        self.assertEqual(len(self.read("QUEUE_PATH")["items"]["url:https://example.org/HN"]["observations"]), 1)
        out = self.refresh({"hackernews": RuntimeError("still down")}, NOW + timedelta(hours=25))
        self.assertEqual(out["boards"][0]["state"], "unavailable")
        self.assertEqual(out["boards"][0]["items"], [])
        self.assertEqual(len(self.history("hackernews")), 1)
        out = self.refresh({"hackernews": []}, NOW + timedelta(hours=26))
        self.assertEqual(out["boards"][0]["state"], "fresh")
        self.assertEqual(out["boards"][0]["items"], [])

    def test_secondary_preview_recent_history_not_native_fill(self):
        sid = "lobsters"
        self.refresh({sid: [row("Before")]})
        out = self.refresh({sid: [row("Later")]}, NOW + timedelta(hours=4))
        board = next(b for b in out["boards"] if b["id"] == sid)
        self.assertEqual([r["title"] for r in board["items"]], ["Later"])
        self.assertEqual([r["title"] for r in board["preview_items"]], ["Later", "Before"])
        out = self.refresh({sid: []}, NOW + timedelta(days=20))
        board = next(b for b in out["boards"] if b["id"] == sid)
        self.assertEqual(board["preview_items"], [])
        self.assertEqual(len(self.history(sid)), 2)

    def test_alignment_crosspost_shares_one_identity(self):
        out = self.refresh({"lesswrong": [row("A", url="https://www.lesswrong.com/posts/AbCd123/same")],
                            "alignmentforum": [row("B", url="https://www.alignmentforum.org/posts/AbCd123/other")]})
        matches = [it for it in out["items"] if it["id"] == "lw:AbCd123"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(len(matches[0]["sources"]), 2)
        self.assertNotIn("consensus_score", matches[0])
        self.assertEqual(self.history("lesswrong")[0]["id"], self.history("alignmentforum")[0]["id"])

    def test_legacy_snapshot_migrated_without_fabricated_rank(self):
        old_id = "url:https://example.org/old"
        fetch.write_json(self.paths["LIVE_JSON_PATH"], {"generated_at": NOW.isoformat(), "items": [
            {"id": old_id, "title": "Legacy old", "url": "https://example.org/old",
             "first_seen_at": (NOW - timedelta(hours=4)).isoformat(), "summary": "", "heat_index": 99,
             "sources": [{"id": "hackernews"}, {"id": "openai"}], "published_at": NOW.isoformat()}]})
        fetch.write_json(self.paths["SUMMARIES_PATH"], {"summaries": {old_id: {"tldr": "旧摘要"}}})
        out = self.refresh({"hackernews": [row("Current")]}, NOW + timedelta(hours=4))
        self.assertEqual([r["title"] for r in out["boards"][0]["items"]], ["Current"])
        old = next(r for r in self.history("hackernews") if r["title"] == "Legacy old")
        self.assertIsNone(old["rank"])
        self.assertTrue(old["legacy"])
        self.assertEqual(self.history("openai_blog")[0]["title"], "Legacy old")
        self.assertEqual(self.read("ANALYSES_PATH")["items"][0]["zh_summary"]["tldr"], "旧摘要")

    def test_seed_survives_another_old_refresh_before_merge(self):
        old_id = "url:https://example.org/seeded"
        fetch.write_json(self.paths["LEGACY_SEED_PATH"], {"generated_at": NOW.isoformat(), "items": [
            {"id": old_id, "title": "Already captured", "url": "https://example.org/seeded",
             "sources": [{"id": "hackernews"}], "published_at": NOW.isoformat()}]})
        fetch.write_json(self.paths["LIVE_JSON_PATH"], {"generated_at": (NOW+timedelta(hours=4)).isoformat(), "items":[]})
        self.refresh({"hackernews": [row("Latest")]}, NOW+timedelta(hours=8))
        hist = self.history("hackernews")
        self.assertEqual({r["title"] for r in hist}, {"Already captured", "Latest"})
        self.assertEqual(next(r for r in hist if r["id"] == old_id)["first_collected_at"], NOW.isoformat())

    def test_exclusive_paper_repairs_legacy_generic_link_without_duplicate(self):
        fetch.write_json(self.paths["LIVE_JSON_PATH"], {"generated_at": NOW.isoformat(), "items": [
            {"id": "gh:shash42/decision-assistants", "url": "https://www.alphaxiv.org/explore",
             "title": "Decision Assistants", "sources": [{"id": "alphaxiv"}]}]})
        self.refresh({"alphaxiv": [row("Decision Assistants", url="https://www.alphaxiv.org/abs/2612.decision-assistants",
                                   github_url="https://github.com/shash42/decision-assistants")]}, NOW+timedelta(hours=4))
        hist = self.history("alphaxiv")
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["legacy_id"], "gh:shash42/decision-assistants")
        self.assertEqual(hist[0]["first_collected_at"], NOW.isoformat())

    def test_summary_only_pr_even_after_item_leaves_window(self):
        self.refresh({"hackernews": [row("Old")]})
        self.refresh({"hackernews": [row("New")]}, NOW + timedelta(days=4))
        before = self.paths["LIVE_JSON_PATH"].read_bytes()
        cid = "url:https://example.org/Old"
        with patch("sys.argv", ["brief_cli.py", "set-summary", "--id", cid, "--tldr", "核实"]), contextlib.redirect_stdout(io.StringIO()):
            cli.main()
        self.assertEqual(before, self.paths["LIVE_JSON_PATH"].read_bytes())
        self.assertEqual(self.read("SUMMARIES_PATH")["summaries"][cid]["item"]["title"], "Old")
        self.refresh({}, NOW + timedelta(days=5))
        self.assertEqual(self.read("ANALYSES_PATH")["items"][0]["zh_summary"]["tldr"], "核实")
        with patch("sys.argv", ["brief_cli.py", "search", "Old"]), contextlib.redirect_stdout(io.StringIO()) as output:
            cli.main()
        self.assertIn(cid, output.getvalue())

    def test_rss_full_harvest_persists_without_expanding_live_preview_or_queue(self):
        sid = "openai_blog"
        entries = [row(f"RSS{i}", i + 1, published_at=(NOW - timedelta(minutes=i+1)).isoformat())
                   for i in range(9)]
        out = self.refresh({sid: entries})
        board = next(b for b in out["boards"] if b["id"] == sid)
        self.assertEqual([r["title"] for r in board["items"]], [f"RSS{i}" for i in range(5)])
        self.assertEqual(len(board["preview_items"]), 5)
        self.assertNotIn("_history_items", board)
        self.assertEqual(len(self.history(sid)), 9)
        self.assertEqual(len(self.read("QUEUE_PATH")["items"]), 5)
        self.assertIn("url:https://example.org/RSS8", {r["id"] for r in self.history(sid)})
        self.refresh({sid: [row("Next", published_at=(NOW+timedelta(hours=4)).isoformat())]}, NOW+timedelta(hours=4))
        self.assertEqual(len(self.history(sid)), 10)

    def test_projection_no_collection_or_history_or_clock_change_idempotent(self):
        self.refresh({"hackernews": [row("Old")]})
        self.refresh({"hackernews": [row("Current")]}, NOW+timedelta(days=4))
        old_id, current_id = "url:https://example.org/Old", "url:https://example.org/Current"
        fetch.write_json(self.paths["SUMMARIES_PATH"], {"summaries": {
            old_id: {"tldr":"old summary"}, current_id: {"tldr":"current summary"}}})
        original = self.read("LIVE_JSON_PATH")
        queue_bytes = self.paths["QUEUE_PATH"].read_bytes()
        histories_bytes = {p: p.read_bytes() for p in self.paths["HISTORY_DIR"].glob("*.json")}
        with patch.object(fetch, "collect_boards", side_effect=AssertionError("network forbidden")), patch("sys.argv", ["fetch_candidates.py", "--project-summaries"]), contextlib.redirect_stdout(io.StringIO()):
            fetch.main()
        projected = self.read("LIVE_JSON_PATH")
        self.assertEqual({k:v for k,v in original.items() if k!="items"},
                         {k:v for k,v in projected.items() if k!="items"})
        self.assertEqual([{k:v for k,v in it.items() if k!="zh_summary"} for it in original["items"]],
                         [{k:v for k,v in it.items() if k!="zh_summary"} for it in projected["items"]])
        self.assertEqual(projected["items"][0]["zh_summary"]["tldr"], "current summary")
        self.assertEqual({it["id"] for it in self.read("ANALYSES_PATH")["items"]}, {old_id,current_id})
        self.assertEqual(self.paths["QUEUE_PATH"].read_bytes(), queue_bytes)
        self.assertEqual({p: p.read_bytes() for p in histories_bytes}, histories_bytes)
        saved = [self.paths[k].read_bytes() for k in ("LIVE_JSON_PATH","ANALYSES_PATH")]
        fetch.project_summaries(NOW+timedelta(days=8))
        self.assertEqual(saved,[self.paths[k].read_bytes() for k in ("LIVE_JSON_PATH","ANALYSES_PATH")])

    def test_projection_picks_latest_approval_without_changing_metadata(self):
        self.refresh({"hackernews": [row("Title")]})
        cid = "url:https://example.org/Title"
        fetch.write_json(self.paths["SUMMARIES_PATH"], {"summaries": {cid: {"tldr": "first"}}})
        fetch.project_summaries(NOW+timedelta(hours=1))
        old_archive = self.read("ANALYSES_PATH")["items"][0]
        fetch.write_json(self.paths["SUMMARIES_PATH"], {"summaries": {cid: {"tldr": "new approval"}}})
        fetch.project_summaries(NOW+timedelta(hours=2))
        archive = self.read("ANALYSES_PATH")["items"][0]
        self.assertEqual(archive["zh_summary"]["tldr"], "new approval")
        self.assertEqual({k:v for k,v in old_archive.items() if k!="zh_summary"},
                         {k:v for k,v in archive.items() if k!="zh_summary"})

    def test_offline_structured_summary_handoff_and_validation(self):
        cid = "url:https://example.org/Example"
        self.refresh({"hackernews": [row("Example", summary="raw excerpt")]})
        with patch("sys.argv", ["brief_cli.py","prepare-summary","--id",cid]), contextlib.redirect_stdout(io.StringIO()) as output:
            cli.main()
        excerpt = json.loads(output.getvalue())
        self.assertEqual(excerpt["input_kind"], "source_excerpt")
        self.assertEqual(excerpt["text"], "raw excerpt")
        self.assertTrue(excerpt["requires_review"])
        article = self.paths["LIVE_JSON_PATH"].parent / "article.html"
        article.write_text("<html><nav>Unrelated</nav><main><h1>Example</h1><p>Original result</p><script>bad</script></main></html>")
        with patch("sys.argv", ["brief_cli.py","prepare-summary","--id",cid,"--article-file",str(article),"--format","html"]), contextlib.redirect_stdout(io.StringIO()) as output:
            cli.main()
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["input_kind"], "supplied_html_text")
        self.assertEqual(payload["text"], "Example\nOriginal result")
        self.assertNotEqual(payload["input_sha256"], excerpt["input_sha256"])
        self.assertFalse(payload["truncated"])
        analysis = article.with_suffix(".json")
        report = dict(tldr="中文", why="原因", caveats="局限", evidence_urls=["https://example.org/Example"],
                      input_sha256=payload["input_sha256"], input_kind=payload["input_kind"], model="offline-test")
        analysis.write_text(json.dumps(report))
        live_before = self.paths["LIVE_JSON_PATH"].read_bytes()
        self.assertFalse(self.paths["SUMMARIES_PATH"].exists())
        with patch("sys.argv", ["brief_cli.py","set-summary","--id",cid,"--analysis-json",str(analysis)]), contextlib.redirect_stdout(io.StringIO()):
            cli.main()
        self.assertEqual(live_before, self.paths["LIVE_JSON_PATH"].read_bytes())
        saved = self.read("SUMMARIES_PATH")["summaries"][cid]
        self.assertEqual(saved["evidence_urls"], report["evidence_urls"])
        self.assertEqual(saved["input_sha256"], payload["input_sha256"])
        before = self.paths["SUMMARIES_PATH"].read_bytes()
        report["evidence_urls"] = ["javascript:alert(1)"]
        analysis.write_text(json.dumps(report))
        with patch("sys.argv", ["brief_cli.py","set-summary","--id",cid,"--analysis-json",str(analysis)]), self.assertRaises(SystemExit):
            cli.main()
        self.assertEqual(self.paths["SUMMARIES_PATH"].read_bytes(), before)

    def test_cli_window_and_summary_skip(self):
        self.refresh({"hackernews": [row("Old", 5)]})
        self.refresh({"hackernews": [row("New", 1)]}, NOW + timedelta(hours=4))
        obs = cli.get_window_items(self.read("QUEUE_PATH"), 24, NOW + timedelta(hours=4), "hackernews")
        self.assertEqual([r["title"] for r in obs], ["New", "Old"])
        self.assertEqual([r["native_rank"] for r in obs], [1, 5])
        fetch.write_json(self.paths["SUMMARIES_PATH"], {"summaries": {"url:https://example.org/New": {"tldr": "已有"}}})
        with patch("sys.argv", ["brief_cli.py", "top", "--missing-summary", "--source", "hackernews"]), contextlib.redirect_stdout(io.StringIO()) as output:
            cli.main()
        self.assertEqual(output.getvalue(), "")

    def test_offline_main_entry_point_disabled_reddit_never_called(self):
        called = []
        def read(source, now):
            called.append(source["id"])
            return [row(source["id"])]
        with patch.object(fetch, "fetch_source", side_effect=read), patch("sys.argv", ["fetch_candidates.py", "--live"]), contextlib.redirect_stdout(io.StringIO()):
            fetch.main()
        self.assertEqual(len(called), 12)
        self.assertNotIn("localllama", called)
        self.assertNotIn("machinelearning", called)
        self.assertEqual(len(list(self.paths["HISTORY_DIR"].glob("*.json"))), len(fetch.SOURCES))
        self.assertEqual(self.read("LIVE_JSON_PATH")["schema_version"], 2)

    def test_initial_total_failure_preserves_legacy_snapshot(self):
        fetch.write_json(self.paths["LIVE_JSON_PATH"], {"items": [{"id": "old"}]})
        before = self.paths["LIVE_JSON_PATH"].read_bytes()
        with patch.object(fetch, "fetch_source", side_effect=RuntimeError("all offline")), patch("sys.argv", ["fetch_candidates.py", "--live"]):
            with self.assertRaises(RuntimeError):
                fetch.main()
        self.assertEqual(before, self.paths["LIVE_JSON_PATH"].read_bytes())


class ParserTests(unittest.TestCase):
    def test_hn_native_order_not_votes(self):
        responses = [[777, 111], {"title": "first", "score": 1, "time": 1000}, {"title": "second", "score": 999, "time": 1001}]
        with patch.object(fetch, "fetch_json", side_effect=responses):
            result = fetch.fetch_hn(fetch.SOURCE_BY_ID["hackernews"])
        self.assertEqual([(r["title"], r["rank"]) for r in result], [("first", 1), ("second", 2)])

    def test_hf_native_rank_not_upvotes(self):
        # Official Daily Papers HTML has the visible heading order and metadata.
        # Deliberately reverse metadata/upvote order to detect accidental sorting.
        props = {"dateString": "2026-12-24", "isTrending": False, "dailyPapers": [
            {"title": "second", "paper": {"id": "2612.12346", "upvotes": 100}},
            {"title": "first", "paper": {"id": "2612.12345", "upvotes": 1}},
        ]}
        page = ('<div data-target="DailyPapers" data-props="' + html.escape(json.dumps(props), quote=True)
                + '"><h3><a href="/papers/2612.12345">first</a></h3>'
                '<h3><a href="/papers/2612.12346">second</a></h3></div>')
        with patch.object(fetch, "http_get", return_value=page.encode()), patch.object(fetch, "fetch_json") as api:
            result = fetch.fetch_hf(fetch.SOURCE_BY_ID["huggingface"])
            api.assert_not_called()
        self.assertEqual([r["title"] for r in result], ["first", "second"])
        self.assertEqual([r["rank"] for r in result], [1, 2])
        self.assertEqual(result[0]["source_date"], "2026-12-24")

    def test_hf_heading_fallback_uses_only_per_paper_metadata(self):
        page = b'<h3><a href="/papers/2612.12345">first</a></h3>'
        with patch.object(fetch, "http_get", return_value=page), patch.object(fetch, "fetch_json",
                return_value={"id": "2612.12345", "title": "first", "upvotes": 42}) as api:
            result = fetch.fetch_hf(fetch.SOURCE_BY_ID["huggingface"])
            api.assert_called_once_with("https://huggingface.co/api/papers/2612.12345")
        self.assertEqual(result[0]["signal"], "42 赞")

    def test_hf_trending_not_daily_fails_closed(self):
        props = html.escape(json.dumps({"isTrending": True, "dailyPapers": []}), quote=True)
        page = '<div data-target="DailyPapers" data-props="' + props + '"><h3><a href="/papers/2612.12345">trending</a></h3></div>'
        with patch.object(fetch, "http_get", return_value=page.encode()), self.assertRaises(ValueError):
            fetch.fetch_hf(fetch.SOURCE_BY_ID["huggingface"])

    def test_alphaxiv_exclusive_native_link(self):
        papers = {"papers": [{"title": "Decision Assistants", "universal_paper_id": "2612.decision-assistants",
                              "canonical_id": "2612.decision-assistantsv1",
                              "github_url": "https://github.com/shash42/decision-assistants"}]}
        with patch.object(fetch, "fetch_json", return_value=papers):
            result = fetch.fetch_alphaxiv(fetch.SOURCE_BY_ID["alphaxiv"])
        self.assertEqual(result[0]["url"], "https://www.alphaxiv.org/abs/2612.decision-assistants")
        self.assertEqual(fetch.canonical_id(result[0]["url"]), "url:https://alphaxiv.org/abs/2612.decision-assistants")

    def test_rss_chronological_and_no_old_padding(self):
        raw = b"""<rss><channel>
        <item><title>old</title><link>https://example.org/old</link><pubDate>Tue, 01 Dec 2026 00:00:00 GMT</pubDate></item>
        <item><title>yesterday</title><link>https://example.org/y</link><pubDate>Wed, 23 Dec 2026 00:00:00 GMT</pubDate></item>
        <item><title>today</title><link>https://example.org/t</link><pubDate>Thu, 24 Dec 2026 00:00:00 GMT</pubDate></item>
        </channel></rss>"""
        self.assertEqual([r["title"] for r in fetch.parse_feed(raw, NOW)], ["today", "yesterday"])
        self.assertEqual(fetch.parse_feed(b"<rss><channel/></rss>", NOW), [])
        with self.assertRaises(ValueError):
            fetch.parse_feed(b"<html/>", NOW)

    def test_feedparser_atom_relative_fields_and_rss_complete_result(self):
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom" xml:base="https://example.org/">
          <entry><title>Article</title><link rel="self" href="feed"/><link rel="alternate" href="story"/>
          <published>2026-12-24T02:00:00+08:00</published><summary type="html">&lt;b&gt;Intro&lt;/b&gt;</summary></entry></feed>"""
        result = fetch.parse_feed(atom, NOW)
        self.assertEqual(result[0]["url"], "https://example.org/story")
        self.assertEqual(result[0]["summary"], "Intro")
        self.assertEqual(result[0]["published_at"], "2026-12-23T18:00:00+00:00")
        raw = ('<rss version="2.0"><channel>' + ''.join(
            f'<item><title>RSS{i}</title><link>https://example.org/{i}</link><pubDate>Thu, 24 Dec 2026 0{i}:00:00 GMT</pubDate></item>'
            for i in range(8)) + '</channel></rss>').encode()
        entries = fetch.parse_feed(raw, NOW)
        self.assertEqual(len(entries), 8)
        self.assertEqual([r["rank"] for r in entries], list(range(1,9)))
        self.assertEqual(entries[0]["title"], "RSS7")
        with self.assertRaises(ValueError):
            fetch.parse_feed(b"<rss><channel><item></rss>", NOW)

    def test_github_html_structure_and_true_native_rank(self):
        markup = ('<article class="extra Box-row"><h2><a href="/o/p"><span>o</span>/p</a></h2>'
                  '<p class="muted col-9">Native description</p><span>1,234 stars today</span></article>'
                  '<article class="Box-row"><h2><a href="/z/q">z/q</a></h2></article>')
        result = fetch.parse_github(markup)
        self.assertEqual([(r["title"],r["rank"]) for r in result], [("o/p",1),("z/q",2)])
        self.assertEqual(result[0]["signal"], "今日 +1,234 ★")
        self.assertEqual(result[0]["summary"], "Native description")
        self.assertEqual(result[1]["signal"], "今日趋势")
        with self.assertRaises(ValueError):
            fetch.parse_github("<html>layout changed</html>")

    def test_transluce_semantic_cards(self):
        raw = '<article><p><span>Dec 18, 2026</span></p><h3><a href="/research-example">Research</a></h3></article>' \
              '<article><p><span>Nov 10, 2026</span></p><h3><a href="/old">Old</a></h3></article>'
        result = fetch.parse_transluce(raw, NOW)
        self.assertEqual([(r["title"], r["url"]) for r in result], [("Research", "https://transluce.org/research-example")])
        with self.assertRaises(ValueError):
            fetch.parse_transluce("<html>changed</html>", NOW)

    def test_distinct_objects_not_fuzzy_collapsed(self):
        self.assertNotEqual(fetch.canonical_id("https://arxiv.org/abs/2612.11111"),
                            fetch.canonical_id("https://arxiv.org/abs/2612.11112"))
        self.assertNotEqual(fetch.canonical_id("https://github.com/o/p/releases/tag/v1"),
                            fetch.canonical_id("https://github.com/o/p/releases/tag/v2"))
        self.assertEqual(fetch.canonical_id("https://arxiv.org/pdf/2612.11111v2"),
                         fetch.canonical_id("https://huggingface.co/papers/2612.11111"))


if __name__ == "__main__":
    unittest.main()

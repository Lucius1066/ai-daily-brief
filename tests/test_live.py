import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import brief_cli as cli
from scripts import fetch_candidates as fetch


NOW = datetime(2026, 12, 24, 8, 41, 58, tzinfo=timezone.utc)
OK = {"hackernews": {"ok": True, "count": 35}}
BAD = {"hackernews": {"ok": False, "count": 0}}


def raw(i, source="hackernews", **overrides):
    return {
        "title": f"Distinct engineering item {i}", "url": f"https://example.test/{i}",
        "source": source, "rank": 1, "arxiv_id": None, "github_repo": None,
        "summary": "", "published_at": NOW.isoformat(),
        "signal": {"rank": 1, "points": 50}, **overrides,
    }


def candidate(cid, score, meta=1.0):
    return {"canonical_id": cid, "primary_url": "https://example.test/" + cid,
            "title": cid, "summary": "Original source summary",
            "sources": ["hackernews"], "signals": {"hackernews": {"rank": 1}},
            "source_count": 1, "meta_score": meta, "published_at": NOW.isoformat(),
            "links": [], "fixture_heat": score}


def fake_heat(item, **kwargs):
    return item["fixture_heat"], {}


class OfflineTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        self.paths = {
            "LIVE_STATE_PATH": base / "state.json",
            "LIVE_JSON_PATH": base / "live.json",
            "QUEUE_PATH": base / "queue.json",
            "ANALYSES_PATH": base / "analyses.json",
            "SUMMARIES_PATH": base / "summaries.json",
            "PREFS_PATH": base / "preferences.json",
        }
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.multiple(fetch, **self.paths))
        self.stack.enter_context(patch.multiple(cli, LIVE_JSON=self.paths["LIVE_JSON_PATH"],
            QUEUE_PATH=self.paths["QUEUE_PATH"], SUMMARIES_PATH=self.paths["SUMMARIES_PATH"],
            ANALYSES_PATH=self.paths["ANALYSES_PATH"], PREFS_PATH=self.paths["PREFS_PATH"]))
        self.stack.enter_context(patch.object(fetch, "compute_heat_with_decay", side_effect=fake_heat))

    def read(self, key):
        return json.loads(self.paths[key].read_text())

    def run_live(self, candidates, when=NOW, status=OK):
        return fetch.update_live_state_and_export(candidates, status, now=when)

    def test_historical_mixed_rank_regression(self):
        # Historical old/final positions from dd3e867e. Raw inputs for this
        # fixture intentionally place them at the positions used by the old
        # buggy rank comparison (35 and 6). Heat is stubbed to reconstruct the
        # known final positions. Not a replay of unpublished raw upstream data.
        rust = "url:https://vectorware.com/blog/beating-cuda-with-ordinary-rust"
        deepmind = "url:https://deepmind.google/blog/bringing-real-time-security-oversight-to-ai-agents"
        prev_at = (NOW - timedelta(hours=4)).isoformat()
        fetch.write_json(self.paths["LIVE_STATE_PATH"], {
            "runs": 3, "updated_at": prev_at,
            "items": {rust: {"last_rank": 23, "last_seen_at": prev_at}, deepmind: {"last_rank": 36, "last_seen_at": prev_at}},
        })
        final = [candidate(f"filler-{i}", 100-i) for i in range(1, 36)]
        final[19] = candidate(rust, 80)
        final[34] = candidate(deepmind, 65)
        raw_order = [it for it in final if it["canonical_id"] not in {rust, deepmind}]
        raw_order.insert(5, final[34])
        raw_order.append(final[19])
        self.run_live(raw_order)
        live = {i["id"]: i for i in self.read("LIVE_JSON_PATH")["items"]}
        self.assertEqual((live[rust]["rank"], live[rust]["rank_delta"], live[rust]["status"]), (20, 3, "rising"))
        self.assertEqual((live[deepmind]["rank"], live[deepmind]["rank_delta"], live[deepmind]["status"]), (35, 1, "steady"))

    def test_identical_board_no_false_rank_delta(self):
        cands = [candidate("low", 20, 5), candidate("high", 95, 1), candidate("middle", 50, 3)]
        self.run_live(cands)
        self.run_live(list(reversed(cands)), NOW + timedelta(hours=4))
        board = self.read("LIVE_JSON_PATH")["items"]
        self.assertEqual([it["id"] for it in board], ["high", "middle", "low"])
        self.assertTrue(all(it["rank_delta"] == 0 and it["status"] == "steady" for it in board))

    def test_returning_candidate_not_compared_to_stale_rank(self):
        cands = [candidate("a", 75), candidate("b", 95)]
        self.run_live(cands)
        self.run_live([cands[0]], NOW + timedelta(hours=4))
        self.run_live(cands, NOW + timedelta(hours=8))
        b = self.read("LIVE_STATE_PATH")["items"]["b"]
        self.assertEqual((b["seen_runs"], b["consecutive_runs"]), (2, 1))
        board = self.read("LIVE_JSON_PATH")["items"]
        self.assertEqual(board[0]["rank_delta"], 0)

    def test_window_keeps_fallen_and_filters_observations(self):
        self.run_live([candidate("early", 97), candidate("drop", 60)])
        self.run_live([candidate("later", 65), candidate("early", 40)], NOW + timedelta(hours=25))
        queue = self.read("QUEUE_PATH")
        self.assertIn("drop", queue["items"])
        self.assertNotIn("drop", [i["id"] for i in self.read("LIVE_JSON_PATH")["items"]])
        full = cli.get_window_items(queue, 48, NOW + timedelta(hours=25))
        recent = cli.get_window_items(queue, 24, NOW + timedelta(hours=25))
        self.assertEqual([i["id"] for i in full], ["early", "later", "drop"])
        self.assertEqual([(i["id"], i["peak_heat"]) for i in recent], [("later", 65), ("early", 40)])
        self.run_live([candidate("later", 65)], NOW + timedelta(hours=49))
        self.assertNotIn("drop", self.read("QUEUE_PATH")["items"])

    def test_seed_last_snapshot_only(self):
        at = NOW - timedelta(hours=4)
        fetch.write_json(self.paths["LIVE_JSON_PATH"], {"generated_at": at.isoformat(), "items": [
            dict(id="legacy", title="Legacy", heat_index=80, zh_summary={"tldr": "old"})]})
        self.run_live([candidate("newer", 70)])
        item = self.read("QUEUE_PATH")["items"]["legacy"]
        self.assertEqual(item["observations"], [{"at": at.isoformat(), "rank": 1, "heat_index": 80}])
        self.assertNotIn("zh_summary", item["item"])

    def test_cli_writes_summary_only_and_late_archive(self):
        self.run_live([candidate("article", 80)])
        old = {k: p.read_bytes() for k, p in self.paths.items() if p.exists()}
        with patch("sys.argv", ["brief_cli.py", "set-summary", "--id", "article", "--tldr", "核实", "--why", "价值", "--caveats", "局限"]):
            with contextlib.redirect_stdout(io.StringIO()):
                cli.main()
        self.assertEqual({k: self.paths[k].read_bytes() for k in old}, old)
        summary = self.read("SUMMARIES_PATH")["summaries"]["article"]
        self.assertEqual(summary["item"]["id"], "article")
        # Cache is authoritative immediately, even before the next projection.
        with patch("sys.argv", ["brief_cli.py", "top", "--missing-summary"]):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                cli.main()
        self.assertEqual(output.getvalue(), "")
        with patch.object(cli, "read_candidate_window", return_value=[{
                **summary["item"], "peak_heat": 80, "best_window_rank": 1, "last_observed_at": NOW.isoformat()}]):
            with patch("sys.argv", ["brief_cli.py", "top", "--window-hours", "24", "--missing-summary"]):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    cli.main()
        self.assertEqual(output.getvalue(), "")
        self.run_live([candidate("article", 82)], NOW + timedelta(hours=4))
        self.assertEqual(self.read("LIVE_JSON_PATH")["items"][0]["zh_summary"]["tldr"], "核实")
        self.run_live([candidate("other", 70)], NOW + timedelta(hours=60))
        archived = self.read("ANALYSES_PATH")["items"][0]
        self.assertEqual((archived["id"], archived["zh_summary"]["caveats"]), ("article", "局限"))
        self.assertNotIn("item", archived["zh_summary"])

    def test_empty_failed_refresh_leaves_all_outputs_unchanged(self):
        self.run_live([candidate("old", 95)])
        original = {p: p.read_bytes() for p in self.paths.values() if p.exists()}
        with self.assertRaises(RuntimeError):
            self.run_live([], NOW + timedelta(hours=4), status=BAD)
        self.assertEqual({p: p.read_bytes() for p in original}, original)

    def test_partial_outage_does_not_report_rise(self):
        self.run_live([candidate(str(i), 90-i) for i in range(6)])
        self.run_live([candidate("5", 90)], NOW + timedelta(hours=4),
                      status={**OK, "huggingface": {"ok": False, "count": 0}})
        self.assertEqual(self.read("LIVE_JSON_PATH")["items"][0]["rank_delta"], 0)

    def test_main_offline_end_to_end(self):
        # Exact scheduled entrypoint, with all seven source functions mocked;
        # no network, no GitHub discussion, no real model.
        c = raw("stub")
        with patch.object(fetch, "fetch_hacker_news", return_value=[c]), \
             patch.object(fetch, "fetch_hf_daily_papers", return_value=[raw("p", "huggingface")]), \
             patch.object(fetch, "fetch_alphaxiv", return_value=[raw("q", "alphaxiv")]), \
             patch.object(fetch, "fetch_github_trending", return_value=[raw("r", "github_trending")]), \
             patch.object(fetch, "fetch_lab_rss", return_value=[]), \
             patch.object(fetch, "compute_heat_with_decay", return_value=(81, {})), \
             patch("sys.argv", ["fetch_candidates.py", "--live"]), \
             contextlib.redirect_stdout(io.StringIO()):
            fetch.main()
        self.assertTrue(self.read("LIVE_JSON_PATH")["items"])
        self.assertTrue(self.read("QUEUE_PATH")["items"])
        self.assertEqual(len(self.read("LIVE_JSON_PATH")["source_status"]), 7)


class MergeTests(unittest.TestCase):
    def test_distinct_papers_with_same_title_not_merged_even_with_same_repo(self):
        x = raw("a", "huggingface", arxiv_id="2612.11111", github_repo="org/shared")
        y = raw("a", "alphaxiv", arxiv_id="2612.11112", github_repo="org/shared")
        g = raw("repo", "github_trending", url="https://github.com/org/shared", github_repo="org/shared")
        first = fetch.merge_and_rank([x, y, g], set())
        second = fetch.merge_and_rank([g, y, x], set())
        self.assertEqual(first, second)
        self.assertEqual({i["canonical_id"] for i in first}, {"arxiv:2612.11111", "arxiv:2612.11112", "gh:org/shared"})

    def test_two_repo_release_urls_remain_distinct(self):
        x = raw("a", "hackernews", url="https://github.com/org/project/releases/tag/v1", github_repo="org/project")
        y = raw("a", "openai_blog", url="https://github.com/org/project/releases/tag/v2", github_repo="org/project")
        self.assertEqual(len(fetch.merge_and_rank([x, y], set())), 2)

    def test_same_arxiv_id_still_merges(self):
        x = raw("a", "hackernews", arxiv_id="2612.11111")
        y = raw("a", "huggingface", arxiv_id="2612.11111")
        merged = fetch.merge_and_rank([x, y], set())
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["source_count"], 2)

    def test_heat_is_not_a_function_of_display_rank_delta(self):
        c = candidate("x", 75)
        steady = fetch.compute_heat_with_decay(c, status="steady", now=NOW, first_seen_at=NOW.isoformat())
        rising = fetch.compute_heat_with_decay(c, status="rising", rank_delta=30, now=NOW, first_seen_at=NOW.isoformat())
        self.assertEqual(steady, rising)


if __name__ == "__main__":
    unittest.main()


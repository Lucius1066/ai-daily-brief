#!/usr/bin/env python3
"""Deterministic CLI helper for OpenAI Dot (or any Agent) managing ai-daily-brief.

Avoids hand-editing JSON files inside an agent sandbox:
- `top`: inspect current 4h live items & see which lack Chinese summaries
- `set-summary`: safely write a Chinese analysis into data/summaries.json only (the 4h job owns generated page snapshots)
- `set-pref`: boost/demote a keyword or source in data/preferences.json
- `prefs`: list current preference weights
- `search`: search across live.json and historical docs/posts/*.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
from urllib.parse import urlparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LIVE_JSON = ROOT / "docs" / "data" / "live.json"
QUEUE_PATH = ROOT / "data" / "candidate_queue.json"
ANALYSES_PATH = ROOT / "docs" / "data" / "analyses.json"
SUMMARIES_PATH = ROOT / "data" / "summaries.json"
PREFS_PATH = ROOT / "data" / "preferences.json"
POSTS_DIR = ROOT / "docs" / "posts"


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


try:
    from .fetch_candidates import SOURCES, HISTORY_DIR, history_detail
except ImportError:
    from fetch_candidates import SOURCES, HISTORY_DIR, history_detail

SOURCE_ORDER = [s["id"] for s in SOURCES]


def unique_in_source_order(grouped: dict[str, list], source: str | None = None) -> list:
    """A presentation order, not a score. Keep each source's order unchanged."""
    result, seen = [], set()
    for sid in ([source] if source else SOURCE_ORDER):
        for item in grouped.get(sid, []):
            if item["id"] not in seen:
                result.append(item)
                seen.add(item["id"])
    return result


def get_window_items(queue: dict[str, Any], hours: int, now: datetime, source: str | None = None) -> list[dict[str, Any]]:
    cutoff = now - timedelta(hours=hours)
    grouped: dict[str, list] = {}
    for cid, entry in (queue.get("items") or {}).items():
        latest = {}
        for o in entry["observations"]:
            sid = o.get("source_id")
            if sid not in SOURCE_ORDER or (source and sid != source):
                continue
            if not cutoff <= datetime.fromisoformat(o["at"]) <= now:
                continue
            if sid not in latest or o["at"] > latest[sid]["at"]:
                latest[sid] = o
        for sid, o in latest.items():
            grouped.setdefault(sid, []).append({
                **entry["item"], "source_id": sid, "native_rank": o["rank"],
                "last_observed_at": o["at"],
            })
    # Newest observations first, then native rank within that source and round.
    # Never compare an HN position to a paper/blog score.
    for group in grouped.values():
        group.sort(key=lambda it: it["id"])
        group.sort(key=lambda it: it.get("native_rank") or 999)
        group.sort(key=lambda it: it["last_observed_at"], reverse=True)
    return unique_in_source_order(grouped, source)


def read_current_items(source: str | None = None) -> list[dict[str, Any]]:
    live = load_json(LIVE_JSON, {"items": []})
    if "boards" not in live:
        # Old JSON remains readable, but do not pretend its aggregate order is
        # the new native top-five layout.
        return [] if source else [{**it, "legacy": True} for it in live.get("items", [])]
    by_id = {it["id"]: it for it in live.get("items", [])}
    grouped = {b["id"]: [{**by_id[r["id"]], "source_id": b["id"], "native_rank": r["rank"],
                          "last_observed_at": r["observed_at"], "state": b["state"]}
                         for r in b["items"] if r["id"] in by_id]
               for b in live["boards"]}
    return unique_in_source_order(grouped, source)


def read_candidate_window(hours: int, source: str | None = None) -> list[dict[str, Any]]:
    if QUEUE_PATH.exists():
        return get_window_items(load_json(QUEUE_PATH, {}), hours, datetime.now(timezone.utc), source)
    # Prior aggregate snapshots are not native observations.
    return []


def cmd_top(args: argparse.Namespace) -> None:
    source = args.source or None
    if args.window_hours:
        items = read_candidate_window(args.window_hours, source)
    else:
        items = read_current_items(source)
    summaries = load_json(SUMMARIES_PATH, {"summaries": {}}).get("summaries") or {}
    if args.missing_summary:
        items = [it for it in items if not summaries.get(it["id"])]
    for idx, it in enumerate(items[: args.limit], start=1):
        has_zh = "ZH" if summaries.get(it["id"]) else "NO-ZH"
        position = "legacy snapshot" if it.get("legacy") else f"{it.get('source_id')} #{it.get('native_rank')}"
        flag = f" [{it['state']}]" if it.get("state") == "stale" else ""
        print(f"{idx:2d}. [{position}] [{has_zh}]{flag} {it.get('title')}")
        print(f"    id={it.get('id')} | pub={str(it.get('published_at') or '')[:16]} | url={it.get('url')}")
        if it.get("last_observed_at"):
            print(f"    last_observed={it['last_observed_at']}")


def find_candidate(cid, old=None):
    """Resolve known article metadata without querying a source or a model."""
    item = old.get("item") if isinstance(old, dict) else None
    queue = load_json(QUEUE_PATH, {"items": {}})
    item = (queue.get("items") or {}).get(cid, {}).get("item") or item
    for path in (LIVE_JSON, ANALYSES_PATH):
        if not item:
            item = next((it for it in load_json(path, {"items": []}).get("items", [])
                         if it["id"] == cid), None)
    if not item and HISTORY_DIR.exists():
        for source_path in sorted(HISTORY_DIR.glob("*.json")):
            history_data = load_json(source_path, {})
            record = next((r for r in history_data.get("items", []) if r["id"] == cid), None)
            if record:
                item = history_detail(history_data["source"], record)
                break
    return {k: v for k, v in item.items() if k != "zh_summary"} if item else None


def cmd_prepare_summary(args):
    """Export bounded, labeled evidence for a caller-chosen summarizer; never call it."""
    summaries = load_json(SUMMARIES_PATH, {"summaries": {}}).get("summaries") or {}
    cid = args.id.strip()
    item = find_candidate(cid, summaries.get(cid))
    if not item:
        raise SystemExit("Unknown candidate ID")
    if args.article_file:
        path = Path(args.article_file)
        if path.stat().st_size > 5_000_000:
            raise SystemExit("Article file exceeds 5 MB; supply extracted text instead")
        body = path.read_text(encoding="utf-8")
        kind = "supplied_text"
        if args.format == "html":
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(body, "html.parser")
            for node in soup.select("script, style, nav, footer, noscript"):
                node.decompose()
            scope = soup.select_one("main") or soup.select_one("article")
            if not scope:
                raise SystemExit("No semantic article body; supply extracted text instead")
            body = scope.get_text("\n", strip=True)
            kind = "supplied_html_text"
    else:
        body = item.get("summary", "")
        kind = "source_excerpt"
    body = body.strip()
    if not body:
        raise SystemExit("No source text available; supply --article-file from the original")
    bounded = body[:args.max_chars]
    payload = {"id": cid, "title": item["title"], "source_url": item["url"],
               "links": item.get("links", []), "text": bounded, "input_kind": kind,
               "truncated": len(body) > len(bounded),
               "input_sha256": hashlib.sha256(bounded.encode("utf-8")).hexdigest(),
               "requires_review": True,
               "output_fields": ["tldr", "why", "caveats", "evidence_urls"]}
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def validate_analysis(value):
    """Validate structured offline model/agent output; not a factuality judge."""
    if not isinstance(value, dict):
        raise ValueError("Analysis JSON must be an object")
    result = {}
    for key in ("tldr", "why", "caveats"):
        if not isinstance(value.get(key), str) or not value[key].strip():
            raise ValueError(f"Analysis requires nonempty {key}")
        if len(value[key]) > 4000:
            raise ValueError(f"{key} exceeds 4000 characters")
        result[key] = value[key].strip()
    evidence = value.get("evidence_urls")
    if not isinstance(evidence, list) or not evidence or len(evidence) > 10:
        raise ValueError("Provide 1–10 reviewed evidence URLs")
    for url in evidence:
        if not isinstance(url, str) or urlparse(url).scheme not in ("http", "https") or not urlparse(url).hostname:
            raise ValueError("Evidence must use HTTP(S) URLs")
    result["evidence_urls"] = list(dict.fromkeys(evidence))
    digest = value.get("input_sha256")
    if digest is not None:
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Invalid input_sha256")
        result["input_sha256"] = digest
    if value.get("model") is not None:
        if not isinstance(value["model"], str) or not value["model"].strip() or len(value["model"]) > 200:
            raise ValueError("Invalid model label")
        result["model"] = value["model"].strip()
    if value.get("input_kind") is not None:
        if value["input_kind"] not in ("supplied_text", "supplied_html_text", "source_excerpt"):
            raise ValueError("Invalid input_kind")
        result["input_kind"] = value["input_kind"]
        if value["input_kind"] == "source_excerpt" and "简介" not in result["tldr"]:
            raise ValueError("Excerpt-only analysis must label its TLDR as 简介; do not claim a full-source review")
    return result


def cmd_set_summary(args: argparse.Namespace) -> None:
    data = load_json(SUMMARIES_PATH, {"summaries": {}})
    summaries = data.setdefault("summaries", {})
    cid = args.id.strip()
    if not cid:
        raise SystemExit("Provide a nonempty candidate ID")
    item = find_candidate(cid, summaries.get(cid))
    if args.analysis_json:
        if not item:
            raise SystemExit("Structured analysis requires a known candidate ID")
        try:
            entry = validate_analysis(load_json(Path(args.analysis_json), None))
        except (ValueError, OSError) as exc:
            raise SystemExit(str(exc)) from exc
    else:
        if not args.tldr.strip():
            raise SystemExit("Provide a nonempty summary")
        entry = {"tldr": args.tldr.strip(), "why": args.why.strip(), "caveats": args.caveats.strip()}
    entry["updated_at"] = datetime.now(timezone.utc).isoformat()
    if item:
        # Keep context even if this article leaves the candidate window before approval.
        entry["item"] = item
    summaries[cid] = entry
    save_json(SUMMARIES_PATH, data)
    print(f"Saved Chinese summary for {cid} in data/summaries.json. Approval on main triggers a summary-only projection.")


def cmd_set_pref(args: argparse.Namespace) -> None:
    prefs = load_json(PREFS_PATH, {"keywords": {}, "sources": {}})
    bucket_name = "sources" if args.source else "keywords"
    key = (args.source or args.keyword or "").strip().lower()
    if not key:
        raise SystemExit("Provide --keyword or --source")

    bucket = prefs.setdefault(bucket_name, {})
    if args.weight == 0:
        bucket.pop(key, None)
        print(f"Removed {bucket_name} preference for '{key}'.")
    else:
        clamped = max(-25, min(25, args.weight))
        bucket[key] = {
            "weight": clamped,
            "note": args.note.strip(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        print(f"Set {bucket_name} preference '{key}' = {clamped:+d}.")
    save_json(PREFS_PATH, prefs)
    print("Stored for legacy compatibility only; independent source boards ignore preferences.")


def cmd_prefs(_: argparse.Namespace) -> None:
    prefs = load_json(PREFS_PATH, {"keywords": {}, "sources": {}})
    print(json.dumps(prefs, ensure_ascii=False, indent=2))


def cmd_search(args: argparse.Namespace) -> None:
    q = args.query.strip().lower()
    hits = 0
    live = load_json(LIVE_JSON, {"items": []})
    summaries = load_json(SUMMARIES_PATH, {"summaries": {}}).get("summaries") or {}
    entries = {it["id"]: it for it in live.get("items") or []}
    for it in read_candidate_window(48) + (load_json(ANALYSES_PATH, {"items": []}).get("items") or []):
        entries.setdefault(it["id"], it)
    if HISTORY_DIR.exists():
        for path in sorted(HISTORY_DIR.glob("*.json")):
            data = load_json(path, {})
            for record in data.get("items", []):
                entries.setdefault(record["id"], history_detail(data["source"], record))
    for cid, entry in summaries.items():
        if isinstance(entry, dict) and entry.get("item"):
            entries.setdefault(cid, entry["item"])
    for cid, it in entries.items():
        hay = f"{it.get('title', '')} {it.get('summary', '')} {json.dumps(summaries.get(cid) or {}, ensure_ascii=False)}".lower()
        if q in hay:
            hits += 1
            print(f"{it.get('title')}  <{cid}>")

    if POSTS_DIR.exists():
        for p in sorted(POSTS_DIR.glob("*.md"), reverse=True):
            text = p.read_text(encoding="utf-8")
            if q in text.lower():
                hits += 1
                print(f"[POST {p.stem}] Matched in {p.relative_to(ROOT)}")

    if hits == 0:
        print(f"No matches for '{args.query}'.")


def main() -> None:
    parser = argparse.ArgumentParser(description="CLI helper for Dot / Agents operating ai-daily-brief.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_top = sub.add_parser("top", help="Show top live items.")
    p_top.add_argument("--limit", type=int, default=15)
    p_top.add_argument("--missing-summary", action="store_true", help="Only show items without Chinese summary.")
    p_top.add_argument("--window-hours", type=int, choices=range(1, 49), metavar="1..48",
                       help="Inspect native observations in the past N hours (default: current boards).")
    p_top.add_argument("--source", choices=SOURCE_ORDER, help="Show only one source in native order.")
    p_top.set_defaults(func=cmd_top)

    p_prepare = sub.add_parser("prepare-summary", help="Export known metadata and supplied original text, with no network/model calls.")
    p_prepare.add_argument("--id", required=True)
    p_prepare.add_argument("--article-file", help="Optional local original HTML or extracted text, obtained separately")
    p_prepare.add_argument("--format", choices=["text", "html"], default="text")
    p_prepare.add_argument("--max-chars", type=int, choices=range(1, 100001), metavar="1..100000", default=24000)
    p_prepare.set_defaults(func=cmd_prepare_summary)

    p_sum = sub.add_parser("set-summary", help="Write Chinese summary cache; approval on main projects it to the site.")
    p_sum.add_argument("--id", required=True, help="Canonical ID (e.g. arxiv:2612.37438 or url:...).")
    summary_input = p_sum.add_mutually_exclusive_group(required=True)
    summary_input.add_argument("--tldr", help="Core Chinese summary (2-3 sentences).")
    summary_input.add_argument("--analysis-json", help="Import a reviewed structured analysis JSON from a local file.")
    p_sum.add_argument("--why", default="", help="Why it matters.")
    p_sum.add_argument("--caveats", default="", help="Key facts and limitations.")
    p_sum.set_defaults(func=cmd_set_summary)

    p_pref = sub.add_parser("set-pref", help="Adjust keyword or source preference weight (-25 to +25, 0 to remove).")
    p_pref.add_argument("--keyword", default="", help="Keyword to boost/demote.")
    p_pref.add_argument("--source", default="", help="Source name to boost/demote (e.g. hackernews, alphaxiv).")
    p_pref.add_argument("--weight", type=int, required=True, help="Integer weight in [-25, 25], 0 removes.")
    p_pref.add_argument("--note", default="", help="Optional reason.")
    p_pref.set_defaults(func=cmd_set_pref)

    p_prefs = sub.add_parser("prefs", help="Show current preferences.")
    p_prefs.set_defaults(func=cmd_prefs)

    p_search = sub.add_parser("search", help="Search live feed and historical briefs.")
    p_search.add_argument("query")
    p_search.set_defaults(func=cmd_search)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

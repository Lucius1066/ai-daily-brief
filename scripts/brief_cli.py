#!/usr/bin/env python3
"""Deterministic CLI helper for OpenAI Dot (or any Agent) managing ai-daily-brief.

Avoids hand-editing JSON files inside an agent sandbox:
- `top`: inspect current 4h live items & see which lack Chinese summaries
- `set-summary`: safely write a Chinese analysis into data/summaries.json and sync docs/data/live.json
- `set-pref`: boost/demote a keyword or source in data/preferences.json
- `prefs`: list current preference weights
- `search`: search across live.json and historical docs/posts/*.md
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LIVE_JSON = ROOT / "docs" / "data" / "live.json"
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


def cmd_top(args: argparse.Namespace) -> None:
    live = load_json(LIVE_JSON, {"items": []})
    items = live.get("items") or []
    if args.missing_summary:
        items = [it for it in items if not it.get("zh_summary")]
    for idx, it in enumerate(items[: args.limit], start=1):
        srcs = ",".join(s.get("label", "") for s in (it.get("sources") or []))
        has_zh = "ZH" if it.get("zh_summary") else "NO-ZH"
        print(f"{idx:2d}. [heat={it.get('heat_index'):2d}] [{has_zh}] ({srcs}) {it.get('title')}")
        print(f"    id={it.get('id')} | pub={str(it.get('published_at') or '')[:16]} | url={it.get('url')}")


def cmd_set_summary(args: argparse.Namespace) -> None:
    data = load_json(SUMMARIES_PATH, {"summaries": {}})
    summaries = data.setdefault("summaries", {})
    entry = {
        "tldr": args.tldr.strip(),
        "why": args.why.strip(),
        "caveats": args.caveats.strip(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    summaries[args.id.strip()] = entry
    save_json(SUMMARIES_PATH, data)

    # Immediately mirror into docs/data/live.json if this item is currently live
    if LIVE_JSON.exists():
        live = load_json(LIVE_JSON, {})
        updated_live = False
        for it in live.get("items") or []:
            if it.get("id") == args.id.strip():
                it["zh_summary"] = entry
                updated_live = True
        if updated_live:
            save_json(LIVE_JSON, live)

    print(f"Saved Chinese summary for {args.id.strip()} in data/summaries.json (and synced live.json).")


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


def cmd_prefs(_: argparse.Namespace) -> None:
    prefs = load_json(PREFS_PATH, {"keywords": {}, "sources": {}})
    print(json.dumps(prefs, ensure_ascii=False, indent=2))


def cmd_search(args: argparse.Namespace) -> None:
    q = args.query.strip().lower()
    hits = 0
    live = load_json(LIVE_JSON, {"items": []})
    for it in live.get("items") or []:
        hay = f"{it.get('title', '')} {it.get('summary', '')} {json.dumps(it.get('zh_summary') or {}, ensure_ascii=False)}".lower()
        if q in hay:
            hits += 1
            print(f"[LIVE heat={it.get('heat_index')}] {it.get('title')}  <{it.get('id')}>")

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
    p_top.set_defaults(func=cmd_top)

    p_sum = sub.add_parser("set-summary", help="Write Chinese summary into data/summaries.json and sync live.json.")
    p_sum.add_argument("--id", required=True, help="Canonical ID (e.g. arxiv:2612.37438 or url:...).")
    p_sum.add_argument("--tldr", required=True, help="Core Chinese summary (2-3 sentences).")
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

#!/usr/bin/env python3
"""Sync docs/_sidebar.md, docs/README.md, and data/seen.json after adding a brief."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
POSTS_DIR = DOCS_DIR / "posts"
SEEN_PATH = ROOT / "data" / "seen.json"
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")


def extract_post_meta(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    date_str = path.stem
    title = f"AI 早报 {date_str}"
    summary = ""

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            title = stripped[2:].strip()
            break

    # Extract first blockquote or bullet under overview as short teaser
    in_overview = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("> "):
            summary = stripped[2:].strip()
            break
        if stripped.startswith("## ") and ("总览" in stripped or "概览" in stripped):
            in_overview = True
            continue
        if in_overview and stripped.startswith("- "):
            summary = stripped[2:].strip()
            break

    return {
        "date": date_str,
        "title": title,
        "summary": summary[:120],
        "rel_path": f"posts/{path.name}",
    }


def list_posts() -> list[dict[str, str]]:
    if not POSTS_DIR.exists():
        return []
    posts = []
    for p in POSTS_DIR.iterdir():
        if p.is_file() and DATE_RE.match(p.name):
            posts.append(extract_post_meta(p))
    posts.sort(key=lambda x: x["date"], reverse=True)
    return posts


def write_sidebar(posts: list[dict[str, str]]) -> None:
    lines = [
        "- [首页](/)",
        "",
        "- 每日早报",
    ]
    if not posts:
        lines.append("  - 暂无归档")
    else:
        for post in posts:
            lines.append(f"  - [{post['date']}]({post['rel_path']})")

    (DOCS_DIR / "_sidebar.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_readme(posts: list[dict[str, str]]) -> None:
    lines = [
        "# AI Daily Brief",
        "",
        "> 聚合 **Hacker News**、**Hugging Face Daily Papers**、**alphaXiv**、**GitHub Trending** 与核心 AI 实验室动态的每日技术早报。",
        "",
    ]

    if posts:
        latest = posts[0]
        lines.extend([
            "## 最新一期",
            "",
            f"👉 **[{latest['title']}]({latest['rel_path']})**",
            "",
        ])
        if latest["summary"]:
            lines.extend([f"{latest['summary']}", ""])

        lines.extend([
            "## 历史归档",
            "",
            "| 日期 | 标题 | 摘要 |",
            "| --- | --- | --- |",
        ])
        for post in posts:
            teaser = post["summary"].replace("|", "\\|")
            title = post["title"].replace("|", "\\|")
            lines.append(f"| {post['date']} | [{title}]({post['rel_path']}) | {teaser} |")
        lines.append("")
    else:
        lines.extend([
            "## 暂无早报",
            "",
            "请运行采集脚本并生成第一期 `docs/posts/YYYY-MM-DD.md`。",
            "",
        ])

    lines.extend([
        "---",
        "",
        "由 Agent Skill 与 `scripts/fetch_candidates.py` 驱动，仓库地址：[Lucius1066/ai-daily-brief](https://github.com/Lucius1066/ai-daily-brief)。",
        "",
    ])

    (DOCS_DIR / "README.md").write_text("\n".join(lines), encoding="utf-8")


def update_seen(post_date: str, ids: list[str]) -> int:
    SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SEEN_PATH.exists():
        data = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
    else:
        data = {"seen": {}}
    seen = data.setdefault("seen", {})

    added = 0
    now_iso = datetime.now(timezone.utc).isoformat()
    for cid in ids:
        cid = cid.strip()
        if not cid:
            continue
        if cid not in seen:
            added += 1
        seen[cid] = {
            "published_in": post_date,
            "recorded_at": now_iso,
        }

    SEEN_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return added


def main() -> None:
    parser = argparse.ArgumentParser(description="Update Docsify index, sidebar, and seen.json.")
    parser.add_argument("--date", default="", help="Post date YYYY-MM-DD for seen.json attribution.")
    parser.add_argument(
        "--ids",
        default="",
        help="Comma-separated canonical IDs published in this issue (e.g. arxiv:2612.39604,gh:org/repo).",
    )
    args = parser.parse_args()

    posts = list_posts()
    write_sidebar(posts)
    write_readme(posts)

    ids = [x.strip() for x in args.ids.split(",") if x.strip()]
    added = 0
    if ids:
        post_date = args.date or (posts[0]["date"] if posts else datetime.now().strftime("%Y-%m-%d"))
        added = update_seen(post_date, ids)

    print(f"Synced {len(posts)} post(s) to docs/_sidebar.md and docs/README.md. Newly recorded seen IDs: {added}.")


if __name__ == "__main__":
    main()

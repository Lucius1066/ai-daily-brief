#!/usr/bin/env python3
"""Sync docs/data/forum.json, docs/_sidebar.md, docs/README.md, and data/seen.json."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
POSTS_DIR = DOCS_DIR / "posts"
FORUM_JSON = DOCS_DIR / "data" / "forum.json"
SEEN_PATH = ROOT / "data" / "seen.json"
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")
LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")

CATEGORIES = [
    {"id": "consensus", "name": "跨榜共识", "color": "#e45735", "desc": "同时登上 2 个及以上前沿榜单的高信号话题"},
    {"id": "papers", "name": "论文深挖", "color": "#0088cc", "desc": "Hugging Face Daily Papers、alphaXiv 与 arXiv 核心论文"},
    {"id": "labs", "name": "实验室动态", "color": "#7c3aed", "desc": "OpenAI、DeepMind、Anthropic 等官方研究与安全披露"},
    {"id": "engineering", "name": "工程与模型", "color": "#12a89d", "desc": "新模型发布、开源项目与 Hacker News 工程热点"},
    {"id": "digest", "name": "每日总览", "color": "#f59e0b", "desc": "每日早报脉络汇总与次级速览"},
]

SOURCE_META = [
    ("openai", "OA", "OpenAI", "#10a37f", ("openai",)),
    ("deepmind", "DM", "DeepMind", "#4285f4", ("deepmind",)),
    ("anthropic", "AN", "Anthropic", "#d97757", ("anthropic", "claude")),
    ("hackernews", "HN", "Hacker News", "#ff6600", ("hacker news", "hn #", "ycombinator")),
    ("huggingface", "HF", "Hugging Face", "#eab308", ("hugging face", "hf #", "huggingface.co")),
    ("alphaxiv", "αX", "alphaXiv", "#6366f1", ("alphaxiv",)),
    ("github", "GH", "GitHub", "#24292f", ("github",)),
    ("arxiv", "arX", "arXiv", "#b31b1b", ("arxiv",)),
]


def detect_sources(text: str) -> list[dict[str, str]]:
    lower = text.lower()
    found: list[dict[str, str]] = []
    for sid, abbr, label, color, keys in SOURCE_META:
        if any(k in lower for k in keys):
            found.append({"id": sid, "abbr": abbr, "label": label, "color": color})
    if not found:
        found.append({"id": "web", "abbr": "AI", "label": "Web", "color": "#64748b"})
    return found


def infer_category(title: str, signal_line: str, body: str) -> str:
    combined = f"{title}\n{signal_line}\n{body}"
    if any(k in signal_line for k in ("跨榜", "双榜")):
        return "consensus"
    if any(k in signal_line for k in ("OpenAI", "DeepMind", "Anthropic")):
        return "labs"
    if any(k in signal_line for k in ("alphaXiv", "Hugging Face", "arXiv")):
        return "papers"
    if any(k in combined for k in ("OpenAI", "DeepMind", "Anthropic")) and "官方" in combined:
        return "labs"
    return "engineering"


def extract_tags(signal_line: str, body: str) -> list[str]:
    tags = re.findall(r"`([^`]+)`", signal_line)
    cleaned: list[str] = []
    for t in tags:
        t = t.strip()
        if t and t not in cleaned:
            cleaned.append(t)
    keyword_tags = [
        ("Agent", ("agent", "智能体")),
        ("RL", ("强化学习", "异步 rl", "rl ")),
        ("具身/3D", ("机器人", "具身", "三维", "3d")),
        ("安全对齐", ("对齐", "安全", "失控", "监督")),
        ("开源", ("开源", "github.com")),
    ]
    lower = f"{signal_line}\n{body}".lower()
    for tag, kws in keyword_tags:
        if any(k in lower for k in kws) and tag not in cleaned:
            cleaned.append(tag)
    return cleaned[:5]


def compute_topic_heat_index(kind: str, signal_line: str, source_count: int, rank: int) -> int:
    """Produce a consistent 0-100 Heat Index for forum.json topics."""
    if kind == "digest":
        return 100
    if kind == "quick_hit":
        base = 64 - min(10, max(0, rank - 101) * 2)
        if any(k in signal_line for k in ("#1", "#2", "618 pts")):
            base += 8
        return max(50, min(78, base))

    # Deep dive: base by rank + consensus + concrete engagement hints
    score = 62.0 - min(12.0, (rank - 1) * 2.5)
    if source_count >= 2 or "跨榜" in signal_line or "双榜" in signal_line:
        score += 18.0
    if re.search(r"(\d{3,})\s*(pts|票|Stars)", signal_line, re.I):
        score += 12.0
    elif re.search(r"#1\b", signal_line):
        score += 8.0
    return max(55, min(98, round(score)))


def parse_structured_fields(body: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for key in ("来源与信号", "是什么", "为什么值得关注", "关键事实与局限", "原始链接"):
        m = re.search(rf"(?m)^-\s+\*\*{key}\*\*[：:]\s*(.+)$", body)
        if m:
            fields[key] = m.group(1).strip()
    return fields


def parse_post_file(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    text = path.read_text(encoding="utf-8")
    date_str = path.stem

    h1_match = re.search(r"^#\s+(.+)$", text, re.M)
    main_title = h1_match.group(1).strip() if h1_match else f"AI 早报 {date_str}"

    lead_match = re.search(r"^>\s+(.+)$", text, re.M)
    lead = lead_match.group(1).strip() if lead_match else ""

    overview = ""
    m_ov = re.search(r"##\s+今日总览\s*(.*?)(?:\n---|\n##\s+)", text, re.S)
    if m_ov:
        overview = m_ov.group(1).strip()

    deep_section = ""
    m_deep = re.search(r"##\s+精选深挖\s*(.*?)(?:\n---|\n##\s+次级速览|$)", text, re.S)
    if m_deep:
        deep_section = m_deep.group(1).strip()

    quick_section = ""
    m_qh = re.search(r"##\s+次级速览\s*(.*)$", text, re.S)
    if m_qh:
        quick_section = m_qh.group(1).strip()

    topics: list[dict[str, Any]] = []

    # 1. Daily overview pinned topic
    overview_bullets = [ln.strip()[2:].strip() for ln in overview.splitlines() if ln.strip().startswith("- ")]
    topics.append({
        "id": f"{date_str}-digest",
        "date": date_str,
        "kind": "digest",
        "pinned": True,
        "title": f"【每日总览】{main_title}",
        "category": "digest",
        "tags": ["每日早报", date_str],
        "excerpt": lead or (overview_bullets[0] if overview_bullets else ""),
        "sources": [
            {"id": "alphaxiv", "abbr": "αX", "label": "alphaXiv", "color": "#6366f1"},
            {"id": "huggingface", "abbr": "HF", "label": "Hugging Face", "color": "#eab308"},
            {"id": "hackernews", "abbr": "HN", "label": "Hacker News", "color": "#ff6600"},
            {"id": "openai", "abbr": "OA", "label": "AI Labs", "color": "#10a37f"},
        ],
        "source_count": 7,
        "heat_index": 100,
        "heat": "—",
        "fields": {"今日脉络": lead},
        "bullets": overview_bullets,
        "links": [],
        "raw_markdown": text,
    })

    # 2. Deep-dive topics
    chunks = re.split(r"(?m)^###\s+", deep_section)
    idx = 0
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        idx += 1
        lines = chunk.splitlines()
        heading = re.sub(r"^\d+\.\s*", "", lines[0].strip())
        body = "\n".join(lines[1:]).strip()
        fields = parse_structured_fields(body)
        signal_line = fields.get("来源与信号", "")
        links = [{"label": lbl, "url": url} for lbl, url in LINK_RE.findall(body)]
        sources = detect_sources(f"{signal_line}\n{body}")
        category = infer_category(heading, signal_line, body)
        tags = extract_tags(signal_line, body)
        source_count = max(1, len([s for s in sources if s["id"] != "arxiv"]))
        if "跨榜" in signal_line or "双榜" in signal_line:
            source_count = max(2, source_count)

        heat_idx = compute_topic_heat_index("deep_dive", signal_line, source_count, idx)
        topics.append({
            "id": f"{date_str}-t{idx}",
            "date": date_str,
            "kind": "deep_dive",
            "pinned": False,
            "rank": idx,
            "title": heading,
            "category": category,
            "tags": tags,
            "excerpt": fields.get("是什么") or body.splitlines()[0][:180],
            "signal_text": signal_line,
            "sources": sources[:4],
            "source_count": source_count,
            "heat_index": heat_idx,
            "heat": str(heat_idx),
            "fields": fields,
            "links": links,
            "raw_markdown": f"### {heading}\n\n{body}",
        })

    # 3. Quick-hit topics
    q_idx = 0
    for line in quick_section.splitlines():
        s = line.strip()
        if not s.startswith("- "):
            continue
        q_idx += 1
        content = s[2:].strip()
        links = [{"label": lbl, "url": url} for lbl, url in LINK_RE.findall(content)]
        title_m = re.match(r"\*\*\[([^\]]+)\]\(([^)]+)\)\*\*", content)
        q_title = title_m.group(1) if title_m else re.sub(r"[\*`\[\]]", "", content)[:60]
        # Clean excerpt after colon
        parts = re.split(r"[：:]", content, maxsplit=1)
        excerpt = parts[1].strip() if len(parts) > 1 else content
        sources = detect_sources(content)
        cat = infer_category(q_title, content, content)
        if cat == "consensus":
            cat = "papers"
        q_heat = compute_topic_heat_index("quick_hit", content, len(sources), 100 + q_idx)
        topics.append({
            "id": f"{date_str}-q{q_idx}",
            "date": date_str,
            "kind": "quick_hit",
            "pinned": False,
            "rank": 100 + q_idx,
            "title": q_title,
            "category": cat,
            "tags": ["速览"] + extract_tags(content, content)[:3],
            "excerpt": re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", excerpt),
            "signal_text": "",
            "sources": sources[:3],
            "source_count": len(sources),
            "heat_index": q_heat,
            "heat": str(q_heat),
            "fields": {"速览要点": re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", excerpt)},
            "links": links,
            "raw_markdown": content,
        })

    issue_meta = {
        "date": date_str,
        "title": main_title,
        "summary": lead[:140],
        "rel_path": f"posts/{path.name}",
        "topic_count": len(topics) - 1,
    }
    return issue_meta, topics


def build_all() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not POSTS_DIR.exists():
        return [], []
    post_files = sorted(
        [p for p in POSTS_DIR.iterdir() if p.is_file() and DATE_RE.match(p.name)],
        key=lambda p: p.name,
        reverse=True,
    )
    issues: list[dict[str, Any]] = []
    all_topics: list[dict[str, Any]] = []
    for pf in post_files:
        issue_meta, topics = parse_post_file(pf)
        issues.append(issue_meta)
        all_topics.extend(topics)
    return issues, all_topics


def write_forum_json(issues: list[dict[str, Any]], topics: list[dict[str, Any]]) -> None:
    FORUM_JSON.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "site": {
            "title": "AI Daily Brief",
            "subtitle": "前沿 AI 与工程话题元聚合论坛",
            "repo": "Lucius1066/ai-daily-brief",
            "discussions_url": "https://github.com/Lucius1066/ai-daily-brief/discussions",
        },
        "categories": CATEGORIES,
        "issues": issues,
        "topics": topics,
    }
    FORUM_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_sidebar(issues: list[dict[str, Any]]) -> None:
    lines = ["- [首页](/)", "", "- 每日早报"]
    for post in issues:
        lines.append(f"  - [{post['date']}]({post['rel_path']})")
    (DOCS_DIR / "_sidebar.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_readme(issues: list[dict[str, Any]]) -> None:
    lines = [
        "# AI Daily Brief",
        "",
        "> 聚合 **Hacker News**、**Hugging Face Daily Papers**、**alphaXiv**、**GitHub Trending** 与核心 AI 实验室动态的每日技术早报。",
        "",
    ]
    if issues:
        latest = issues[0]
        lines.extend(["## 最新一期", "", f"👉 **[{latest['title']}]({latest['rel_path']})**", ""])
        if latest["summary"]:
            lines.extend([latest["summary"], ""])
        lines.extend(["## 历史归档", "", "| 日期 | 标题 | 摘要 |", "| --- | --- | --- |"])
        for post in issues:
            lines.append(
                f"| {post['date']} | [{post['title'].replace('|', '\\|')}]({post['rel_path']}) | {post['summary'].replace('|', '\\|')} |"
            )
        lines.append("")
    (DOCS_DIR / "README.md").write_text("\n".join(lines), encoding="utf-8")


def update_seen(post_date: str, ids: list[str]) -> int:
    SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(SEEN_PATH.read_text(encoding="utf-8")) if SEEN_PATH.exists() else {"seen": {}}
    seen = data.setdefault("seen", {})
    added = 0
    now_iso = datetime.now(timezone.utc).isoformat()
    for cid in ids:
        cid = cid.strip()
        if not cid:
            continue
        if cid not in seen:
            added += 1
        seen[cid] = {"published_in": post_date, "recorded_at": now_iso}
    SEEN_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return added


def main() -> None:
    parser = argparse.ArgumentParser(description="Build forum.json, Docs index, and update seen.json.")
    parser.add_argument("--date", default="", help="Post date YYYY-MM-DD for seen.json attribution.")
    parser.add_argument("--ids", default="", help="Comma-separated canonical IDs published in this issue.")
    args = parser.parse_args()

    issues, topics = build_all()
    write_forum_json(issues, topics)
    write_sidebar(issues)
    write_readme(issues)

    ids = [x.strip() for x in args.ids.split(",") if x.strip()]
    added = 0
    if ids:
        post_date = args.date or (issues[0]["date"] if issues else datetime.now().strftime("%Y-%m-%d"))
        added = update_seen(post_date, ids)

    print(f"Synced {len(issues)} issue(s), {len(topics)} forum topic(s) -> docs/data/forum.json. Seen added: {added}.")


if __name__ == "__main__":
    main()

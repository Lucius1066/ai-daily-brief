#!/usr/bin/env python3
"""Post 4-hour live feed highlights to a daily GitHub Discussions thread.

Designed for Option B (zero SMTP secrets):
- Runs inside GitHub Actions using the built-in GITHUB_TOKEN (`github-actions[bot]`)
- Creates one rolling Discussion per Beijing date: `【实时雷达】YYYY-MM-DD｜每 4 小时热点播报`
- Appends a concise comment ONLY when new/rising items appear (or when --force is set)
- Users watching Discussions on the repository automatically receive email/app notifications
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
LIVE_JSON_PATH = ROOT / "docs" / "data" / "live.json"
DEFAULT_OWNER = "Lucius1066"
DEFAULT_REPO = "ai-daily-brief"
BJT = timezone(timedelta(hours=8))


def graphql(query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = {"query": query, "variables": variables or {}}
    raw_in = json.dumps(payload).encode("utf-8")

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    gh_bin = shutil.which("gh.exe") or shutil.which("gh")

    if token:
        req = urllib.request.Request(
            "https://api.github.com/graphql",
            data=raw_in,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "User-Agent": "ai-daily-brief-notifier/0.1",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            out = json.loads(resp.read().decode("utf-8"))
    elif gh_bin:
        proc = subprocess.run(
            [gh_bin, "api", "graphql", "--input", "-"],
            input=raw_in,
            capture_output=True,
            check=True,
        )
        out = json.loads(proc.stdout.decode("utf-8"))
    else:
        raise RuntimeError("Need GITHUB_TOKEN/GH_TOKEN or authenticated `gh` CLI.")

    if out.get("errors"):
        raise RuntimeError(f"GraphQL errors: {out['errors']}")
    return out["data"]


def fetch_repo_state(owner: str, repo: str) -> dict[str, Any]:
    q = """
    query($owner: String!, $repo: String!) {
      repository(owner: $owner, name: $repo) {
        id
        discussionCategories(first: 20) {
          nodes { id name slug }
        }
        discussions(first: 25, orderBy: {field: CREATED_AT, direction: DESC}) {
          nodes { id number title url }
        }
      }
    }
    """
    return graphql(q, {"owner": owner, "repo": repo})["repository"]


def create_discussion(repo_id: str, cat_id: str, title: str, body: str) -> dict[str, Any]:
    m = """
    mutation($repoId: ID!, $catId: ID!, $title: String!, $body: String!) {
      createDiscussion(input: {repositoryId: $repoId, categoryId: $catId, title: $title, body: $body}) {
        discussion { id number title url }
      }
    }
    """
    return graphql(m, {"repoId": repo_id, "catId": cat_id, "title": title, "body": body})["createDiscussion"]["discussion"]


def add_comment(discussion_id: str, body: str) -> dict[str, Any]:
    m = """
    mutation($discId: ID!, $body: String!) {
      addDiscussionComment(input: {discussionId: $discId, body: $body}) {
        comment { id url }
      }
    }
    """
    return graphql(m, {"discId": discussion_id, "body": body})["addDiscussionComment"]["comment"]


def select_highlights(items: list[dict[str, Any]], min_heat: int, max_items: int, force: bool) -> list[dict[str, Any]]:
    fresh = [
        it for it in items
        if it.get("status") in {"new", "rising"} and int(it.get("heat_index") or 0) >= min_heat
    ]
    if fresh:
        return fresh[:max_items]
    if force:
        return items[:max_items]
    return []


def format_digest_markdown(
    selected: list[dict[str, Any]],
    live_data: dict[str, Any],
    owner: str,
    repo: str,
    now_bjt: datetime,
) -> str:
    base_url = f"https://{owner.lower()}.github.io/{repo}"
    stamp = now_bjt.strftime("%Y-%m-%d %H:%M")
    statuses = live_data.get("source_status") or {}
    ok_cnt = sum(1 for v in statuses.values() if isinstance(v, dict) and v.get("ok"))
    total_cnt = len(statuses)

    new_cnt = sum(1 for x in selected if x.get("status") == "new")
    rise_cnt = sum(1 for x in selected if x.get("status") == "rising")
    lead_note = f"本轮共捕捉 **{len(selected)}** 条重点热点"
    if new_cnt or rise_cnt:
        lead_note += f"（新上榜 {new_cnt} 条 / 排名飙升 {rise_cnt} 条）"

    lines = [
        f"### 📡 {stamp}（北京时间）4 小时热点播报",
        "",
        f"{lead_note} · 信源健康 `{ok_cnt}/{total_cnt}` · [打开 Discourse 实时榜]({base_url}/)",
        "",
    ]

    for idx, it in enumerate(selected, start=1):
        tag = ""
        if it.get("status") == "new":
            tag = "`NEW` "
        elif it.get("status") == "rising" and it.get("rank_delta"):
            tag = f"`↑{it['rank_delta']}` "

        srcs = " / ".join(s.get("label", "") for s in (it.get("sources") or []))
        detail_url = f"{base_url}/#/live/{quote(str(it.get('id') or ''), safe='')}"
        heat = it.get("heat_index", "-")
        summary = (it.get("zh_summary") or {}).get("tldr") if isinstance(it.get("zh_summary"), dict) else None
        teaser = (summary or it.get("summary") or "").strip().replace("\n", " ")
        if len(teaser) > 140:
            teaser = teaser[:137] + "..."

        lines.append(
            f"{idx}. {tag}**[{it['title']}]({detail_url})** — 热度 `{heat}/100` · {srcs} · [原文 ↗]({it['url']})"
        )
        if teaser:
            lines.append(f"   > {teaser}")

    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Notify 4-hour live highlights via GitHub Discussions.")
    parser.add_argument("--owner", default=DEFAULT_OWNER)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--min-heat", type=int, default=48, help="Minimum normalized heat index to notify.")
    parser.add_argument("--max-items", type=int, default=6, help="Max highlight items per 4h digest.")
    parser.add_argument("--force", action="store_true", help="Post top items even if none are marked NEW/rising.")
    parser.add_argument("--dry-run", action="store_true", help="Print markdown without posting to GitHub.")
    args = parser.parse_args()

    if not LIVE_JSON_PATH.exists():
        raise FileNotFoundError(f"Missing {LIVE_JSON_PATH}. Run fetch_candidates.py --live first.")

    live_data = json.loads(LIVE_JSON_PATH.read_text(encoding="utf-8"))
    items = live_data.get("items") or []
    selected = select_highlights(items, args.min_heat, args.max_items, args.force)

    if not selected:
        print("No new or rising high-signal items in this 4h round. Skipping Discussion notification.")
        return

    now_bjt = datetime.now(BJT)
    date_str = now_bjt.strftime("%Y-%m-%d")
    body = format_digest_markdown(selected, live_data, args.owner, args.repo, now_bjt)

    if args.dry_run:
        print(body)
        return

    repo_state = fetch_repo_state(args.owner, args.repo)
    thread_title = f"【实时雷达】{date_str}｜每 4 小时热点播报"
    existing = next((d for d in repo_state["discussions"]["nodes"] if d["title"] == thread_title), None)

    if existing:
        cmt = add_comment(existing["id"], body)
        print(f"Appended 4h comment to Discussion #{existing['number']}: {cmt['url']}")
    else:
        cats = repo_state["discussionCategories"]["nodes"]
        cat = next((c for c in cats if c["slug"] == "announcements"), cats[0])
        intro = (
            f"> 本帖由 GitHub Actions 每 4 小时自动汇总新上榜与飙升热点。订阅本仓库 Discussions 即可自动收邮件提醒。\n\n"
            f"{body}"
        )
        disc = create_discussion(repo_state["id"], cat["id"], thread_title, intro)
        print(f"Created daily live thread Discussion #{disc['number']}: {disc['url']}")


if __name__ == "__main__":
    main()

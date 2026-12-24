#!/usr/bin/env python3
"""Publish daily brief topics to GitHub Discussions (via gh CLI or GITHUB_TOKEN).

Works as a zero-dependency forum publisher:
- Posts each deep-dive item as an individual Discussion thread (easy to upvote/comment)
- Posts a daily summary index in Announcements linking to all threads
- Automatically applies colored labels (tags) and skips already-posted titles
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_OWNER = "Lucius1066"
DEFAULT_REPO = "ai-daily-brief"

DEFAULT_LABELS = [
    ("跨榜共识", "d93f0b", "同时出现在 2 个及以上榜单的焦点话题"),
    ("论文深挖", "1d76db", "Hugging Face / alphaXiv / arXiv 前沿论文"),
    ("实验室动态", "5319e7", "OpenAI / DeepMind / Anthropic 等官方发布"),
    ("工程与模型", "0e8a16", "开源项目、新模型与工程师社区热点"),
    ("每日早报", "fbca04", "每日总览与讨论索引"),
]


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
                "User-Agent": "ai-daily-brief/0.3",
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
        raise RuntimeError("Need either GITHUB_TOKEN/GH_TOKEN env var or authenticated `gh` CLI.")

    if out.get("errors"):
        raise RuntimeError(f"GraphQL errors: {out['errors']}")
    return out["data"]


def fetch_repo_info(owner: str, repo: str) -> dict[str, Any]:
    q = """
    query($owner: String!, $repo: String!) {
      repository(owner: $owner, name: $repo) {
        id
        discussionCategories(first: 25) {
          nodes { id name slug description }
        }
        labels(first: 50) {
          nodes { id name color }
        }
        discussions(first: 50, orderBy: {field: CREATED_AT, direction: DESC}) {
          nodes { id number title url }
        }
      }
    }
    """
    return graphql(q, {"owner": owner, "repo": repo})["repository"]


def ensure_labels(repo_id: str, existing_labels: list[dict[str, str]]) -> dict[str, str]:
    label_map = {lb["name"]: lb["id"] for lb in existing_labels}
    mutation = """
    mutation($repoId: ID!, $name: String!, $color: String!, $desc: String!) {
      createLabel(input: {repositoryId: $repoId, name: $name, color: $color, description: $desc}) {
        label { id name }
      }
    }
    """
    for name, color, desc in DEFAULT_LABELS:
        if name not in label_map:
            try:
                res = graphql(mutation, {"repoId": repo_id, "name": name, "color": color, "desc": desc})
                label_map[name] = res["createLabel"]["label"]["id"]
            except Exception:
                pass
    return label_map


def create_discussion(repo_id: str, category_id: str, title: str, body: str, label_ids: list[str] | None = None) -> dict[str, Any]:
    mutation = """
    mutation($repoId: ID!, $catId: ID!, $title: String!, $body: String!) {
      createDiscussion(input: {repositoryId: $repoId, categoryId: $catId, title: $title, body: $body}) {
        discussion { id number title url }
      }
    }
    """
    disc = graphql(mutation, {"repoId": repo_id, "catId": category_id, "title": title, "body": body})["createDiscussion"]["discussion"]

    if label_ids:
        add_lbl = """
        mutation($labelableId: ID!, $labelIds: [ID!]!) {
          addLabelsToLabelable(input: {labelableId: $labelableId, labelIds: $labelIds}) {
            clientMutationId
          }
        }
        """
        try:
            graphql(add_lbl, {"labelableId": disc["id"], "labelIds": label_ids})
        except Exception:
            pass
    return disc


def infer_labels(title: str, body: str) -> list[str]:
    text = f"{title}\n{body}"
    labels: list[str] = []
    if any(k in text for k in ("跨榜", "双榜")):
        labels.append("跨榜共识")
    if any(k in text for k in ("arXiv", "alphaXiv", "Hugging Face", "论文")):
        labels.append("论文深挖")
    if any(k in text for k in ("OpenAI", "DeepMind", "Anthropic", "官方报告")):
        labels.append("实验室动态")
    if any(k in text for k in ("Hacker News", "GitHub", "Kimi", "开源", "模型")):
        labels.append("工程与模型")
    return labels[:3] or ["工程与模型"]


def parse_brief_markdown(md_path: Path) -> dict[str, Any]:
    text = md_path.read_text(encoding="utf-8")
    date_match = re.search(r"(\d{4}-\d{2}-\d{2})", md_path.name)
    date_str = date_match.group(1) if date_match else md_path.stem

    h1_match = re.search(r"^#\s+(.+)$", text, re.M)
    main_title = h1_match.group(1).strip() if h1_match else f"AI 前沿早报｜{date_str}"

    lead_match = re.search(r"^>\s+(.+)$", text, re.M)
    lead = lead_match.group(1).strip() if lead_match else ""

    # Extract sections
    overview = ""
    m_ov = re.search(r"##\s+今日总览\s*(.*?)(?:\n---|\n##\s+)", text, re.S)
    if m_ov:
        overview = m_ov.group(1).strip()

    quick_hits = ""
    m_qh = re.search(r"##\s+次级速览\s*(.*)$", text, re.S)
    if m_qh:
        quick_hits = m_qh.group(1).strip()

    deep_section = ""
    m_deep = re.search(r"##\s+精选深挖\s*(.*?)(?:\n---|\n##\s+次级速览|$)", text, re.S)
    if m_deep:
        deep_section = m_deep.group(1).strip()

    topics: list[dict[str, str]] = []
    chunks = re.split(r"(?m)^###\s+", deep_section)
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        lines = chunk.splitlines()
        raw_heading = re.sub(r"^\d+\.\s*", "", lines[0].strip())
        body = "\n".join(lines[1:]).strip()
        topics.append({"heading": raw_heading, "body": body})

    return {
        "date": date_str,
        "main_title": main_title,
        "lead": lead,
        "overview": overview,
        "topics": topics,
        "quick_hits": quick_hits,
    }


def pick_category(categories: list[dict[str, str]], preferred: list[str]) -> dict[str, str]:
    by_slug = {c["slug"].lower(): c for c in categories}
    by_name = {c["name"].lower(): c for c in categories}
    for key in preferred:
        k = key.lower()
        if k in by_slug:
            return by_slug[k]
        if k in by_name:
            return by_name[k]
    return categories[0]


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish AI Daily Brief to GitHub Discussions.")
    parser.add_argument("--owner", default=DEFAULT_OWNER)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--list-categories", action="store_true", help="List available Discussion categories.")
    parser.add_argument("--publish-brief", default="", help="Path to docs/posts/YYYY-MM-DD.md to publish as forum threads.")
    parser.add_argument("--category", default="general", help="Category slug/name for individual topic threads.")
    args = parser.parse_args()

    info = fetch_repo_info(args.owner, args.repo)
    categories = info["discussionCategories"]["nodes"]

    if args.list_categories:
        for c in categories:
            print(f"- {c['name']} (slug={c['slug']}, id={c['id']}): {c.get('description', '')}")
        return

    if not args.publish_brief:
        parser.error("Specify --list-categories or --publish-brief <path>")

    md_path = Path(args.publish_brief)
    parsed = parse_brief_markdown(md_path)
    label_map = ensure_labels(info["id"], info["labels"]["nodes"])
    existing_by_title = {d["title"]: d for d in info["discussions"]["nodes"]}

    topic_cat = pick_category(categories, [args.category, "show-and-tell", "general"])
    announce_cat = pick_category(categories, ["announcements", "general"])

    published_topics: list[dict[str, Any]] = []
    for t in parsed["topics"]:
        inferred = infer_labels(t["heading"], t["body"])
        prefix = f"[{inferred[0]}]"
        thread_title = f"{prefix} {t['heading']} ({parsed['date']})"
        if thread_title in existing_by_title:
            disc = existing_by_title[thread_title]
            print(f"[SKIP] Existing topic: #{disc['number']} {disc['title']}")
        else:
            thread_body = (
                f"> 收录自 **{parsed['main_title']}** ｜ 可在下方直接回复记笔记或 `@` 发起二次深挖。\n\n"
                f"{t['body']}\n"
            )
            lids = [label_map[name] for name in inferred if name in label_map]
            disc = create_discussion(info["id"], topic_cat["id"], thread_title, thread_body, lids)
            print(f"[POST] Topic #{disc['number']}: {disc['url']}")
        published_topics.append({"heading": t["heading"], "labels": inferred, "disc": disc})

    # Post daily overview announcement linking to every topic thread
    overview_title = f"【每日早报】{parsed['date']}｜总览与讨论导航"
    if overview_title in existing_by_title:
        ov_disc = existing_by_title[overview_title]
        print(f"[SKIP] Existing overview: #{ov_disc['number']} {ov_disc['title']}")
    else:
        topic_links = "\n".join(
            f"- **[{item['heading']}]({item['disc']['url']})** " + " ".join(f"`{lb}`" for lb in item["labels"])
            for item in published_topics
        )
        pages_url = f"https://{args.owner.lower()}.github.io/{args.repo}/#/posts/{parsed['date']}"
        ov_body_parts = [
            f"> {parsed['lead']}" if parsed["lead"] else "",
            f"网页归档版：[点击阅读完整排版]({pages_url})",
            "## 今日总览\n\n" + parsed["overview"] if parsed["overview"] else "",
            "## 今日精选讨论帖（点进单帖可点赞 / 记笔记 / 追问）\n\n" + topic_links,
            "## 次级速览\n\n" + parsed["quick_hits"] if parsed["quick_hits"] else "",
        ]
        ov_body = "\n\n".join(p for p in ov_body_parts if p) + "\n"
        ov_lids = [label_map["每日早报"]] if "每日早报" in label_map else []
        ov_disc = create_discussion(info["id"], announce_cat["id"], overview_title, ov_body, ov_lids)
        print(f"[POST] Overview #{ov_disc['number']}: {ov_disc['url']}")


if __name__ == "__main__":
    main()

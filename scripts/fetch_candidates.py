#!/usr/bin/env python3
"""Multi-source frontier AI & engineering meta-aggregator (zero third-party deps).

Collects candidates from:
- Hacker News Front Page (Algolia API)
- Hugging Face Daily Papers (JSON API)
- alphaXiv Hot Feed (v3 JSON API)
- GitHub Trending Daily (HTML parser)
- Major AI Lab RSS Feeds (OpenAI, DeepMind, Anthropic)

Performs canonical-ID cross-source merging (arXiv ID + GitHub repo cross-linking),
multi-board consensus scoring, and historical deduplication via data/seen.json.
"""

from __future__ import annotations

import argparse
import gzip
import html
import json
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

ROOT = Path(__file__).resolve().parent.parent
SEEN_PATH = ROOT / "data" / "seen.json"
USER_AGENT = "ai-daily-brief/0.2 (+https://github.com/Lucius1066/ai-daily-brief)"

ARXIV_ID_RE = re.compile(r"(?:arxiv\.org/(?:abs|pdf|html)/|alphaxiv\.org/(?:abs|overview)/|huggingface\.co/papers/)(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
PLAIN_ARXIV_RE = re.compile(r"^(\d{4}\.\d{4,5})(?:v\d+)?$")
GH_REPO_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?(?:/|$|\?|#)", re.I)
GH_SKIP_OWNERS = {"topics", "trending", "explore", "features", "marketplace", "orgs", "settings", "sponsors", "login", "signup", "pricing", "about", "collections", "events"}


def http_get(url: str, timeout: int = 15, retries: int = 3) -> bytes:
    last_err: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json, application/xml, text/html;q=0.9, */*;q=0.8",
                "Accept-Encoding": "gzip",
                "Connection": "close",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return raw
        except Exception as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(0.8 * (attempt + 1))

    curl_bin = shutil.which("curl.exe") or shutil.which("curl")
    if curl_bin:
        try:
            return subprocess.check_output(
                [curl_bin, "-fsSL", "--compressed", "--max-time", str(timeout), "-A", USER_AGENT, url],
                stderr=subprocess.PIPE,
            )
        except Exception as curl_exc:
            last_err = RuntimeError(f"urllib={last_err}; curl={curl_exc}")

    raise RuntimeError(f"Failed GET {url}: {last_err}")


def fetch_json(url: str, timeout: int = 15) -> Any:
    return json.loads(http_get(url, timeout=timeout).decode("utf-8", errors="replace"))


def extract_arxiv_id(text: str | None) -> str | None:
    if not text:
        return None
    s = text.strip()
    m = PLAIN_ARXIV_RE.match(s)
    if m:
        return m.group(1)
    m = ARXIV_ID_RE.search(s)
    return m.group(1) if m else None


def extract_gh_repo(url: str | None) -> str | None:
    if not url:
        return None
    m = GH_REPO_RE.search(url)
    if not m:
        return None
    slug = m.group(1).strip("/")
    owner = slug.split("/")[0].lower()
    if owner in GH_SKIP_OWNERS:
        return None
    return slug.lower()


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path.rstrip("/")
    query = [(k, v) for k, v in parse_qsl(parsed.query) if not k.lower().startswith("utm_") and k.lower() not in {"ref", "source"}]
    return urlunparse(("https", host, path, "", urlencode(query), ""))


def parse_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    s = val.strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def fetch_hacker_news(limit: int = 30) -> list[dict[str, Any]]:
    data = fetch_json(f"https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage={limit}")
    items = []
    for idx, hit in enumerate(data.get("hits", []), start=1):
        oid = str(hit.get("objectID", ""))
        title = (hit.get("title") or "").strip()
        if not title:
            continue
        hn_url = f"https://news.ycombinator.com/item?id={oid}"
        url = (hit.get("url") or hn_url).strip()
        items.append({
            "source": "hackernews",
            "rank": idx,
            "title": title,
            "url": url,
            "discussion_url": hn_url,
            "arxiv_id": extract_arxiv_id(url),
            "github_repo": extract_gh_repo(url),
            "published_at": hit.get("created_at") or "",
            "summary": "",
            "signal": {
                "rank": idx,
                "points": hit.get("points") or 0,
                "comments": hit.get("num_comments") or 0,
            },
        })
    return items


def fetch_hf_daily_papers(limit: int = 25) -> list[dict[str, Any]]:
    data = fetch_json(f"https://huggingface.co/api/daily_papers?limit={limit}")
    items = []
    for idx, entry in enumerate(data[:limit], start=1):
        paper = entry.get("paper") or {}
        arxiv_id = extract_arxiv_id(str(paper.get("id") or ""))
        title = (entry.get("title") or paper.get("title") or "").strip()
        if not title:
            continue
        gh_url = paper.get("githubRepo") or ""
        hf_url = f"https://huggingface.co/papers/{arxiv_id}" if arxiv_id else "https://huggingface.co/papers"
        primary_url = f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else hf_url
        summary = (paper.get("ai_summary") or entry.get("summary") or paper.get("summary") or "").strip()
        items.append({
            "source": "huggingface",
            "rank": idx,
            "title": title,
            "url": primary_url,
            "discussion_url": hf_url,
            "arxiv_id": arxiv_id,
            "github_repo": extract_gh_repo(gh_url),
            "github_url": gh_url or None,
            "published_at": entry.get("publishedAt") or paper.get("publishedAt") or "",
            "summary": summary[:450],
            "signal": {
                "rank": idx,
                "upvotes": paper.get("upvotes") or 0,
                "comments": entry.get("numComments") or 0,
                "github_stars": paper.get("githubStars") or 0,
            },
        })
    return items


def fetch_alphaxiv(limit: int = 25) -> list[dict[str, Any]]:
    url = f"https://api.alphaxiv.org/papers/v3/feed?sort=Hot&pageNum=0&pageSize={limit}&interval=3%20Days"
    data = fetch_json(url)
    papers = data.get("papers", []) if isinstance(data, dict) else []
    items = []
    for idx, p in enumerate(papers[:limit], start=1):
        title = (p.get("title") or "").strip()
        if not title:
            continue
        arxiv_id = extract_arxiv_id(str(p.get("universal_paper_id") or p.get("canonical_id") or ""))
        gh_url = p.get("github_url") or ""
        ax_url = f"https://www.alphaxiv.org/abs/{arxiv_id}" if arxiv_id else "https://www.alphaxiv.org/explore"
        primary_url = f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else (p.get("external_link") or ax_url)
        metrics = p.get("metrics") or {}
        summary_obj = p.get("paper_summary")
        if isinstance(summary_obj, dict):
            summary = str(summary_obj.get("summary") or p.get("abstract") or "").strip()
        else:
            summary = str(p.get("feed_description") or p.get("abstract") or "").strip()
        items.append({
            "source": "alphaxiv",
            "rank": idx,
            "title": title,
            "url": primary_url,
            "discussion_url": ax_url,
            "arxiv_id": arxiv_id,
            "github_repo": extract_gh_repo(gh_url),
            "github_url": gh_url or None,
            "published_at": p.get("publication_date") or p.get("first_publication_date") or "",
            "summary": summary[:450],
            "topics": (p.get("topics") or [])[:5],
            "signal": {
                "rank": idx,
                "visits": metrics.get("visits_count") or metrics.get("views") or 0,
                "votes": metrics.get("public_total_votes") or metrics.get("likes") or 0,
                "github_stars": p.get("github_stars") or 0,
            },
        })
    return items


def fetch_github_trending(limit: int = 20) -> list[dict[str, Any]]:
    raw_html = http_get("https://github.com/trending?since=daily", timeout=15).decode("utf-8", errors="replace")
    articles = re.findall(r"<article[^>]*class=\"Box-row\"[^>]*>(.*?)</article>", raw_html, re.S)
    items = []
    for idx, block in enumerate(articles[:limit], start=1):
        m_repo = re.search(r"<h2[^>]*>.*?href=\"/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\"", block, re.S)
        if not m_repo:
            continue
        slug = m_repo.group(1).strip()
        m_desc = re.search(r"<p[^>]*class=\"col-9[^\"]*\"[^>]*>(.*?)</p>", block, re.S)
        desc = html.unescape(re.sub(r"<[^>]+>", "", m_desc.group(1))).strip() if m_desc else ""
        m_today = re.search(r"([\d,]+)\s+stars\s+today", block, re.I)
        stars_today = int(m_today.group(1).replace(",", "")) if m_today else 0
        m_lang = re.search(r"itemprop=\"programmingLanguage\">([^<]+)<", block)
        lang = m_lang.group(1).strip() if m_lang else ""
        repo_url = f"https://github.com/{slug}"
        items.append({
            "source": "github_trending",
            "rank": idx,
            "title": slug,
            "url": repo_url,
            "discussion_url": repo_url,
            "arxiv_id": extract_arxiv_id(desc),
            "github_repo": slug.lower(),
            "github_url": repo_url,
            "published_at": datetime.now(timezone.utc).date().isoformat(),
            "summary": desc[:400],
            "language": lang,
            "signal": {
                "rank": idx,
                "stars_today": stars_today,
            },
        })
    return items


LAB_FEEDS = [
    ("openai_blog", "https://openai.com/news/rss.xml"),
    ("deepmind_blog", "https://deepmind.google/blog/rss.xml"),
    ("anthropic_blog", "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_news.xml"),
]


def fetch_lab_rss(source_name: str, feed_url: str, max_age_days: int = 7, limit: int = 8) -> list[dict[str, Any]]:
    raw = http_get(feed_url, timeout=15)
    root = ET.fromstring(raw)
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    items = []

    def text_of(elem: ET.Element | None) -> str:
        return (elem.text or "").strip() if elem is not None else ""

    # Support RSS <item> and Atom <entry>
    entries = root.findall(".//item")
    is_atom = False
    if not entries:
        entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")
        is_atom = True

    rank = 0
    for node in entries:
        if is_atom:
            ns = "{http://www.w3.org/2005/Atom}"
            title = html.unescape(text_of(node.find(f"{ns}title")))
            link_el = node.find(f"{ns}link")
            link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
            pub_raw = text_of(node.find(f"{ns}published")) or text_of(node.find(f"{ns}updated"))
            desc = html.unescape(re.sub(r"<[^>]+>", " ", text_of(node.find(f"{ns}summary")))).strip()
        else:
            title = html.unescape(text_of(node.find("title")))
            link = text_of(node.find("link"))
            pub_raw = text_of(node.find("pubDate")) or text_of(node.find("{http://purl.org/dc/elements/1.1/}date"))
            desc = html.unescape(re.sub(r"<[^>]+>", " ", text_of(node.find("description")))).strip()

        if not title or not link:
            continue
        dt = parse_dt(pub_raw)
        if dt and dt < cutoff:
            continue
        rank += 1
        items.append({
            "source": source_name,
            "is_official_lab": True,
            "rank": rank,
            "title": title,
            "url": link,
            "discussion_url": link,
            "arxiv_id": extract_arxiv_id(link) or extract_arxiv_id(desc),
            "github_repo": extract_gh_repo(link) or extract_gh_repo(desc),
            "published_at": dt.isoformat() if dt else pub_raw,
            "summary": re.sub(r"\s+", " ", desc)[:400],
            "signal": {"rank": rank},
        })
        if rank >= limit:
            break
    return items


SOURCE_WEIGHT = {
    "huggingface": 1.05,
    "alphaxiv": 1.05,
    "hackernews": 1.00,
    "github_trending": 0.95,
    "openai_blog": 0.90,
    "deepmind_blog": 0.90,
    "anthropic_blog": 0.90,
}


def merge_and_rank(raw_items: list[dict[str, Any]], seen_ids: set[str]) -> list[dict[str, Any]]:
    # Pass 1: build github_repo -> arxiv_id cross-link table from paper sources
    gh_to_arxiv: dict[str, str] = {}
    for item in raw_items:
        if item.get("arxiv_id") and item.get("github_repo"):
            gh_to_arxiv[item["github_repo"]] = item["arxiv_id"]

    # Pass 2: group by canonical ID
    groups: dict[str, dict[str, Any]] = {}
    for item in raw_items:
        arxiv_id = item.get("arxiv_id")
        gh_repo = item.get("github_repo")
        if not arxiv_id and gh_repo and gh_repo in gh_to_arxiv:
            arxiv_id = gh_to_arxiv[gh_repo]

        if arxiv_id:
            cid = f"arxiv:{arxiv_id}"
        elif gh_repo:
            cid = f"gh:{gh_repo}"
        else:
            cid = f"url:{normalize_url(item['url'])}"

        if cid in seen_ids:
            continue

        g = groups.get(cid)
        if g is None:
            g = {
                "canonical_id": cid,
                "title": item["title"],
                "primary_url": item["url"],
                "arxiv_id": arxiv_id,
                "github_repo": gh_repo,
                "github_url": item.get("github_url") or (f"https://github.com/{gh_repo}" if gh_repo else None),
                "published_at": item.get("published_at") or "",
                "summary": item.get("summary") or "",
                "sources": [],
                "signals": {},
                "links": [],
                "is_official_lab": bool(item.get("is_official_lab")),
            }
            groups[cid] = g

        # Prefer richer title / summary / metadata when merging
        if len(item["title"]) > len(g["title"]) and g["title"].count("/") == 1:
            g["title"] = item["title"]
        if len(item.get("summary") or "") > len(g["summary"]):
            g["summary"] = item["summary"]
        if item.get("github_url") and not g["github_url"]:
            g["github_url"] = item["github_url"]
        if item.get("is_official_lab"):
            g["is_official_lab"] = True

        src = item["source"]
        if src not in g["sources"]:
            g["sources"].append(src)
        g["signals"][src] = item["signal"]

        existing_norm = {normalize_url(u) for u in g["links"]}
        for link in (item.get("url"), item.get("discussion_url"), item.get("github_url")):
            if link and normalize_url(link) not in existing_norm:
                g["links"].append(link)
                existing_norm.add(normalize_url(link))

    # Pass 3: compute meta-aggregation score
    now = datetime.now(timezone.utc)
    ranked = []
    for g in groups.values():
        base_score = 0.0
        for src, sig in g["signals"].items():
            rank = max(1, int(sig.get("rank") or 20))
            norm_rank = max(0.05, 1.0 - (rank - 1) / 30.0)
            base_score += SOURCE_WEIGHT.get(src, 1.0) * norm_rank

        source_count = len(g["sources"])
        consensus_bonus = 0.95 * (source_count - 1)

        lab_bonus = 0.0
        if g["is_official_lab"]:
            dt = parse_dt(g["published_at"])
            if dt and (now - dt) <= timedelta(hours=48):
                lab_bonus = 0.25

        g["source_count"] = source_count
        g["meta_score"] = round(base_score + consensus_bonus + lab_bonus, 3)
        ranked.append(g)

    ranked.sort(key=lambda x: (x["meta_score"], x["source_count"]), reverse=True)
    return ranked


def load_seen_ids() -> set[str]:
    if not SEEN_PATH.exists():
        return set()
    try:
        data = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
        return set((data.get("seen") or {}).keys())
    except Exception:
        return set()


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch and meta-rank daily AI frontier candidates.")
    parser.add_argument("--out", default="", help="Write JSON payload to this file path.")
    parser.add_argument("--top", type=int, default=40, help="Max candidates to keep in JSON output.")
    parser.add_argument("--include-seen", action="store_true", help="Do not filter out IDs in data/seen.json.")
    args = parser.parse_args()

    tasks = {
        "hackernews": lambda: fetch_hacker_news(30),
        "huggingface": lambda: fetch_hf_daily_papers(25),
        "alphaxiv": lambda: fetch_alphaxiv(25),
        "github_trending": lambda: fetch_github_trending(20),
    }
    for lab_name, rss_url in LAB_FEEDS:
        tasks[lab_name] = lambda n=lab_name, u=rss_url: fetch_lab_rss(n, u)

    raw_items: list[dict[str, Any]] = []
    source_status: dict[str, dict[str, Any]] = {}

    with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
        future_map = {pool.submit(fn): name for name, fn in tasks.items()}
        for fut in as_completed(future_map):
            name = future_map[fut]
            try:
                res = fut.result()
                raw_items.extend(res)
                source_status[name] = {"ok": True, "count": len(res)}
            except Exception as exc:
                source_status[name] = {"ok": False, "count": 0, "error": str(exc)}

    seen_ids = set() if args.include_seen else load_seen_ids()
    ranked = merge_and_rank(raw_items, seen_ids)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_raw": len(raw_items),
        "total_merged": len(ranked),
        "filtered_seen_count": len(seen_ids),
        "source_status": source_status,
        "candidates": ranked[: args.top],
    }

    if args.out:
        out_path = Path(args.out)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"Fetched {len(raw_items)} raw items -> {len(ranked)} unique candidates (seen skipped: {len(seen_ids)}).")
    for name, st in sorted(source_status.items()):
        mark = "OK" if st["ok"] else f"ERR ({st.get('error', '')[:80]})"
        print(f"  - {name:16s}: {st['count']:2d} [{mark}]")

    print("\nTop 15 Meta-Ranked Candidates:")
    for idx, c in enumerate(ranked[:15], start=1):
        srcs = ",".join(c["sources"])
        print(f"{idx:2d}. [{c['meta_score']:.2f}] ({srcs}) {c['title']}  <{c['canonical_id']}>")


if __name__ == "__main__":
    main()

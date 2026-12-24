#!/usr/bin/env python3
"""Multi-source frontier AI & engineering meta-aggregator (zero third-party deps).

Collects candidates from:
- Hacker News Front Page (Algolia API)
- Hugging Face Daily Papers (JSON API with curl fallback)
- alphaXiv Hot Feed (v3 JSON API)
- GitHub Trending Daily (HTML parser)
- Major AI Lab RSS Feeds (OpenAI, DeepMind, Anthropic)

Features:
- Canonical-ID cross-source merging (arXiv ID + GitHub repo cross-linking)
- Fuzzy title-similarity clustering across heterogeneous sources
- 4-hour lifecycle & rank-velocity tracking via data/live_state.json
- Live frontend snapshot export to docs/data/live.json (--live)
- Historical deduplication via data/seen.json
"""

from __future__ import annotations

import argparse
import gzip
import html
import json
import math
import re
import shutil
import subprocess
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

ROOT = Path(__file__).resolve().parent.parent
SEEN_PATH = ROOT / "data" / "seen.json"
LIVE_STATE_PATH = ROOT / "data" / "live_state.json"
SUMMARIES_PATH = ROOT / "data" / "summaries.json"
PREFS_PATH = ROOT / "data" / "preferences.json"
LIVE_JSON_PATH = ROOT / "docs" / "data" / "live.json"
USER_AGENT = "ai-daily-brief/0.4 (+https://github.com/Lucius1066/ai-daily-brief)"

ARXIV_ID_RE = re.compile(
    r"(?:arxiv\.org/(?:abs|pdf|html)/|alphaxiv\.org/(?:abs|overview)/|huggingface\.co/papers/)(\d{4}\.\d{4,5})(?:v\d+)?",
    re.I,
)
PLAIN_ARXIV_RE = re.compile(r"^(\d{4}\.\d{4,5})(?:v\d+)?$")
GH_REPO_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?(?:/|$|\?|#)", re.I)
GH_SKIP_OWNERS = {
    "topics", "trending", "explore", "features", "marketplace", "orgs",
    "settings", "sponsors", "login", "signup", "pricing", "about", "collections", "events",
}
STOPWORDS = {
    "the", "a", "an", "for", "of", "in", "on", "to", "with", "and", "or",
    "is", "are", "from", "by", "at", "as", "into", "via", "using", "new", "introducing",
}

SOURCE_DISPLAY = {
    "openai_blog": {"id": "openai", "abbr": "OA", "label": "OpenAI", "color": "#10a37f"},
    "deepmind_blog": {"id": "deepmind", "abbr": "DM", "label": "DeepMind", "color": "#4285f4"},
    "anthropic_blog": {"id": "anthropic", "abbr": "AN", "label": "Anthropic", "color": "#d97757"},
    "hackernews": {"id": "hackernews", "abbr": "HN", "label": "Hacker News", "color": "#ff6600"},
    "huggingface": {"id": "huggingface", "abbr": "HF", "label": "Hugging Face", "color": "#eab308"},
    "alphaxiv": {"id": "alphaxiv", "abbr": "αX", "label": "alphaXiv", "color": "#6366f1"},
    "github_trending": {"id": "github", "abbr": "GH", "label": "GitHub", "color": "#24292f"},
}

SOURCE_WEIGHT = {
    "huggingface": 1.05,
    "alphaxiv": 1.05,
    "hackernews": 1.00,
    "github_trending": 0.95,
    "openai_blog": 0.90,
    "deepmind_blog": 0.90,
    "anthropic_blog": 0.90,
}

# Natural half-life (hours) per channel: fast news vs slower academic paper fermentation
SOURCE_HALF_LIFE_HOURS = {
    "hackernews": 20.0,
    "github_trending": 24.0,
    "openai_blog": 30.0,
    "deepmind_blog": 30.0,
    "anthropic_blog": 30.0,
    "huggingface": 60.0,
    "alphaxiv": 60.0,
}

LAB_FEEDS = [
    ("openai_blog", "https://openai.com/news/rss.xml"),
    ("deepmind_blog", "https://deepmind.google/blog/rss.xml"),
    ("anthropic_blog", "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_news.xml"),
]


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
    if slug.split("/")[0].lower() in GH_SKIP_OWNERS:
        return None
    return slug.lower()


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path.rstrip("/")
    query = [
        (k, v)
        for k, v in parse_qsl(parsed.query)
        if not k.lower().startswith("utm_") and k.lower() not in {"ref", "source"}
    ]
    return urlunparse(("https", host, path, "", urlencode(query), ""))


def normalize_title_tokens(title: str) -> tuple[str, set[str]]:
    clean = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", title.lower()).strip()
    tokens = {tok for tok in clean.split() if len(tok) >= 2 and tok not in STOPWORDS}
    return clean, tokens


def titles_match(t1: str, t2: str) -> bool:
    c1, tok1 = normalize_title_tokens(t1)
    c2, tok2 = normalize_title_tokens(t2)
    if len(c1) < 16 or len(c2) < 16:
        return False
    if c1 == c2:
        return True
    if tok1 and tok2:
        union = tok1 | tok2
        jaccard = len(tok1 & tok2) / len(union)
        if jaccard >= 0.68 and len(tok1 & tok2) >= 3:
            return True
    return SequenceMatcher(None, c1, c2).ratio() >= 0.86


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


def fetch_lab_rss(source_name: str, feed_url: str, max_age_days: int = 7, limit: int = 8) -> list[dict[str, Any]]:
    raw = http_get(feed_url, timeout=15)
    root = ET.fromstring(raw)
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    items = []

    def text_of(elem: ET.Element | None) -> str:
        return (elem.text or "").strip() if elem is not None else ""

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


def pick_earliest_iso(a: str | None, b: str | None) -> str:
    da = parse_dt(a)
    db = parse_dt(b)
    if da and db:
        return (da if da <= db else db).isoformat()
    if da:
        return da.isoformat()
    if db:
        return db.isoformat()
    return a or b or ""


def merge_item_into_group(g: dict[str, Any], item: dict[str, Any]) -> None:
    if len(item["title"]) > len(g["title"]) and g["title"].count("/") == 1:
        g["title"] = item["title"]
    if len(item.get("summary") or "") > len(g["summary"]):
        g["summary"] = item["summary"]
    if item.get("github_url") and not g["github_url"]:
        g["github_url"] = item["github_url"]
    if item.get("is_official_lab"):
        g["is_official_lab"] = True

    # Keep the earliest verified publication timestamp across all merged sources
    # (Skip date-only GitHub Trending fallback when a precise timestamp exists)
    item_pub = item.get("published_at") or ""
    if item.get("source") != "github_trending" or not g["published_at"]:
        g["published_at"] = pick_earliest_iso(g["published_at"], item_pub)

    src = item["source"]
    if src not in g["sources"]:
        g["sources"].append(src)
    g["signals"][src] = item["signal"]

    existing_norm = {normalize_url(u) for u in g["links"]}
    for link in (item.get("url"), item.get("discussion_url"), item.get("github_url")):
        if link and normalize_url(link) not in existing_norm:
            g["links"].append(link)
            existing_norm.add(normalize_url(link))


def merge_and_rank(raw_items: list[dict[str, Any]], seen_ids: set[str]) -> list[dict[str, Any]]:
    # Pass 1: build github_repo -> arxiv_id cross-link table
    gh_to_arxiv: dict[str, str] = {}
    for item in raw_items:
        if item.get("arxiv_id") and item.get("github_repo"):
            gh_to_arxiv[item["github_repo"]] = item["arxiv_id"]

    # Pass 2: exact canonical-ID merge + fuzzy title merge across distinct sources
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
            # Fuzzy title clustering across different platforms (e.g. blog URL vs HN mirror)
            for existing in groups.values():
                if item["source"] not in existing["sources"] and titles_match(item["title"], existing["title"]):
                    g = existing
                    break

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

        merge_item_into_group(g, item)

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


def compute_single_board_score(src: str, sig: dict[str, Any]) -> float:
    """Normalize a single source's rank + log engagement to a 0-65 scale."""
    rank = max(1, int(sig.get("rank") or 25))
    max_rank = 30.0 if src == "hackernews" else (8.0 if src.endswith("_blog") else 25.0)
    rank_pct = max(0.05, 1.0 - (rank - 1) / max_rank)

    eng_norm = rank_pct
    if src == "hackernews":
        pts = max(0, int(sig.get("points") or 0))
        eng_norm = min(1.0, math.log1p(pts) / math.log1p(600))
    elif src == "alphaxiv":
        votes = max(0, int(sig.get("votes") or 0))
        eng_norm = min(1.0, math.log1p(votes) / math.log1p(120))
    elif src == "huggingface":
        up = max(0, int(sig.get("upvotes") or 0))
        stars = max(0, int(sig.get("github_stars") or 0))
        eng_norm = min(1.0, max(math.log1p(up) / math.log1p(40), math.log1p(stars) / math.log1p(500)))
    elif src == "github_trending":
        st = max(0, int(sig.get("stars_today") or 0))
        eng_norm = min(1.0, math.log1p(st) / math.log1p(300))

    weight = SOURCE_WEIGHT.get(src, 1.0)
    blended = 0.58 * rank_pct + 0.42 * eng_norm
    return min(65.0, 65.0 * blended * min(1.05, weight))


def load_preferences() -> dict[str, Any]:
    if not PREFS_PATH.exists():
        return {"keywords": {}, "sources": {}}
    try:
        data = json.loads(PREFS_PATH.read_text(encoding="utf-8"))
        return {
            "keywords": data.get("keywords") or {},
            "sources": data.get("sources") or {},
        }
    except Exception:
        return {"keywords": {}, "sources": {}}


def compute_preference_delta(c: dict[str, Any], prefs: dict[str, Any]) -> tuple[float, list[str]]:
    """Compute user-defined boost/demote adjustment from data/preferences.json."""
    delta = 0.0
    matched: list[str] = []
    hay = f"{c.get('title', '')} {c.get('summary', '')}".lower()

    for kw, raw_w in (prefs.get("keywords") or {}).items():
        w = float(raw_w.get("weight", 0) if isinstance(raw_w, dict) else raw_w)
        if w and kw.strip().lower() in hay:
            delta += w
            matched.append(f"{kw}({w:+.0f})")

    for src in c.get("sources") or []:
        raw_w = (prefs.get("sources") or {}).get(src)
        if raw_w is not None:
            w = float(raw_w.get("weight", 0) if isinstance(raw_w, dict) else raw_w)
            if w:
                delta += w
                matched.append(f"{src}({w:+.0f})")

    return max(-25.0, min(25.0, delta)), matched


def compute_heat_with_decay(
    c: dict[str, Any],
    status: str = "steady",
    rank_delta: int = 0,
    first_seen_at: str | None = None,
    seen_runs: int = 1,
    prefs: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Unified 0-100 cross-platform Heat Index with channel-hybrid half-life decay.

    Base (0-100):
      - Single-board normalized score: 0-65
      - Multi-board consensus bonus:   0-25 (+18 for 2 boards, +25 for 3+)
      - Velocity & freshness bonus:    0-10

    Time Decay:
      - H_mix = mean natural half-life across the channels where this item appeared
        (fast news ~20-30h, papers ~60h, breakout paper+HN ~40h)
      - Re-ignition anchor blends true publication age with board first-seen age
      - D(t) = 0.25 + 0.75 * 2^(-t_eff / H_mix)
      - Fatigue penalty after 6+ stagnant runs (24h+) prevents stale items camping on top
    """
    now = datetime.now(timezone.utc)
    sigs = c.get("signals") or {}
    board_scores = [compute_single_board_score(src, sig) for src, sig in sigs.items()]
    single_best = max(board_scores) if board_scores else 20.0

    sources = c.get("sources") or []
    src_count = len(sources)
    consensus = 0.0 if src_count <= 1 else (18.0 if src_count == 2 else 25.0)

    momentum = 0.0
    if status == "new":
        momentum += 6.0
    elif status == "rising" and rank_delta >= 3:
        momentum += 5.0

    pub_dt = parse_dt(c.get("published_at"))
    seen_dt = parse_dt(first_seen_at) or now
    t_seen_h = max(0.0, (now - seen_dt).total_seconds() / 3600.0)
    t_pub_h = max(0.0, (now - pub_dt).total_seconds() / 3600.0) if pub_dt else t_seen_h

    if t_pub_h <= 24.0:
        momentum += 4.0
    elif t_pub_h <= 48.0:
        momentum += 2.0
    momentum = min(10.0, momentum)

    base = min(100.0, single_best + consensus + momentum)

    # Channel-weighted hybrid half-life
    hl_values = [SOURCE_HALF_LIFE_HOURS.get(s, 30.0) for s in sources] or [30.0]
    half_life_h = sum(hl_values) / len(hl_values)

    has_paper_channel = any(s in {"huggingface", "alphaxiv"} for s in sources)
    if has_paper_channel:
        t_eff_h = 0.40 * t_pub_h + 0.60 * t_seen_h
    else:
        t_eff_h = 0.75 * t_pub_h + 0.25 * t_seen_h

    decay_factor = 0.25 + 0.75 * (2.0 ** (-t_eff_h / max(1.0, half_life_h)))
    fatigue = min(12.0, max(0, seen_runs - 6) * 1.5) if status != "rising" else 0.0
    pref_delta, pref_matched = compute_preference_delta(c, prefs or {})

    final_score = max(10, min(100, round(base * decay_factor - fatigue + pref_delta)))
    detail = {
        "base": round(base),
        "half_life_h": round(half_life_h, 1),
        "effective_age_h": round(t_eff_h, 1),
        "decay_factor": round(decay_factor, 2),
        "fatigue": round(fatigue, 1),
        "pref_delta": round(pref_delta, 1),
        "pref_matched": pref_matched,
    }
    return final_score, detail


def build_signal_breakdown(c: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for src, sig in (c.get("signals") or {}).items():
        label = SOURCE_DISPLAY.get(src, {}).get("label", src)
        rank = sig.get("rank")
        parts = [f"{label} #{rank}" if rank else label]
        if src == "hackernews":
            parts.append(f"{sig.get('points', 0)} pts / {sig.get('comments', 0)} 评论")
        elif src == "alphaxiv":
            votes = sig.get("votes", 0)
            parts.append(f"{votes} 票")
        elif src == "huggingface":
            up = sig.get("upvotes", 0)
            stars = sig.get("github_stars", 0)
            extra = f"{up} 赞"
            if stars:
                extra += f" · GitHub {stars} ★"
            parts.append(extra)
        elif src == "github_trending":
            parts.append(f"今日 +{sig.get('stars_today', 0)} ★")
        lines.append(" · ".join(parts))
    return lines


def load_summaries() -> dict[str, Any]:
    if not SUMMARIES_PATH.exists():
        return {}
    try:
        return (json.loads(SUMMARIES_PATH.read_text(encoding="utf-8")).get("summaries") or {})
    except Exception:
        return {}


def update_live_state_and_export(ranked: list[dict[str, Any]], source_status: dict[str, Any], top_n: int = 35) -> list[dict[str, Any]]:
    """Track 4-hour lifecycle/velocity and export docs/data/live.json."""
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    if LIVE_STATE_PATH.exists():
        try:
            state = json.loads(LIVE_STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            state = {"runs": 0, "items": {}}
    else:
        state = {"runs": 0, "items": {}}

    prev_items: dict[str, Any] = state.get("items") or {}
    run_number = int(state.get("runs") or 0) + 1
    is_bootstrap = run_number == 1
    summaries_map = load_summaries()
    prefs = load_preferences()

    enriched: list[dict[str, Any]] = []
    for idx, c in enumerate(ranked[:60], start=1):
        cid = c["canonical_id"]
        prev = prev_items.get(cid)
        if prev is None:
            first_seen_at = now_iso
            seen_runs = 1
            best_rank = idx
            status = "steady" if is_bootstrap else "new"
            rank_delta = 0
        else:
            first_seen_at = prev.get("first_seen_at") or now_iso
            seen_runs = int(prev.get("seen_runs") or 1) + 1
            prev_rank = prev.get("last_rank")
            best_rank = min(int(prev.get("best_rank") or idx), idx)
            rank_delta = (prev_rank - idx) if isinstance(prev_rank, int) else 0
            status = "rising" if rank_delta >= 3 else "steady"

        heat_index, heat_detail = compute_heat_with_decay(
            c,
            status=status,
            rank_delta=rank_delta,
            first_seen_at=first_seen_at,
            seen_runs=seen_runs,
            prefs=prefs,
        )
        c["lifecycle"] = {
            "status": status,
            "rank_delta": rank_delta,
            "seen_runs": seen_runs,
            "first_seen_at": first_seen_at,
            "best_rank": best_rank,
        }
        c["heat_index"] = heat_index
        c["heat_detail"] = heat_detail
        c["live_score"] = heat_index
        enriched.append(c)

    enriched.sort(key=lambda x: (x["heat_index"], x["source_count"], x["meta_score"]), reverse=True)

    # Save updated state (prune entries older than 14 days)
    cutoff = now - timedelta(days=14)
    new_state_items: dict[str, Any] = {}
    for cid, entry in prev_items.items():
        last_dt = parse_dt(entry.get("last_seen_at"))
        if not last_dt or last_dt >= cutoff:
            new_state_items[cid] = entry

    for final_rank, c in enumerate(enriched, start=1):
        cid = c["canonical_id"]
        lc = c["lifecycle"]
        new_state_items[cid] = {
            "first_seen_at": lc["first_seen_at"],
            "last_seen_at": now_iso,
            "seen_runs": lc["seen_runs"],
            "last_rank": final_rank,
            "best_rank": min(lc["best_rank"], final_rank),
        }

    LIVE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    LIVE_STATE_PATH.write_text(
        json.dumps({"runs": run_number, "updated_at": now_iso, "items": new_state_items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Export frontend-ready docs/data/live.json
    live_items = []
    for c in enriched[:top_n]:
        src_badges = [SOURCE_DISPLAY[s] for s in c["sources"] if s in SOURCE_DISPLAY]
        primary_domain = urlparse(c["primary_url"]).netloc.lower().removeprefix("www.")

        all_links = [{"label": "原文链接", "domain": primary_domain, "url": c["primary_url"], "kind": "primary"}]
        for lk in c["links"]:
            if normalize_url(lk) == normalize_url(c["primary_url"]):
                continue
            dom = urlparse(lk).netloc.lower().removeprefix("www.")
            if "news.ycombinator.com" in lk:
                all_links.append({"label": "Hacker News 社区讨论", "domain": dom, "url": lk, "kind": "discussion"})
            elif "huggingface.co/papers" in lk:
                all_links.append({"label": "Hugging Face Papers 页面", "domain": dom, "url": lk, "kind": "paper"})
            elif "alphaxiv.org" in lk:
                all_links.append({"label": "alphaXiv 论文讨论页", "domain": dom, "url": lk, "kind": "paper"})
            elif "github.com/" in lk:
                all_links.append({"label": f"GitHub 仓库 ({c.get('github_repo') or dom})", "domain": dom, "url": lk, "kind": "repo"})
            else:
                all_links.append({"label": dom, "domain": dom, "url": lk, "kind": "other"})

        zh = summaries_map.get(c["canonical_id"])
        live_items.append({
            "id": c["canonical_id"],
            "title": c["title"],
            "url": c["primary_url"],
            "domain": primary_domain,
            "summary": c["summary"][:420],
            "zh_summary": zh if isinstance(zh, dict) else ({"tldr": zh} if isinstance(zh, str) and zh.strip() else None),
            "sources": src_badges,
            "source_count": c["source_count"],
            "heat_index": c["heat_index"],
            "heat_detail": c["heat_detail"],
            "signal_breakdown": build_signal_breakdown(c),
            "status": c["lifecycle"]["status"],
            "rank_delta": c["lifecycle"]["rank_delta"],
            "seen_runs": c["lifecycle"]["seen_runs"],
            "first_seen_at": c["lifecycle"]["first_seen_at"],
            "published_at": c["published_at"],
            "links": all_links[:4],
        })

    LIVE_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    live_payload = {
        "generated_at": now_iso,
        "cadence_hours": 4,
        "run_number": run_number,
        "source_status": source_status,
        "items": live_items,
    }
    LIVE_JSON_PATH.write_text(json.dumps(live_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return enriched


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
    parser.add_argument("--out", default="", help="Write full candidate JSON payload to this path.")
    parser.add_argument("--live", action="store_true", help="Update data/live_state.json and docs/data/live.json (4h snapshot).")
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

    # For --live, include already-published items so the 4h live board reflects real-time reality
    seen_ids = set() if (args.include_seen or args.live) else load_seen_ids()
    ranked = merge_and_rank(raw_items, seen_ids)

    if args.live:
        ranked = update_live_state_and_export(ranked, source_status)

    if args.out:
        out_ranked = merge_and_rank(raw_items, set() if args.include_seen else load_seen_ids())
        payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total_raw": len(raw_items),
            "total_merged": len(out_ranked),
            "filtered_seen_count": 0 if args.include_seen else len(load_seen_ids()),
            "source_status": source_status,
            "candidates": out_ranked[: args.top],
        }
        Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"Fetched {len(raw_items)} raw items -> {len(ranked)} unique candidates.")
    for name, st in sorted(source_status.items()):
        mark = "OK" if st["ok"] else f"ERR ({st.get('error', '')[:80]})"
        print(f"  - {name:16s}: {st['count']:2d} [{mark}]")

    print("\nTop 12 Meta-Ranked:")
    for idx, c in enumerate(ranked[:12], start=1):
        srcs = ",".join(c["sources"])
        tag = ""
        if c.get("lifecycle"):
            st = c["lifecycle"]["status"]
            if st == "new":
                tag = " [NEW]"
            elif st == "rising":
                tag = f" [↑{c['lifecycle']['rank_delta']}]"
        print(f"{idx:2d}. [{c.get('live_score', c['meta_score']):.2f}]{tag} ({srcs}) {c['title']}")


if __name__ == "__main__":
    main()

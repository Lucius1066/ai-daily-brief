#!/usr/bin/env python3
"""Source-native AI/engineering boards. Fetch, retain observations, and export.

Each source gets up to five entries in its own native order. No common heat
scale, title-similarity ranking, preference weights, or cross-source promotion.
Exact article identities are shared only for caching analyses and detail pages.
"""
from __future__ import annotations

import argparse
import gzip
import html
import json
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

ROOT = Path(__file__).resolve().parent.parent
SEEN_PATH = ROOT / "data" / "seen.json"
QUEUE_PATH = ROOT / "data" / "candidate_queue.json"
SUMMARIES_PATH = ROOT / "data" / "summaries.json"
LIVE_JSON_PATH = ROOT / "docs" / "data" / "live.json"
ANALYSES_PATH = ROOT / "docs" / "data" / "analyses.json"
HISTORY_DIR = ROOT / "docs" / "data" / "source-history"
LEGACY_SEED_PATH = ROOT / "data" / "source_history_seed.json"
USER_AGENT = "ai-daily-brief/0.5 (+https://github.com/Lucius1066/ai-daily-brief)"
LIMIT = 5
QUEUE_HOURS = 48
STALE_HOURS = 24
RSS_DAYS = 14

# Order is presentation order, not a ranking of sources.
def spec(id, group, label, abbr, color, url, order, endpoint=None):
    return dict(id=id, group=group, label=label, abbr=abbr, color=color,
                url=url, order=order, endpoint=endpoint)


SOURCES = [
    spec("hackernews", "primary", "Hacker News", "HN", "#ff6600",
         "https://news.ycombinator.com/", "官方 Top Stories", "https://hacker-news.firebaseio.com/v0/topstories.json"),
    spec("alphaxiv", "primary", "alphaXiv", "αX", "#6366f1",
         "https://www.alphaxiv.org/", "Hot · 近 3 天",
         "https://api.alphaxiv.org/papers/v3/feed?sort=Hot&pageNum=0&pageSize=5&interval=3%20Days"),
    spec("huggingface", "primary", "Hugging Face Papers", "HF", "#d6a10a",
         "https://huggingface.co/papers", "Daily Papers 当日原生热榜", "https://huggingface.co/papers"),
    spec("lesswrong", "safety", "LessWrong", "LW", "#57785a",
         "https://www.lesswrong.com/", "Frontpage RSS · 近 14 天", "https://www.lesswrong.com/feed.xml?view=frontpage"),
    spec("alignmentforum", "safety", "AI Alignment Forum", "AF", "#527c77",
         "https://www.alignmentforum.org/", "RSS · 近 14 天", "https://www.alignmentforum.org/feed.xml"),
    spec("localllama", "models", "r/LocalLLaMA", "RL", "#ff4500",
         "https://www.reddit.com/r/LocalLLaMA/", "Reddit 社区（暂不可自动采集）"),
    spec("machinelearning", "models", "r/MachineLearning", "RM", "#ff4500",
         "https://www.reddit.com/r/MachineLearning/", "Reddit 社区（暂不可自动采集）"),
    spec("lobsters", "engineering", "Lobsters", "LB", "#ac130d",
         "https://lobste.rs/", "Hottest", "https://lobste.rs/hottest.json"),
    spec("github_trending", "engineering", "GitHub Trending", "GH", "#64748b",
         "https://github.com/trending?since=daily", "Daily Trending", "https://github.com/trending?since=daily"),
    spec("openai_blog", "official", "OpenAI", "OA", "#10a37f",
         "https://openai.com/news/", "RSS · 近 14 天", "https://openai.com/news/rss.xml"),
    spec("anthropic_blog", "official", "Anthropic", "AN", "#d97757",
         "https://www.anthropic.com/news", "第三方 RSS 镜像 · 近 14 天",
         "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_news.xml"),
    spec("deepmind_blog", "official", "Google DeepMind", "DM", "#4285f4",
         "https://deepmind.google/blog/", "RSS · 近 14 天", "https://deepmind.google/blog/rss.xml"),
    spec("transluce", "official", "Transluce Research", "TR", "#456a8a",
         "https://transluce.org/research", "研究页 · 近 14 天", "https://transluce.org/research"),
    spec("metr", "official", "METR", "ME", "#58736b",
         "https://metr.org/blog/", "官方 RSS · 近 14 天", "https://metr.org/feed.xml"),
]
SOURCE_BY_ID = {s["id"]: s for s in SOURCES}
REDDIT_DISABLED = "Reddit 已于 2026-11-13 停止 RSS；未配置获授权的 Data API。"
REDDIT_NOTICE = "https://support.reddithelp.com/hc/en-us/articles/55472297340308-Changelog-November-10-2026"

ARXIV_RE = re.compile(r"(?:arxiv\.org/(?:abs|pdf|html)/|alphaxiv\.org/(?:abs|overview)/|huggingface\.co/papers/)(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
ARXIV_PLAIN = re.compile(r"^(\d{4}\.\d{4,5})(?:v\d+)?$")
DATE_RE = re.compile(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{1,2}, \d{4}\b")


def http_get(url: str, timeout: int = 18) -> bytes:
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json,application/rss+xml,application/atom+xml,text/html",
        "Accept-Encoding": "gzip",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content = response.read()
            return gzip.decompress(content) if response.headers.get("Content-Encoding", "").lower() == "gzip" else content
    except urllib.error.HTTPError:
        # A refusal or rate limit is final. Never use another transport to bypass it.
        raise
    except (urllib.error.URLError, TimeoutError):
        curl = shutil.which("curl")
        if not curl:
            raise
        # Transport errors (not access denials) only; same public endpoint and identity.
        return subprocess.check_output([curl, "-fsSL", "--compressed", "--max-time", str(timeout),
                                        "-A", USER_AGENT, url], stderr=subprocess.PIPE)


def fetch_json(url: str) -> Any:
    return json.loads(http_get(url))


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        try:
            dt = parsedate_to_datetime(value)
        except (ValueError, TypeError):
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def clean_text(text: Any) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))).strip()


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().removeprefix("www.")
    query = sorted((k, v) for k, v in parse_qsl(parsed.query)
                   if not k.lower().startswith("utm_") and k.lower() not in {"ref", "source"})
    return urlunparse(("https", host, parsed.path.rstrip("/"), "", urlencode(query), ""))


def paper_id(value: Any) -> str | None:
    text = str(value or "").strip()
    match = ARXIV_PLAIN.match(text) or ARXIV_RE.search(text)
    return match.group(1) if match else None


def canonical_id(url: str) -> str:
    # Match only the actual linked resource, never a reference in an abstract.
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    aid = paper_id(url) if host in {"arxiv.org", "alphaxiv.org", "huggingface.co"} else None
    if aid:
        return f"arxiv:{aid}"
    parts = parsed.path.strip("/").split("/")
    if host in {"lesswrong.com", "alignmentforum.org"} and len(parts) >= 2 and parts[0] == "posts":
        return f"lw:{parts[1]}"
    if host == "github.com" and len(parts) == 2 and all(parts):
        return "gh:" + "/".join(parts).removesuffix(".git").lower()
    return f"url:{normalize_url(url)}"


def row(title, url, rank=None, *, published_at="", summary="", discussion_url="", signal="", github_url=""):
    if not title or urlparse(str(url)).scheme not in {"http", "https"}:
        raise ValueError("Missing title or public HTTP(S) URL")
    return dict(title=clean_text(title), url=str(url), rank=rank, published_at=published_at or "",
                summary=clean_text(summary)[:420], discussion_url=discussion_url or "", signal=signal,
                github_url=github_url or "")


def require_list(data, name):
    if not isinstance(data, list):
        raise ValueError(f"Unexpected {name} response format")
    return data


def fetch_hn(source):
    ids = require_list(fetch_json(source["endpoint"]), "HN topstories")
    if not ids:
        raise ValueError("HN topstories is empty")
    # The official API's list order is the authoritative front-page rank.
    result = []
    for rank, oid in enumerate(ids[:LIMIT], 1):
        item = fetch_json(f"https://hacker-news.firebaseio.com/v0/item/{int(oid)}.json")
        if not isinstance(item, dict):
            raise ValueError("HN item unavailable")
        if item.get("deleted") or item.get("dead"):
            continue
        discussion = f"https://news.ycombinator.com/item?id={oid}"
        date = datetime.fromtimestamp(item["time"], timezone.utc).isoformat() if item.get("time") else ""
        result.append(row(item.get("title"), item.get("url") or discussion, rank,
                          published_at=date, discussion_url=discussion,
                          signal=f"{item.get('score', 0)} 分 · {item.get('descendants', 0)} 评论"))
    return result


class HFDailyPage(HTMLParser):
    """Read the public Daily Papers page's visible ranked headings.

    The default undated daily_papers API lists recent submissions, while
    sort=trending selects a different, site-wide Trending Papers view. Neither
    represents the ordering of the Daily Papers page.
    """
    def __init__(self):
        super().__init__()
        self.heading = False
        self.ids = []
        self.daily = None
        self.trending = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("data-target") == "DailyPapers":
            try:
                props = json.loads(a.get("data-props", ""))
                if isinstance(props, dict):
                    self.trending = bool(props.get("isTrending"))
                    if not self.trending and isinstance(props.get("dailyPapers"), list):
                        self.daily = props
            except (TypeError, ValueError):
                pass
        if tag == "h3":
            self.heading = True
        if tag == "a" and self.heading:
            url = urlparse(a.get("href", ""))
            if url.hostname not in {None, "huggingface.co", "www.huggingface.co"}:
                return
            match = re.fullmatch(r"/papers/(\d{4}\.\d{4,5})/?", url.path)
            if match and match.group(1) not in self.ids:
                self.ids.append(match.group(1))

    def handle_endtag(self, tag):
        if tag == "h3":
            self.heading = False


def fetch_hf(source):
    page = HFDailyPage()
    page.feed(http_get(source["endpoint"]).decode("utf-8"))
    # Metadata embedded in the public page avoids further requests. If absent,
    # the visible heading sequence remains the authority; use the documented
    # per-paper API only for metadata, never for rank.
    if page.trending:
        raise ValueError("Hugging Face returned Trending Papers, not Daily Papers")
    entries = (page.daily or {}).get("dailyPapers", [])
    metadata = {(it.get("paper") or {}).get("id"): it for it in entries if isinstance(it, dict)}
    if not page.ids:
        if page.daily is not None and not entries:
            return []
        raise ValueError("Hugging Face Daily Papers headings not found")
    if entries and any(aid not in metadata for aid in page.ids[:LIMIT]):
        raise ValueError("Hugging Face Daily Papers heading/metadata mismatch")
    result = []
    for rank, aid in enumerate(page.ids[:LIMIT], 1):
        item = metadata.get(aid, {})
        paper = item.get("paper") or fetch_json(f"https://huggingface.co/api/papers/{aid}")
        if not isinstance(paper, dict) or paper.get("id") != aid:
            raise ValueError("Hugging Face paper metadata unavailable")
        r = row(item.get("title") or paper.get("title"), f"https://arxiv.org/abs/{aid}", rank,
                published_at=paper.get("publishedAt") or "",
                summary=paper.get("ai_summary") or item.get("summary") or paper.get("summary"),
                discussion_url=f"https://huggingface.co/papers/{aid}",
                github_url=paper.get("githubRepo"), signal=f"{paper.get('upvotes', 0)} 赞")
        if page.daily and page.daily.get("dateString"):
            r["source_date"] = page.daily["dateString"]
        result.append(r)
    return result


def fetch_alphaxiv(source):
    data = fetch_json(source["endpoint"])
    if not isinstance(data, dict):
        raise ValueError("Unexpected alphaXiv response format")
    papers = require_list(data.get("papers"), "alphaXiv papers")
    result = []
    for rank, p in enumerate(papers[:LIMIT], 1):
        universal = str(p.get("universal_paper_id") or "")
        aid = paper_id(universal or p.get("canonical_id"))
        if aid:
            paper_page = f"https://www.alphaxiv.org/abs/{aid}"
            primary = f"https://arxiv.org/abs/{aid}"
        elif re.fullmatch(r"[A-Za-z0-9._-]+", universal):
            # alphaXiv-exclusive papers have real stable slugs, not arXiv IDs.
            # Do not substitute an unrelated repository or the generic explore page.
            paper_page = f"https://www.alphaxiv.org/abs/{universal}"
            primary = paper_page
        else:
            raise ValueError("alphaXiv paper identifier missing")
        metrics = p.get("metrics") or {}
        result.append(row(p.get("title"), primary, rank,
                          published_at=p.get("publication_date") or p.get("first_publication_date") or "",
                          summary=p.get("abstract"), discussion_url=paper_page,
                          github_url=p.get("github_url"),
                          signal=f"{metrics.get('public_total_votes') or metrics.get('likes') or 0} 票"))
    return result


def fetch_lobsters(source):
    stories = require_list(fetch_json(source["endpoint"]), "Lobsters hottest")
    return [row(st.get("title"), st.get("url") or st.get("comments_url"), rank,
                published_at=st.get("created_at"), discussion_url=st.get("comments_url"),
                summary=st.get("description_plain"),
                signal=f"{st.get('score', 0)} 分 · {st.get('comment_count', 0)} 评论")
            for rank, st in enumerate(stories[:LIMIT], 1)]


def parse_github(raw: str) -> list:
    from bs4 import BeautifulSoup
    page = BeautifulSoup(raw, "html.parser")
    articles = page.select("article.Box-row")
    if not articles:
        raise ValueError("GitHub Trending list not found")
    result = []
    for rank, article in enumerate(articles[:LIMIT], 1):
        anchor = article.select_one("h2 a[href]")
        path = anchor.get("href", "") if anchor else ""
        if not re.fullmatch(r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", path):
            raise ValueError("GitHub Trending repository link missing")
        repo = path.lstrip("/")
        desc = article.select_one("p.col-9")
        stars = re.search(r"([\d,]+)\s+stars\s+today", article.get_text(" ", strip=True), re.I)
        result.append(row(repo, "https://github.com/" + repo, rank,
                          summary=desc.get_text(" ", strip=True) if desc else "",
                          signal=f"今日 +{stars.group(1)} ★" if stars else "今日趋势"))
    return result


def parse_feed(raw: bytes, now: datetime) -> list:
    import feedparser

    feed = feedparser.parse(raw)
    if not feed.version.startswith(("rss", "atom")):
        raise ValueError("Expected RSS or Atom feed")
    # A partly repaired malformed feed is not a reliable successful observation.
    if feed.bozo:
        raise ValueError("Malformed RSS/Atom feed")
    result = []
    dated = 0
    for entry in feed.entries:
        link = next((l.get("href", "") for l in entry.get("links", [])
                     if l.get("rel", "alternate") == "alternate"), "")
        date = entry.get("published_parsed") or entry.get("updated_parsed")
        dt = datetime(*date[:6], tzinfo=timezone.utc) if date else None
        dated += bool(dt)
        # Do not invent publication dates or refill the list with old articles.
        if not dt or not now - timedelta(days=RSS_DAYS) <= dt <= now + timedelta(hours=1):
            continue
        result.append(row(entry.get("title"), link, published_at=dt.isoformat(),
                          summary=entry.get("summary")))
    if feed.entries and not dated:
        raise ValueError("RSS/Atom entries lack readable dates")
    # Keep all actually observed recent RSS entries; LIMIT controls the preview
    # and current candidates, NOT permanent source-history ingestion.
    result.sort(key=lambda r: parse_dt(r["published_at"]), reverse=True)
    for rank, item in enumerate(result, 1):
        item["rank"] = rank
    return result


def parse_transluce(raw: str, now: datetime) -> list:
    from bs4 import BeautifulSoup

    # Semantic article/heading/link elements rather than one giant HTML regex.
    page = BeautifulSoup(raw, "html.parser")
    result, parsed = [], 0
    for article in page.select("article"):
        heading = article.select_one("h3 a[href]")
        date = DATE_RE.search(article.get_text(" ", strip=True))
        if not heading or not date:
            continue
        parsed += 1
        dt = datetime.strptime(date.group(), "%b %d, %Y").replace(tzinfo=timezone.utc)
        if not now - timedelta(days=RSS_DAYS) <= dt <= now + timedelta(hours=24):
            continue
        result.append(row(heading.get_text(" ", strip=True),
                          urljoin("https://transluce.org/research", heading["href"]),
                          published_at=dt.date().isoformat()))
    if not parsed:
        raise ValueError("Transluce dated research cards not found")
    result.sort(key=lambda r: r["published_at"], reverse=True)
    for rank, item in enumerate(result[:LIMIT], 1):
        item["rank"] = rank
    return result[:LIMIT]


# Source-specific adapters retain their own ordering policy. Adding an RSS source
# only requires its registry entry in SOURCES; it uses the default RSS adapter.
SOURCE_ADAPTERS = {
    "hackernews": lambda source, _now: fetch_hn(source),
    "huggingface": lambda source, _now: fetch_hf(source),
    "alphaxiv": lambda source, _now: fetch_alphaxiv(source),
    "lobsters": lambda source, _now: fetch_lobsters(source),
    "github_trending": lambda source, _now: parse_github(http_get(source["endpoint"]).decode("utf-8")),
    "transluce": lambda source, now: parse_transluce(http_get(source["endpoint"]).decode("utf-8"), now),
}


def fetch_source(source, now):
    adapter = SOURCE_ADAPTERS.get(source["id"])
    return adapter(source, now) if adapter else parse_feed(http_get(source["endpoint"]), now)


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def error_message(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc, subprocess.CalledProcessError):
        return "公开端点传输失败"
    return str(exc)[:180]


def collect_boards(previous, now):
    prior = {b["id"]: b for b in previous.get("boards", [])}
    def collect(source):
        base = {k: v for k, v in source.items() if k != "endpoint"}
        sid = source["id"]
        if not source["endpoint"]:
            return {**base, "state": "disabled", "observed_at": None, "items": [],
                    "error": REDDIT_DISABLED, "notice_url": REDDIT_NOTICE}
        try:
            items, observed_ids = [], set()
            rss = sid not in SOURCE_ADAPTERS
            fetched = fetch_source(source, now)
            for item in (fetched if rss else fetched[:LIMIT]):
                cid = canonical_id(item["url"])
                if cid in observed_ids:
                    continue
                observed_ids.add(cid)
                items.append({**item, "id": cid, "observed_at": now.isoformat()})
            board = {**base, "state": "fresh", "observed_at": now.isoformat(), "items": items[:LIMIT]}
            if rss:
                board["_history_items"] = items
            return board
        except Exception as exc:
            old = prior.get(sid, {})
            at = parse_dt(old.get("observed_at"))
            # Keep only the same source's last successful snapshot briefly,
            # clearly marked stale; never reuse other sources or fill a fresh empty list.
            stale = bool(at and now - timedelta(hours=STALE_HOURS) <= at <= now)
            return {**base, "state": "stale" if stale else "unavailable",
                    "observed_at": old.get("observed_at"), "items": old.get("items", [])[:LIMIT] if stale else [],
                    "error": error_message(exc)}
    with ThreadPoolExecutor(max_workers=6) as pool:
        # map preserves the declared source order regardless of completion order.
        return list(pool.map(collect, SOURCES))


def summary_projection(entry):
    if isinstance(entry, dict):
        return {k: v for k, v in entry.items() if k != "item"}
    return {"tldr": entry} if isinstance(entry, str) and entry.strip() else None


def canonical_items(boards, summaries):
    items = {}
    # Primary and discussion links from a *fresh* source are preferred for the detail,
    # but board order/title/rank always remain the native values.
    for board in sorted(boards, key=lambda b: b["state"] != "fresh"):
        for r in board["items"]:
            cid = r["id"]
            if cid not in items:
                url = f"https://arxiv.org/abs/{cid[6:]}" if cid.startswith("arxiv:") else r["url"]
                items[cid] = {"id": cid, "title": r["title"], "url": url,
                              "domain": urlparse(url).netloc.lower().removeprefix("www."),
                              "published_at": r["published_at"], "summary": r["summary"],
                              "sources": [], "placements": [], "links": [],
                              "zh_summary": summary_projection(summaries.get(cid))}
            item = items[cid]
            if not item["summary"] and r["summary"]:
                item["summary"] = r["summary"]
            if not any(s["id"] == board["id"] for s in item["sources"]):
                item["sources"].append({k: board[k] for k in ("id", "label", "abbr", "color")})
            item["placements"].append({"source_id": board["id"], "label": board["label"],
                                       "rank": r["rank"], "state": board["state"],
                                       "observed_at": r["observed_at"], "signal": r["signal"],
                                       "published_at": r["published_at"], "title": r["title"]})
            for link, label, kind in (
                (item["url"], "原文", "primary"), (r["url"], board["label"], "source"),
                (r["discussion_url"], board["label"] + " 讨论/论文页", "discussion"),
                (r["github_url"], "GitHub 仓库", "repo"),
            ):
                if link and urlparse(link).scheme in {"http", "https"} and not any(
                        normalize_url(x["url"]) == normalize_url(link) for x in item["links"]):
                    item["links"].append({"label": label, "kind": kind, "url": link,
                                          "domain": urlparse(link).netloc})
    return items


def update_queue(previous, boards, items, now):
    cutoff = now - timedelta(hours=QUEUE_HOURS)
    entries = {}
    for cid, entry in previous.get("items", {}).items():
        # Old pre-migration observations are aggregate ranks, not source ranks.
        obs = [o for o in entry["observations"] if o.get("source_id") in SOURCE_BY_ID
               and cutoff <= (parse_dt(o["at"]) or cutoff - timedelta(seconds=1)) <= now]
        if obs:
            entries[cid] = {"item": entry["item"], "observations": obs}
    for board in boards:
        if board["state"] != "fresh":
            continue
        for r in board["items"]:
            cid = r["id"]
            entry = entries.setdefault(cid, {"item": {}, "observations": []})
            entry["item"] = {k: v for k, v in items[cid].items() if k != "zh_summary"}
            observation = {"source_id": board["id"], "at": now.isoformat(), "rank": r["rank"]}
            if observation not in entry["observations"]:
                entry["observations"].append(observation)
    return {"generated_at": now.isoformat(), "retention_hours": QUEUE_HOURS, "items": entries}


def history_sort_key(record):
    return (parse_dt(record.get("published_at")) or parse_dt(record.get("first_collected_at"))
            or datetime.min.replace(tzinfo=timezone.utc))


LEGACY_SOURCE_IDS = {"openai": "openai_blog", "anthropic": "anthropic_blog",
                     "deepmind": "deepmind_blog", "github": "github_trending"}


def update_source_history(boards, previous, old_queue, old_analyses, summaries, now):
    """Append/update only actually collected items. Never prune per-source history."""
    legacy = {}
    # Preserve all available old metadata, not imaginary entries from an old
    # aggregate board's rank or lifecycle-only ID collection.
    seed = read_json(LEGACY_SEED_PATH, {"items": []})
    seeded_items = [{**it, "first_seen_at": it.get("first_seen_at") or seed.get("generated_at")}
                    for it in seed.get("items", [])]
    old_items = (previous.get("items", []) + seeded_items + old_analyses.get("items", [])
                 + [e["item"] for e in old_queue.get("items", {}).values()]
                 + [v["item"] for v in summaries.values() if isinstance(v, dict) and v.get("item")])
    for it in old_items:
        for src in it.get("sources", []):
            sid = LEGACY_SOURCE_IDS.get(src["id"], src["id"])
            if sid not in SOURCE_BY_ID:
                continue
            key = (sid, it["id"])
            at = it.get("first_seen_at") or previous.get("generated_at") or now.isoformat()
            if key in legacy:
                if parse_dt(at) and parse_dt(at) < parse_dt(legacy[key]["first_collected_at"]):
                    legacy[key]["first_collected_at"] = at
                continue
            # Earlier versions fabricated publication dates for GitHub Trending.
            published = "" if sid == "github_trending" else it.get("published_at", "")
            legacy[key] = {
                "id": it["id"], "title": it["title"], "url": it["url"],
                "discussion_url": "", "github_url": "", "summary": it.get("summary", ""),
                "signal": "", "rank": None, "published_at": published,
                "original_links": it.get("links", []),
                "first_collected_at": at, "last_observed_at": at,
                "legacy": True,
            }

    histories = {}
    for board in boards:
        sid = board["id"]
        path = HISTORY_DIR / f"{sid}.json"
        records = {r["id"]: r for r in read_json(path, {"items": []}).get("items", [])}
        if not path.exists():
            # A one-time migration; old items have no reliable native rank.
            records.update({cid: r for (src, cid), r in legacy.items() if src == sid})
        if board["state"] == "fresh":
            for r in board.get("_history_items", board["items"]):
                old = records.get(r["id"], {})
                # One specific legacy pattern: alphaXiv exclusive paper used a
                # generic Explore URL and a repo ID. Upgrade to the verified paper
                # URL only when the exact linked repo and title both agree.
                if not old and sid == "alphaxiv" and r.get("github_url"):
                    old_id = canonical_id(r["github_url"])
                    possible = records.get(old_id, {})
                    if (possible.get("legacy") and possible.get("title") == r["title"]
                            and normalize_url(possible.get("url", "")) == "https://alphaxiv.org/explore"):
                        old = records.pop(old_id)
                        old["legacy_id"] = old_id
                records[r["id"]] = {
                    **{k: v for k, v in r.items() if k != "observed_at"},
                    "first_collected_at": old.get("first_collected_at") or r["observed_at"],
                    # Missing publication time in a later scrape must not erase a known date.
                    "published_at": ((r.get("published_at") or old.get("published_at")) if old.get("legacy")
                                     else (old.get("published_at") or r.get("published_at"))) or "",
                    "last_observed_at": r["observed_at"],
                    "original_links": old.get("original_links", []),
                    **({"legacy_id": old["legacy_id"]} if old.get("legacy_id") else {}),
                    "legacy": False,
                }
        ordered = sorted(records.values(), key=lambda r: r["id"])
        ordered.sort(key=history_sort_key, reverse=True)
        data = {"source": {k: board[k] for k in ("id", "group", "label", "abbr", "color", "url", "order")},
                "generated_at": now.isoformat(), "items": ordered}
        histories[sid] = data
        board["history_count"] = len(ordered)
        # Secondary cards preview recent historical entries by date. Never pad with
        # old posts. Primary cards always show the live native order, not history.
        if board["group"] != "primary":
            board["preview_items"] = [r for r in ordered
                                      if history_sort_key(r) >= now - timedelta(days=RSS_DAYS)][:LIMIT]
    return histories


def history_detail(source, record):
    cid = record["id"]
    url = f"https://arxiv.org/abs/{cid[6:]}" if cid.startswith("arxiv:") else record["url"]
    links = [{"url": url, "label": "原文", "kind": "primary", "domain": urlparse(url).netloc}]
    for key, label in (("discussion_url", "来源讨论"), ("github_url", "GitHub 仓库")):
        link = record.get(key)
        if link and not any(x["url"] == link for x in links):
            links.append({"url": link, "label": label, "kind": "other", "domain": urlparse(link).netloc})
    for link in record.get("original_links", []):
        if link.get("url") and not any(x["url"] == link["url"] for x in links):
            links.append(link)
    return {"id": cid, "title": record["title"], "url": url, "summary": record.get("summary", ""),
            "published_at": record.get("published_at", ""), "first_collected_at": record["first_collected_at"],
            "sources": [{k: source[k] for k in ("id", "label", "abbr", "color")}],
            "links": links, "placements": [{"source_id": source["id"], "label": source["label"],
                                            "rank": record.get("rank"), "state": "history",
                                            "observed_at": record["last_observed_at"],
                                            "signal": record.get("signal", "")}]}


def build_analyses(summaries, previous, old_queue, queue, items, histories, previous_analyses):
    """Make a canonical analysis projection without changing source observations."""
    available = {it["id"]: it for it in previous_analyses.get("items", [])}
    available.update({it["id"]: it for it in previous.get("items", [])})
    available.update({cid: entry["item"] for cid, entry in old_queue.get("items", {}).items()})
    available.update({cid: entry["item"] for cid, entry in queue["items"].items()})
    available.update(items)
    for data in histories.values():
        for record in data["items"]:
            if record["id"] in summaries and record["id"] not in available:
                available[record["id"]] = history_detail(data["source"], record)
    analyses = []
    for cid, entry in sorted(summaries.items()):
        item = available.get(cid) or (entry.get("item") if isinstance(entry, dict) else None)
        if item:
            analyses.append({**item, "zh_summary": summary_projection(entry)})
    return analyses


def project_summaries(now):
    """Project approved summaries without a network request, rank change or new observation."""
    summaries = read_json(SUMMARIES_PATH, {"summaries": {}}).get("summaries") or {}
    live = read_json(LIVE_JSON_PATH, {"items": []})
    queue = read_json(QUEUE_PATH, {"items": {}})
    previous_analyses = read_json(ANALYSES_PATH, {"items": []})
    histories = {path.stem: read_json(path, {"items": []}) for path in sorted(HISTORY_DIR.glob("*.json"))}
    projected = [{**it, "zh_summary": summary_projection(summaries.get(it["id"]))}
                 for it in live.get("items", [])]
    items = {it["id"]: it for it in projected}
    analyses = build_analyses(summaries, live, queue, queue, items, histories, previous_analyses)
    # Projection is not a new observation. Preserve metadata of existing archive
    # records and change only their analysis; full collection owns metadata updates.
    saved = {it["id"]: it for it in previous_analyses.get("items", [])}
    analyses = [{**saved.get(it["id"], it), "zh_summary": it["zh_summary"]} for it in analyses]
    # Idempotent replays do not advance archive timestamps, much less the live clock.
    if analyses != previous_analyses.get("items", []):
        write_json(ANALYSES_PATH, {"generated_at": now.isoformat(), "items": analyses})
    if projected != live.get("items", []):
        write_json(LIVE_JSON_PATH, {**live, "items": projected})
    return len(analyses)


def export_live(boards, previous, now):
    summaries = read_json(SUMMARIES_PATH, {"summaries": {}}).get("summaries") or {}
    items = canonical_items(boards, summaries)
    old_queue = read_json(QUEUE_PATH, {"items": {}})
    queue = update_queue(old_queue, boards, items, now)
    previous_analyses = read_json(ANALYSES_PATH, {"items": []})
    histories = update_source_history(boards, previous, old_queue, previous_analyses, summaries, now)
    analyses = build_analyses(summaries, previous, old_queue, queue, items, histories, previous_analyses)
    # Keep full RSS harvests internal; the live board contract stays Top5.
    boards = [{k: v for k, v in b.items() if k != "_history_items"} for b in boards]
    payload = {
        "schema_version": 2, "generated_at": now.isoformat(), "cadence_hours": 4,
        "run_number": int(previous.get("run_number") or 0) + 1,
        "source_status": {b["id"]: {"ok": b["state"] == "fresh", "state": b["state"],
                                   "count": len(b["items"]), "observed_at": b["observed_at"],
                                   **({"error": b["error"]} if "error" in b else {})} for b in boards},
        "boards": boards, "items": list(items.values()),
    }
    # Separate generated files belong solely to the refresh job.
    write_json(QUEUE_PATH, queue)
    for sid, data in histories.items():
        write_json(HISTORY_DIR / f"{sid}.json", data)
    write_json(ANALYSES_PATH, {"generated_at": now.isoformat(), "items": analyses})
    write_json(LIVE_JSON_PATH, payload)
    return payload


def load_seen_ids():
    return set((read_json(SEEN_PATH, {"seen": {}}).get("seen") or {}).keys())


def main():
    parser = argparse.ArgumentParser(description="Fetch independent AI/engineering source boards.")
    parser.add_argument("--out", default="", help="Write a unique candidate list for the historical daily brief.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="Update live boards, 48h queue and analysis archive.")
    mode.add_argument("--project-summaries", action="store_true", help="Project approved summaries only, without collecting sources.")
    parser.add_argument("--top", type=int, default=60, help="Maximum unique candidates in --out (presentation order).")
    parser.add_argument("--include-seen", action="store_true", help="Include IDs already covered by the daily brief.")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    if args.project_summaries:
        if args.out:
            parser.error("--project-summaries cannot be used with --out")
        print(f"Projected {project_summaries(now)} approved analyses without collecting sources.")
        return
    previous = read_json(LIVE_JSON_PATH, {"items": []})
    boards = collect_boards(previous, now)
    if args.live:
        if "boards" not in previous and not any(b["state"] == "fresh" for b in boards):
            raise RuntimeError("All sources failed during initial migration; previous snapshot retained")
        payload = export_live(boards, previous, now)
    else:
        payload = {"items": list(canonical_items(boards, {}).values())}
    if args.out:
        # Preserve fields used by legacy daily-post tooling; no global score.
        seen = set() if args.include_seen else load_seen_ids()
        candidates = [{"canonical_id": it["id"], "primary_url": it["url"], "title": it["title"],
                       "summary": it["summary"], "published_at": it["published_at"],
                       "sources": [s["id"] for s in it["sources"]], "placements": it["placements"],
                       "links": [x["url"] for x in it["links"]]}
                      for it in payload["items"] if it["id"] not in seen
                      and any(p["state"] == "fresh" for p in it["placements"])]
        write_json(Path(args.out), {"generated_at": now.isoformat(), "total_merged": len(candidates),
                                   "source_status": {b["id"]: b["state"] for b in boards},
                                   "candidates": candidates[:args.top]})
    for b in boards:
        print(f"{b['label']}: {b['state']} ({len(b['items'])} entries)"
              + (f" — {b['error']}" if b.get("error") else ""))


if __name__ == "__main__":
    main()

---
name: ai-daily-brief
description: Aggregate frontier AI & engineering trends from Hugging Face Daily Papers, alphaXiv, Hacker News, GitHub Trending, and major AI lab blogs, deep-read primary sources (using focused subagents when available), and publish a daily Chinese brief to the GitHub Pages blog in this repository.
---

# AI Daily Brief Publisher Skill

Use this skill whenever triggered by a daily schedule or asked to generate and publish a new AI frontier morning brief (`早报`) into this repository (`Lucius1066/ai-daily-brief`).

## Live Chinese analyses (summary-only mode)

When asked to enrich the 4h live board rather than publish a new daily forum post:
1. Pull the latest main and run `python scripts/brief_cli.py top --window-hours 24 --limit 15 --missing-summary`.
   This uses observed candidates across the whole recent window, not just the current top 35. The window starts accumulating at the first successful refresh after upgrading.
2. Check outstanding summary PRs and skip their IDs. Select 5–10 worthwhile primary sources, including significant official launches and promising work which may not yet be popular. Two subagents read different subsets; cross-check disputed claims only.
3. Write each verified analysis with `set-summary` as below. **Commit only `data/summaries.json`**, open a PR for approval, and do not edit `docs/data/live.json`, `docs/data/analyses.json`, the candidate queue or lifecycle state. The 4h job projects approved analyses to the site, including previously reviewed articles which have dropped off the board.
4. Do not post to GitHub Discussions or modify user preferences as part of summary-only mode.

## Core Principles

1. **Evidence over hype**: Popularity on a ranking board is only a discovery signal, never proof of quality. Always inspect the primary source (paper HTML/abstract, GitHub README, or official lab post) before recommending an item.
2. **Cross-source consensus matters**: Items appearing across multiple boards (e.g., both Hugging Face Daily Papers and alphaXiv, or both Hacker News and GitHub Trending) deserve priority review.
3. **No duplicate stories**: Respect `data/seen.json` and recent files in `docs/posts/` so previously covered stories are not repeated unless there is a major update.
4. **Budget-conscious delegation**: If delegating to subagents, spawn at most **2–3 focused subagents** (e.g., Papers, Engineering/HN/GitHub, Official Labs). Never spawn one subagent per candidate link.

## Step-by-Step Workflow

### Step 1: Collect & Merge Candidates
Run the deterministic collector script from the repository root:

```bash
python scripts/fetch_candidates.py --out candidates_latest.json
```

If shell execution is unavailable, fetch the primary endpoints directly:
- Hacker News Front Page: `https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=30`
- Hugging Face Daily Papers: `https://huggingface.co/api/daily_papers`
- alphaXiv Trending: `https://api.alphaxiv.org/papers/v3/feed?sort=Hot&pageNum=0&pageSize=25&interval=3%20Days`
- GitHub Trending: `https://github.com/trending?since=daily`
- Lab Feeds: OpenAI (`https://openai.com/news/rss.xml`), DeepMind (`https://deepmind.google/blog/rss.xml`), Anthropic (`https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_news.xml`)

Inspect `candidates_latest.json` (already deduplicated against `data/seen.json` and ranked by multi-source consensus + normalized board rank).

### Step 2: Select Top 8–10 Candidates for Deep Reading
Shortlist 8–10 high-signal candidates covering:
- Multi-source consensus items (`source_count >= 2`)
- Major official AI lab announcements (even if not yet trending on boards)
- High-substance papers with code/benchmarks or widely debated engineering releases

Discard pure clickbait, marketing fluff without technical details, and non-tech off-topic HN items.

### Step 3: Deep-Read Primary Sources (Subagent Split)
Spawn up to 2–3 subagents in parallel (or read sequentially if single-agent):
- **Subagent A — Papers (HF / alphaXiv)**: Open the paper's `https://arxiv.org/html/<id>` (or abstract + linked GitHub repo). Return for each paper: core method, concrete benchmark numbers, code availability, and real limitations.
- **Subagent B — Engineering & Labs (HN / GitHub / Official Blogs)**: Open the primary post/README and skim top HN engineering comments for caveats, reproduction reports, or architectural trade-offs.

Every subagent must return verifiable facts with exact URLs—no fabricated numbers or unverified claims.

### Step 4: Write Today's Brief (`docs/posts/YYYY-MM-DD.md`)
Curate **3–5 top stories** plus **3–5 brief quick-hits** in concise Chinese. Write the file to `docs/posts/YYYY-MM-DD.md` (Beijing time date) using this exact template:

```markdown
# AI 前沿早报｜YYYY-MM-DD

> 今日核心脉络：用 1–2 句话概括今天最值得关注的技术主线。

## 今日总览

- **主线 1**：...
- **主线 2**：...
- **主线 3**：...

---

## 精选深挖

### 1. <中文标题 / 项目或论文原名>

- **来源与信号**：`Hugging Face #1` · `alphaXiv` · `GitHub`（写明真实榜单/点赞/评论信号）
- **是什么**：用 2–3 句话讲清核心工作或发布内容。
- **为什么值得关注**：相比现有方案的实质变化，避免空泛吹捧。
- **关键事实与局限**：列具体实验数据、开源/可用状态，以及明确局限或社区质疑点。
- **原始链接**：[原文/论文](URL) ｜ [代码/讨论](URL)

(重复至第 3–5 条)

---

## 次级速览

- **[标题](URL)**（来源）：一句话说明核心事实。
```

### Step 5: Sync Site Index & Seen History
Run the publisher script with the canonical IDs (`canonical_id` from `candidates_latest.json`) of all items covered in the post:

```bash
python scripts/publish_post.py --date YYYY-MM-DD --ids "arxiv:XXXX.XXXXX,gh:owner/repo,hn:123456"
```

This automatically updates:
- `docs/data/forum.json` (feeds the Discourse-style web forum)
- `docs/_sidebar.md`
- `docs/README.md`
- `data/seen.json`

Optionally, to backfill Chinese analyses on the 4-hour **Live** feed detail pages (`#/live/<id>`) or adjust the user's ranking preferences without hand-editing JSON, use `scripts/brief_cli.py`:

```bash
# 1. Inspect top live items that still lack a Chinese summary
python scripts/brief_cli.py top --limit 10 --missing-summary

# 2. Save verified Chinese analysis (only writes data/summaries.json; next refresh publishes it)
python scripts/brief_cli.py set-summary --id "arxiv:2612.37438" --tldr "..." --why "..." --caveats "..."

# 3. Adjust user interest weights when asked (e.g. boost or demote topics/sources)
python scripts/brief_cli.py set-pref --keyword "reinforcement learning" --weight 8 --note "user interested"

# 4. Search live feed and archived posts
python scripts/brief_cli.py search "DeepSeek"
```

### Step 6: Publish to GitHub Discussions (Forum View) & Commit
1. Publish today's brief as structured forum threads (1 overview in `Announcements` + individual topic threads with tags so the user can upvote, filter, and comment):

```bash
python scripts/post_discussion.py --publish-brief docs/posts/YYYY-MM-DD.md
```

2. Do **not** commit `candidates_latest.json` (already in `.gitignore`).
3. Commit `docs/posts/YYYY-MM-DD.md`, `docs/data/forum.json`, `docs/_sidebar.md`, `docs/README.md`, and `data/seen.json` with message `brief: add YYYY-MM-DD daily brief`.
4. Push to `main` (or open a PR to `main` if direct push requires approval). GitHub Pages serves `/docs` automatically with zero build step.
5. Send the user a concise notification containing the GitHub Discussions URL `https://github.com/Lucius1066/ai-daily-brief/discussions`, the live page URL `https://lucius1066.github.io/ai-daily-brief/#/posts/YYYY-MM-DD`, and the 3-bullet summary.

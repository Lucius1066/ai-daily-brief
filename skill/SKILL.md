---
name: ai-daily-brief
description: Inspect independent AI and engineering source boards, deep-read primary links with focused subagents, write verified Chinese analyses into ai-daily-brief, and preserve source history.
---

# AI Daily Brief

Repository: Lucius1066/ai-daily-brief.

## Summary-only mode (usual daily enrichment)

The website refreshes every 4h at minute 17 without an LLM; approved summaries merged to main trigger a separate summary-only projection in the same serialized workflow. Its main boards are the **native HN, alphaXiv Hot, HF Daily Papers page top 5**, and secondary sources have their own lists and permanent histories. There is no common heat index, recommendation system, or personalized ranking. Never change the native rank/order, fill unavailable boards with other sources, or generate claims from popularity.

1. Pull latest main. Inspect candidates from each source as needed:
   ```bash
   python scripts/brief_cli.py top --limit 15 --missing-summary
   python scripts/brief_cli.py top --window-hours 24 --source hackernews --limit 10 --missing-summary
   python scripts/brief_cli.py top --window-hours 24 --source alphaxiv --limit 10 --missing-summary
   python scripts/brief_cli.py top --window-hours 24 --source huggingface --limit 10 --missing-summary
   ```
   `--source` accepts IDs from the collector (e.g. lesswrong, alignmentforum, lobsters, github_trending, transluce, metr, openai_blog, deepmind_blog, anthropic_blog). The 48h window only limits the research candidate queue, not the website's permanent source histories. A source explicitly marked unavailable/disabled is not a replacement target.
2. Check outstanding summary PRs and skip IDs already being researched. Select about 5–10 genuinely interesting items, prioritizing the user's requested source boards and important primary announcements; no forced quotas.
3. Split primary-source reading among up to two subagents. Read the paper/official publication/project README, verify the actual contribution, concrete evidence and limitations. Separate author claims, independent reproducibility evidence, and community comments. A cross-post (especially LW/AF) is not independent validation. Cross-check only when needed.
4. Use the CLI to write Chinese analysis:
   ```bash
   python scripts/brief_cli.py set-summary --id "arxiv:2612.37438" --tldr "..." --why "..." --caveats "..."
   ```
   For a full-source review, aim for about 100–180 Chinese characters and 2–4 sentences in `tldr`: identify the subject, the actual contribution or change, and one concrete supporting result or example when the source provides it. Use `why` for genuinely distinct significance/context and `caveats` for substantive evidence limits, scope, or unresolved questions. Do not repeat the TLDR or pad to a word count. If the available material is short or incomplete, write honestly shorter and label source-excerpt-only text as “【简介】” (not a verified full-source analysis). Include original links in the analysis when useful. Multiple boards use the same canonical ID, so write the summary once.
   Optionally, for caller-provided local original article text/HTML, `brief_cli.py prepare-summary --id ... --article-file ... --format html` exports bounded evidence and its input hash; `set-summary --id ... --analysis-json reviewed.json` imports reviewed structured fields with evidence URLs. Neither command calls a model or fetches originals. Without a supplied original, the extracted input is only a source excerpt, not full-source verification. Install `requirements.txt` before collecting sources or extracting local HTML.
5. Commit **only `data/summaries.json`** from a fresh branch and open a PR for the owner to approve. Do not automatically merge. Do not manually edit `docs/data/live.json`, `docs/data/analyses.json`, `docs/data/source-history/`, or the candidate queue; the 4h workflow owns these generated data files. Do not send a Discussions notification or alter preferences as part of this mode. The merge-triggered projection (and the next successful 4h refresh as fallback) publishes the approved summary even if the article has left the native boards. Never treat a summary projection as a new source observation.

## Historical daily forum brief (only when separately requested)

For compatibility, `python scripts/fetch_candidates.py --out candidates_latest.json` emits a deduplicated candidate list in fixed source presentation order, not a composite score. Respect `data/seen.json` and recent historical issues. After inspecting primary links, write concise Chinese Markdown in `docs/posts/YYYY-MM-DD.md` (Beijing time date). Use explicit `## 今日总览`, `## 精选深挖` headings, and numbered `### 1. Title` entries with fields:

- **来源与信号**：actual source observation, not a quality claim
- **是什么**：core contribution
- **为什么值得关注**：substantive change
- **关键事实与局限**：evidence and limits
- **原始链接**：original and relevant code/discussion

Optionally add `## 次级速览` with `- **[标题](URL)**（来源）：一句话说明核心事实。`

Use `python scripts/publish_post.py --date YYYY-MM-DD --ids "canonical-id,canonical-id,..."` to produce the old forum JSON, indexes and seen history. Commit the post and these generated daily-post files on a review branch, not `candidates_latest.json`. Do not publish to Discussions or merge without separate explicit authorization. This legacy workflow is independent of the native source board.

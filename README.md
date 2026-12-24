# AI Daily Brief

面向 AI / 工程的独立来源聚合器。GitHub Pages 静态网页 + 确定性 Python 采集 + Agent 原文核实。**无统一热度、推荐算法、个性化排名。**

在线阅读：https://lucius1066.github.io/ai-daily-brief/

## 首页与细榜

- 主榜按源采用紧凑横向条目列表，分别展示 Hacker News 官方 Top Stories、alphaXiv Hot（3天）、Hugging Face Daily Papers 当轮原生前 5 项。保持原生顺序；同来源的重复文章不补位。失败时只标记状态、上次成功时间和历史入口，不拿历史条目冒充当前 Top 5。
- 次级分组：AI 安全（LessWrong / AI Alignment Forum）、开源模型与研究社区（Reddit）、工程（Lobsters / GitHub Trending）、官方与研究机构（OpenAI、Anthropic、Google DeepMind、Transluce Research、METR）。每个来源分别展示最近收录预览，最多 5 条、最多回看近 14 天。普通 RSS 实际返回的近14天文章（有效日期）全部进入永久收录历史，不因首页预览仅 5 条而漏收；当前榜与研究候选窗口仍只取前5。新内容少时就显示少量。
- 点击来源进入细榜，永久保留实际收录过的文章，按来源提供的原始发布时间倒序，缺失时用首次收录时间。25 条/页；仅加载所打开的来源文件。重复刷新同一文章不会重新计入新文章。
- 同一文章的不同来源行保持独立，使用共同 canonical ID 和中文分析；LessWrong/Alignment Forum 的同 ID 交叉发布不视为两份独立证据。精确 URL、arXiv ID、LW/AF post ID 用于身份判断；不按标题相似或关联仓库合并不同文章。
- 首轮升级迁移当前旧快照和已有摘要/队列中可用的文章元数据，标记旧快照迁入，不伪造当轮原生排名或回填不可用历史。现有分析、历史日刊和浏览器本地收藏继续可访问。

## 数据来源

| 来源 | 采集方式 / 原生顺序 |
|---|---|
| [Hacker News](https://github.com/HackerNews/API) | 官方 topstories.json，按返回 ID 顺序读取前 5 |
| [alphaXiv](https://www.alphaxiv.org/) | Hot feed (3 Days)，兼容独家论文的真实页面标识 |
| [HF Papers](https://huggingface.co/papers) | Daily Papers 官网当日可见榜位（不使用无日期 API 或全站 Trending；原文元数据来自同页/官方 API） |
| [LessWrong](https://www.lesswrong.com/feed.xml?view=frontpage)、[Alignment Forum](https://www.alignmentforum.org/feed.xml) | 站点 RSS，近14天按发布时间 |
| [r/LocalLLaMA](https://www.reddit.com/r/LocalLLaMA/)、[r/MachineLearning](https://www.reddit.com/r/MachineLearning/) | **暂未接入**。Reddit 官方已宣布于 2026-11-13 停止 RSS；未配置获授权 API，不绕行访问限制。[官方说明](https://support.reddithelp.com/hc/en-us/articles/55472297340308-Changelog-November-10-2026) |
| [Lobsters](https://lobste.rs/hottest.json) | Hottest 公共 JSON 顺序 |
| [GitHub Trending](https://github.com/trending?since=daily) | 官方 Daily Trending 页面顺序；无仓库发布时间时显示首次收录 |
| OpenAI、DeepMind、METR | 站方 RSS 近14天 |
| Anthropic | 现有第三方 RSS 镜像（页面明确标记），链接到原始文章 |
| [Transluce Research](https://transluce.org/research) | 公开研究页的日期及语义文章卡片；若页面变化则单独报失效 |

## 工作流

```bash
# 一次性安装两个解析组件（RSS/Atom 与 HTML）；无需后端、数据库或模型 SDK
python -m pip install -r requirements.txt
# 只读检查来源，不写网页或发送通知
python scripts/fetch_candidates.py
# 每 4 小时由 GitHub Actions 在北京时间08:17/12:17/16:17/20:17/00:17/04:17错峰运行（不需要 LLM/密钥）
python scripts/fetch_candidates.py --live

# 当前各来源候选，先主榜再次榜，固定展示顺序，不做跨源排名
python scripts/brief_cli.py top --limit 15 --missing-summary
# 最近 48 小时的研究审阅窗口，指定来源，按该源最近观测及原生榜位
python scripts/brief_cli.py top --window-hours 24 --source alphaxiv --limit 10 --missing-summary
python scripts/brief_cli.py set-summary --id "arxiv:..." --tldr "..." --why "..." --caveats "..."
python scripts/brief_cli.py search "Agent"
# 已审核摘要合并 main 时自动运行；仅重投影，不产生新榜位或采集时钟
python scripts/fetch_candidates.py --project-summaries
```

Dot 每日只深读值得关注的少量原文，根据 [Skill](./skill/SKILL.md) 分配两位子代理。摘要 PR **只修改 `data/summaries.json`**，按用户授权审批/合并；合入 main 后由同一串行 workflow 触发无网络的摘要投影。采集任务和摘要投影共用一个并发组，不中断正在运行的采集；遇并发 push 拒绝时 rebase 后重新投影最新已批准摘要。它只更新 `live.json` 内的分析字段和 `analyses.json`，保留榜位、源状态、采集时间、历史和队列。生成文件的提交不触发摘要流程。四小时正常刷新也会再投影一次，不自动发 Discussions/邮件通知。独立的历史日刊发布流程仍可按需使用。

- `docs/data/live.json`：本轮独立来源快照、状态、次级近期历史预览。
- `docs/data/source-history/<source-id>.json`：每个来源持续累积的收录历史。无 48 小时淘汰。
- `data/candidate_queue.json`：48 小时研究候选窗口，与永久历史分开；不把旧综合榜位当成原生观测。
- `data/summaries.json`：唯一中文分析手工/Agent 写入源。
- `docs/data/analyses.json`：分析归档投影。
- `docs/data/forum.json`、`docs/posts/`：既有历史日刊。
- `data/source_history_seed.json`：本次升级时已公开的35条旧快照元数据。防止等待合并期间旧榜换轮导致这些条目丢失；不视为原生榜位，也不会定期改写。
- 老 `data/live_state.json`、`data/preferences.json` 保留，不参与新版榜单。

来源适配器继续保留各源特有的顺序规则；普通 RSS/Atom 使用 feedparser 验证格式、日期和解析错误，GitHub Trending/Transluce 使用 BeautifulSoup 的语义 HTML 节点。没有为 HTTP ETag/304 引入额外持久缓存：当前低频采集保留既有传输方式，避免未经验证的旧数据被当作新观测。

来源失败只暂存该源最多 24 小时的上次成功快照，在主榜上不展示为当前榜单；细榜的已收录历史不删除。正常空列表不填充历史。首次迁移如所有来源失败，不覆盖旧快照。

## 可选摘要接入（尚未连接任何模型）

首页主榜、各来源历史及已分析列表展示中文 `tldr` 与不重复的 `why`（正文页仍展示完整分析与局限）。桌面预览最多5行、移动6行；原文链接仍独立可点击。未核实来源摘录明确标记“来源简介（未核实）”。

摘要编写建议：完整原文已核实的 `tldr` 约100–180中文字、2–4句，说明对象、真实贡献或变更、关键证据或例子（若原文提供）；`why` 给出独立的价值或背景，`caveats` 说明具体证据局限、适用范围或未解决问题。资料极短则如实短写，不机械凑字或虚构证据；仅摘录需标“【简介】”。现有 Agent 手动读原文/填写 `set-summary` 保持兼容。未来可让调用方自行准备原文 HTML/文本（只读、授权、无需登录绕行），再使用如下**本地离线**接口：

```bash
python scripts/brief_cli.py prepare-summary --id "arxiv:..." --article-file article.html --format html > evidence.json
# 或不提供文件：仅导出来源摘录（必须注明不是全文）
python scripts/brief_cli.py prepare-summary --id "arxiv:..."
# 自行审阅分析及证据后导入，不调用模型或自动提交
python scripts/brief_cli.py set-summary --id "arxiv:..." --analysis-json reviewed.json
```

`prepare-summary` 输出原始 URL、链接、可供阅读的文本、来源类型、截断标记与输入文本 SHA-256。HTML 仅提取语义 main/article；没有正文或超限的文件明确拒绝，请提供人工抽取文本。不提供本地原文时仅为来源摘录（没有摘要时拒绝生成输入）。`reviewed.json` 需要 `tldr`、`why`、`caveats`、1–10 条 `evidence_urls`；可携带 `input_sha256`、`input_kind`、`model`，excerpt-only 必须标明“简介”。格式校验不代替事实核查，仍由调用者审核后走已有摘要 PR。不会保存全文、调用 LLM 或发送外部通知。

离线验证：

```bash
python -B -m unittest discover -s tests -v
node --check docs/app.js
node tests/test_frontend.cjs
```

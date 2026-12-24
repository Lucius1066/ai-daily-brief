# AI Daily Brief

前沿 AI / 工程信息的**多榜元聚合早报**仓库，采用 **零构建 GitHub Pages（Docsify）+ 确定性采集脚本 + Agent Skill（适配 OpenAI Dot / 本机 Agent）** 架构。

- **在线阅读（GitHub Pages）**：https://lucius1066.github.io/ai-daily-brief/
- **核心思路**：把榜单采集、跨源归并（按 `arXiv ID` / GitHub 仓库合并多榜条目）与历史去重做成确定性 Python 脚本；把深度阅读原文、交叉核实、筛选与撰写交给 Agent（如 OpenAI Dot 及其子代理）。

## 快慢双轨架构

- **快轨（每 4 小时自动刷新，零 API 成本）**：`.github/workflows/refresh-live.yml` 定时运行 `python scripts/fetch_candidates.py --live`，拉取 7 个前沿信源、执行 `arXiv ID` / `GitHub repo` / 标题相似度三层归并，并追踪生命周期（`NEW` 新上榜、`↑` 排名飙升），更新前端 **「实时」Tab**（`docs/data/live.json`）。
- **慢轨（每日 1–2 次深度精选，由 OpenAI Dot 驱动）**：Dot 按 [`skill/SKILL.md`](./skill/SKILL.md) 拆子代理深挖原文，撰写结构化深度帖写入 `docs/posts/YYYY-MM-DD.md` 并同步 `docs/data/forum.json`。

### 实时中文分析（与每日论坛帖独立）

```bash
# 当前榜单（原用法不变）
python scripts/brief_cli.py top --limit 10 --missing-summary
# 近 24 小时实际出现过的候选，按窗口最高热度排序（也可用 48h）
python scripts/brief_cli.py top --window-hours 24 --limit 15 --missing-summary
python scripts/brief_cli.py set-summary --id "arxiv:..." --tldr "..." --why "..." --caveats "..."
```

- 4h 任务最多保留每轮前 60 个候选的过去 48h 观测（含榜位和热度），实时 Tab 仍展示前 35。首次升级只迁移已有的最后一张快照，不伪造历史。
- 排名涨幅只比较连续两轮最终榜位，不参与热度计算；任何信源异常时不报 NEW/上升，主要榜单全部失效时不替换旧榜。
- Dot 每天由两名子代理分读精选原文、写入中文分析。只提交 `data/summaries.json`，开 PR 等确认；下一次读取合并版本的成功刷新会同步网站与已分析归档。不要手动提交实时榜等生成文件。正在审核的摘要 PR 也应跳过对应 ID。
- 网站「已分析」Tab 保留已审核内容；实时条目收藏和笔记将附带本地快照，滑出榜单后仍能打开（仅当前浏览器）。
- 中文分析的事实来自论文/原始发布及真实讨论；上榜信号只是发现线索，跨榜不等于独立验证。4h 采集不需要 LLM。

## 目录结构

```text
ai-daily-brief/
├── .github/workflows/
│   └── refresh-live.yml      # 每 4 小时免密钥自动更新实时热榜
├── docs/                     # GitHub Pages 站点根目录（简化 Discourse 风格前端）
│   ├── index.html            # 主入口
│   ├── app.css / app.js      # 精简 Discourse 布局（最新/实时/热门/跨榜/板块）
│   ├── data/forum.json       # 深度精选帖子数据（publish_post.py 自动生成）
│   ├── data/live.json        # 每 4 小时实时热榜快照（自动生成）
│   ├── data/analyses.json    # 已核实中文分析归档（自动生成）
│   └── posts/                # 每日早报 Markdown（YYYY-MM-DD.md）
├── scripts/
│   ├── fetch_candidates.py   # 7 源采集 + 三层跨源归并 + 4 小时热度/新晋追踪
│   ├── publish_post.py       # 同步 forum.json、索引与已推送记录
│   └── post_discussion.py    # 可选同步发布到 GitHub Discussions
├── data/
│   ├── seen.json             # 深度早报已推送去重库
│   ├── live_state.json       # 实时榜单生命周期与排名变化状态（自动清理 14 天前记录）
│   ├── candidate_queue.json  # 最近 48h 候选观察（自动生成）
│   └── summaries.json        # 唯一的人工/Agent 中文分析源
└── skill/
    └── SKILL.md              # 提供给 OpenAI Dot / 其他 Agent 的标准执行技能
```

## 快速开始

### 1. 本地试跑采集脚本（Python 3.9+，无需 `pip install`）

```bash
python scripts/fetch_candidates.py --out candidates_latest.json
```

脚本会并行拉取各信源、自动抽取 `arXiv ID` 与 `GitHub owner/repo` 进行跨源归并（多榜同时出现的条目会获得共识加权），并过滤 `data/seen.json` 中已推送过的条目。

### 2. 接入 OpenAI Dot（推荐用法）

1. 在 Dot 中连接本 GitHub 仓库（`Lucius1066/ai-daily-brief`）。
2. 将 [`skill/SKILL.md`](./skill/SKILL.md) 配置为 Dot 的 Skill，并设置每日定时任务（例如北京时间 09:00）。
3. Dot 每次唤醒后按 `SKILL.md` 执行：
   - 拉取并归并今日候选榜单；
   - 按信源拆分 2–3 个子代理（论文组 / 工程社区组 / 实验室公告组）阅读原始链接、核实核心贡献与局限；
   - 精选 3–5 条生成 `docs/posts/YYYY-MM-DD.md`，更新 `docs/_sidebar.md`、`docs/README.md` 和 `data/seen.json` 并提交到仓库；
   - GitHub Pages 自动生效，打开网页即可像博客一样阅读与检索历史早报。

## 后续二次开发方向

- 在 `scripts/fetch_candidates.py` 中增删信源或调整跨榜权重算法；
- 接入本地 `FastMCP` Server，直接读取本仓库 `docs/posts/` 与 `data/seen.json`，供本机 AI 客户端随时追问与深挖；
- 如未来需要脱离 Dot 改用自选模型 API，只需在 `.github/workflows/` 补一条定时脚本，所有数据结构与博客站点均可直接复用。

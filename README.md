# AI Daily Brief

前沿 AI / 工程信息的**多榜元聚合早报**仓库，采用 **零构建 GitHub Pages（Docsify）+ 确定性采集脚本 + Agent Skill（适配 OpenAI Dot / 本机 Agent）** 架构。

- **在线阅读（GitHub Pages）**：https://lucius1066.github.io/ai-daily-brief/
- **核心思路**：把榜单采集、跨源归并（按 `arXiv ID` / GitHub 仓库合并多榜条目）与历史去重做成确定性 Python 脚本；把深度阅读原文、交叉核实、筛选与撰写交给 Agent（如 OpenAI Dot 及其子代理）。

## 目录结构

```text
ai-daily-brief/
├── docs/                     # GitHub Pages 站点根目录（零构建，直接渲染 Markdown）
│   ├── index.html            # Docsify 入口（含侧边栏与全文搜索）
│   ├── README.md             # 首页与最新一期索引
│   ├── _sidebar.md           # 历史归档导航
│   └── posts/                # 每日早报 Markdown（YYYY-MM-DD.md）
├── scripts/
│   ├── fetch_candidates.py   # 多源采集 + 跨榜归并加权 + 历史去重（纯标准库，零依赖）
│   └── publish_post.py       # 写入早报后自动更新索引、侧边栏与已推送记录
├── data/
│   └── seen.json             # 已推送条目记录（避免跨天重复）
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

"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync("docs/app.js", "utf8");
const storage = new Map();
const elements = new Map();
const elem = () => ({innerHTML: "", querySelectorAll: () => [], classList: {toggle(){}, remove(){}}});
const document = {
  getElementById(id) { if (!elements.has(id)) elements.set(id, elem()); return elements.get(id); },
  querySelectorAll: () => [],
};
const src = (id, group, label) => ({id, group, label, url: "https://example.test/", abbr: label, color: "#0088cc", order: "Native"});
const native = (id, title, rank) => ({id, title, rank, published_at: "2026-12-24", observed_at: "2026-12-24T11:00:00Z",
  url: "https://example.test/" + id, discussion_url: "", summary: "", signal: "42 points"});
const hn = src("hackernews", "primary", "Hacker News");
const ax = src("alphaxiv", "primary", "alphaXiv");
const hf = {...src("huggingface", "primary", "Hugging Face"), order: "Daily Papers 当日原生热榜"};
const lw = src("lesswrong", "safety", "LessWrong");
const oldHistory = {
  source: hn,
  items: Array.from({length: 26}, (_, i) => ({...native("old" + i, "Historical " + i, null),
    published_at: i === 25 ? "" : "2026-12-01", first_collected_at: "2026-11-01T10:00:00Z",
    last_observed_at: "2026-12-01T12:00:00Z", legacy: i === 0})),
};
const global = {
  document,
  location: {hash: "#/"},
  localStorage: {getItem: (key) => storage.get(key), setItem: (k,v) => storage.set(k,v)},
  fetch: async (url) => ({
    ok: url.includes("hackernews.json"),
    json: async () => oldHistory,
  }),
};
vm.createContext(global);
vm.runInContext(source.replace("  boot();", "  globalThis.test = {state, render, renderList, renderSidebar, renderSourceBoards, formatFullTime, formatCompactDateTime, sourceHistoryHtml, renderSourceEntry, renderLiveDetail, allLiveItems, sourcePostHtml, previewText, summaryListExcerpt};"), global);
const {state, render, renderList, renderSidebar, renderSourceBoards, formatFullTime, formatCompactDateTime, sourceHistoryHtml, renderSourceEntry, renderLiveDetail, allLiveItems, sourcePostHtml, previewText, summaryListExcerpt} = global.test;
state.data = {topics: [], categories: [{id: "consensus", name: "旧跨榜共识", color: "#000"}], issues: [{date: "2026-12-24"}]};
const shared = {...native("shared", "Canonical paper", 1), sources:[hn,ax], zh_summary:{tldr:"已核实"}};
state.live = {
  generated_at:"2026-12-24T11:00:00Z",
  items:[shared, {...native("one", "HN first", 1), sources:[hn]}],
  boards:[
    {...hn,state:"fresh",items:[native("one","HN first",1),native("shared","HN paper",2)]},
    {...ax,state:"fresh",items:[native("shared","AX paper",1)]},
    {...hf,state:"stale",items:[native("old","Stale HF must not show",1)],error:"offline"},
    {...lw,state:"fresh",items:[],preview_items: [native("lw-old","LW recent archive",1)]},
    {...src("localllama","models","LocalLLaMA"),state:"disabled",items:[],error:"RSS stopped"},
  ],
};
state.analyses = [
  {...native("archived","Archived paper",null),sources:[ax],zh_summary:{tldr:"有中文"}},
  {...shared,zh_summary:{tldr:"新的共同摘要",why:"值得关注的事实",caveats:"需独立复现",updated_at:"2026-12-24T12:00:00Z"}},
];
// The live snapshot may lag approved analysis; canonical summary must still appear.
state.live.items[0].zh_summary = null;
const view = () => document.getElementById("main-outlet").innerHTML;

async function main() {
  assert.equal(state.sort, "live");
  renderList();
  assert.ok(view().indexOf("Hacker News") < view().indexOf("alphaXiv"));
  assert.ok(view().indexOf("HN first") < view().indexOf("HN paper"));
  assert.match(view(), /HN paper/);
  assert.match(view(), /AX paper/); // same canonical item shown in both boards
  assert.doesNotMatch(view(), /Stale HF must not show/);
  assert.match(view(), /旧数据/);
  assert.match(view(), /LW recent archive/);
  assert.match(view(), /RSS stopped/);
  assert.match(view(), /#\/source\/hackernews/);
  assert.match(view(), /#\/entry\/hackernews\/shared/);
  assert.doesNotMatch(view(), /热度指数|综合热度|↑30/);
  assert.doesNotMatch(view(), /data-sort="categories"/);

  assert.match(view(), /<table class="topic-list source-topic-table" aria-label="Hacker News 帖子列表">/);
  assert.match(view(), /<th scope="col">帖子<\/th>/);
  assert.equal((view().match(/新的共同摘要/g) || []).length, 2); // once per source occurrence
  assert.equal((view().match(/值得关注的事实/g) || []).length, 2);
  assert.doesNotMatch(view(), /需独立复现/); // caveats stay in full analysis
  assert.match(view(), /中文摘要待补/);
  assert.doesNotMatch(view(), /<details|<summary|post-disclosure|为什么值得关注|关键事实与局限/);

  const analyzed = sourcePostHtml(hn, {...native("sample", "Clickable title", 1), discussion_url:"https://example.test/discussion"}, {
    zh_summary:{tldr:"**完整摘要** [来源](https://example.test/source)", why:"完整摘要 来源", caveats:"不能复现"}, summary:"raw not preferred"
  }, "primary");
  assert.match(analyzed, /<tr class="topic-list-item source-topic-row primary-list-row">/);
  assert.match(analyzed, /<a class="topic-title source-topic-title [^"]*" href="#\/entry\/hackernews\/sample">Clickable title<\/a>/);
  assert.match(analyzed, /badge-category" href="#\/source\/hackernews"/);
  assert.match(analyzed, /title="42 points"/);
  assert.match(analyzed, /原始发布时间 2026-12-24/);
  assert.match(analyzed, /完整摘要 来源/);
  assert.doesNotMatch(analyzed, /不能复现|raw not preferred|<details|<summary|post-disclosure/);
  assert.equal((analyzed.match(/完整摘要 来源/g) || []).length,1);
  assert.match(analyzed, /href="https:\/\/example.test\/sample" target="_blank" rel="noopener">原文/);
  for (const kind of ["primary", "secondary", "history"]) {
    const rich = sourcePostHtml(hn, native("rich", "Longer excerpt", 1), {
      zh_summary:{tldr:"团队发布了新工具。核心结果是20%。",
        why:"核心结果是20%。 这个结果有助于缩短迭代周期。 原文：https://example.test/long-ref",
        caveats:"仍需独立复核。"}
    }, kind);
    const excerpt = rich.match(/<p class="topic-excerpt[^"]*">([\s\S]*?)<\/p>/)[1];
    assert.match(excerpt, /团队发布了新工具。核心结果是20%。/);
    assert.match(excerpt, /这个结果有助于缩短迭代周期。/);
    assert.equal((excerpt.match(/核心结果是20%/g)||[]).length,1);
    assert.doesNotMatch(excerpt, /https?:\/\/|仍需独立复核|原文：/);
  }
  const partial = sourcePostHtml(hn,native("partial","Only supplied excerpt",1), {
    zh_summary:{tldr:"[简介] 这是根据来源摘录得到的信息。",why:"可以关注这一研究方向。",caveats:"未核实原文"}
  },"primary");
  assert.match(partial, /source-zh">中文简介<\/span>/);
  assert.match(partial, /来源简介（未核实）/);
  assert.match(partial, /这是根据来源摘录得到的信息。/);
  assert.doesNotMatch(partial, /\[简介\]|source-zh">中文摘要/);
  const metadataPartial = sourcePostHtml(hn,native("partial2","Marked in metadata",1),{
    zh_summary:{tldr:"来自有限摘录的简介",why:"一个来源提到的新方向",input_kind:"source_excerpt"}
  },"history");
  assert.match(metadataPartial,/来源简介（未核实）/);
  const visible = summaryListExcerpt({tldr:"1.5倍加速。",why:"15倍不是相同测量。",caveats:"有待复核"});
  assert.match(visible.text,/1\.5倍加速/);
  assert.match(visible.text,/15倍不是相同测量/);
  const raw = sourcePostHtml(ax, {...native("raw","Source title",2),summary:"Actual source abstract"}, {}, "secondary");
  assert.match(raw, /来源简介（未核实）/);
  assert.match(raw, /Actual source abstract/);
  const empty = sourcePostHtml(hn, {...native("missing","No abstract",3),signal:"",published_at:""}, {}, "primary");
  assert.match(empty, /中文摘要待补/);
  assert.doesNotMatch(empty, /来源简介（未核实）/);
  assert.match(empty, /title="来源未提供热度"/);
  assert.match(empty, /title="来源未提供发布时间"/);
  const escaped = sourcePostHtml(hn, {...native("escape","<script>","1"),summary:"<script>alert(1)</script>",url:"javascript:alert(1)"}, {}, "primary");
  assert.doesNotMatch(escaped, /<script>|href="javascript:/);
  assert.match(escaped, /&lt;script&gt;/);
  const fresherRow = sourcePostHtml(ax, {...native("fresher","Fresher history",2),zh_summary:{tldr:"更新摘要",updated_at:"2026-12-24T12:00:00Z"}}, {zh_summary:{tldr:"过时摘要",updated_at:"2026-12-24T11:00:00Z"}}, "history");
  assert.match(fresherRow,/更新摘要/);
  assert.doesNotMatch(fresherRow,/过时摘要/);

  // The actual title link goes to the established source detail route,
  // with complete analysis, source links, bookmark, no inline accordion.
  const titleRoute = analyzed.match(/class="topic-title source-topic-title [^"]*" href="([^"]+)"/)[1];
  state.live.items.push({...native("sample","Clickable title",1),sources:[hn],zh_summary:{tldr:"**完整摘要** [来源](https://example.test/source)",why:"完整摘要 来源",caveats:"不能复现"}});
  global.location.hash = titleRoute;
  await renderSourceEntry("hackernews", "sample", titleRoute);
  assert.match(view(), /<h1>Clickable title<\/h1>/);
  assert.match(view(), /<strong>完整摘要<\/strong>/);
  assert.match(view(), /关键事实与局限/);
  assert.match(view(), /不能复现/);
  assert.doesNotMatch(view(), /为什么值得关注/); // duplicate body suppressed
  assert.match(view(), /id="bm-btn"/);
  assert.match(view(), /直达原文/);
  state.live.items.pop();
  global.location.hash="#/";
  renderList();

  // Desktop columns and mobile wrapping/metadata are explicit CSS contracts;
  // no details/disclosure selectors or card layout.
  const css = fs.readFileSync("docs/app.css", "utf8");
  assert.match(css,/\.source-topic-table [^{]*\.source-topic-signal[^}]*text-align:\s*center/);
  assert.match(css,/\.source-topic-title:focus-visible/);
  assert.match(css,/\.source-topic-table \.topic-excerpt[^}]*-webkit-line-clamp:\s*5/);
  assert.doesNotMatch(css,/\.post-disclosure/);
  const mobile = css.slice(css.lastIndexOf("@media (max-width: 700px)"));
  assert.match(mobile,/grid-template-areas: "topic topic" "signal date"/);
  assert.match(mobile,/\.source-topic-title[^}]*white-space:\s*normal/);
  assert.match(mobile,/\.source-topic-table \.source-topic-main[^}]*grid-area:\s*topic/);
  assert.match(mobile,/\.source-topic-table \.topic-excerpt[^}]*-webkit-line-clamp:\s*6/);

  assert.match(view(), /primary-list-row/);
  assert.equal((view().match(/class="primary-source-list"/g) || []).length, 3);
  assert.doesNotMatch(view(), /class="source-board primary-board"/);
  assert.match(view(), /2026-12-24 19:00（北京时间）/);
  assert.equal(formatFullTime("2026-12-24T11:14:00Z"), "2026-12-24 19:14（北京时间）");
  assert.equal(formatFullTime("2026-12-24T16:30:00Z"), "2026-12-25 00:30（北京时间）");
  assert.equal(formatFullTime("2026-12-24T11:14:00"), "2026-12-24 19:14（北京时间）");
  assert.equal(formatFullTime("2026-12-24"), "2026-12-24");
  assert.equal(formatCompactDateTime("2020-01-01T20:00:00Z"), "1月2日");

  // Navigation is flat by actual source, not the historical editorial categories.
  renderSidebar();
  const sidebar = () => document.getElementById("sidebar-sources").innerHTML;
  const dailySidebar = () => document.getElementById("sidebar-daily-section");
  assert.match(sidebar(), /#\/source\/hackernews/);
  assert.match(sidebar(), /#\/source\/alphaxiv/);
  assert.match(sidebar(), /#\/source\/huggingface/);
  assert.match(sidebar(), /#\/source\/lesswrong/);
  assert.doesNotMatch(sidebar(), /旧跨榜共识/);
  assert.equal(dailySidebar().hidden, true);
  state.sort = "latest";
  renderSidebar();
  assert.equal(dailySidebar().hidden, false);
  global.location.hash = "#/source/lesswrong";
  renderSidebar();
  assert.equal(dailySidebar().hidden, true);
  assert.match(sidebar(), /href="#\/source\/lesswrong" aria-current="page"/);
  render(); // Enter a source from the historical view; its Back leads to the live source overview.
  assert.equal(state.sort, "live");
  assert.equal(state.nav, "all");
  global.location.hash = "#/";
  state.sort = "live";

  // Old HF submissions snapshot cannot masquerade as the daily hot page.
  const saved = state.live.boards[2];
  state.live.boards[2] = {...saved, state: "fresh", order: "Daily Papers 原始顺序",
    items:[native("oldhf", "Old wrong HF order", 1)]};
  renderList();
  assert.doesNotMatch(view(), /Old wrong HF order/);
  assert.match(view(), /等待日榜刷新/);
  state.live.boards[2] = {...saved, state: "fresh", items:[native("newhf", "Native HF paper", 1)]};
  renderList();
  assert.match(view(), /Native HF paper/);
  state.live.boards[2] = saved;

  state.sort="archive";
  renderList();
  assert.match(view(), /Archived paper/);
  assert.match(view(), /有中文/);
  assert.doesNotMatch(view(), /Stale HF must not show/);
  renderLiveDetail("archived");
  assert.match(view(), /历史条目/);
  assert.match(view(), /有中文/);

  const first = sourceHistoryHtml(oldHistory, 1);
  const second = sourceHistoryHtml(oldHistory, 2);
  assert.match(first, /共 26 条收录记录/);
  assert.match(first, /Historical 0/);
  assert.match(first, /旧快照迁入/);
  assert.doesNotMatch(first, /Historical 25/);
  assert.match(first, /下一页/);
  assert.equal((first.match(/<tr class="topic-list-item source-topic-row source-history-row">/g)||[]).length, 25);
  assert.match(first, /中文摘要待补/);
  assert.match(second, /Historical 25/);
  assert.match(second, /首次收录/);
  assert.doesNotMatch(second, /Historical 0/);
  assert.match(second, /上一页/);

  global.location.hash="#/entry/hackernews/old25";
  await renderSourceEntry("hackernews", "old25", global.location.hash);
  assert.match(view(), /Historical 25/);
  assert.match(view(), /首次收录/);
  assert.match(view(), /返回来源历史/);
  document.getElementById("bm-btn").onclick();
  assert.match(storage.get("adb_saved_live"), /Historical 25/);
  state.historyRecord = null;
  state.nav="bookmarks";
  state.sort="latest";
  renderList();
  assert.match(view(), /Historical 25/);
  assert.match(view(), /#\/live\/old25/);
  renderLiveDetail("old25");
  assert.match(view(), /Historical 25/);
  assert.ok(allLiveItems().some((r) => r.id === "old25"));

  const actualLive = JSON.parse(fs.readFileSync("docs/data/live.json", "utf8"));
  const cache = JSON.parse(fs.readFileSync("data/summaries.json", "utf8")).summaries || {};
  state.live = actualLive;
  state.analyses = actualLive.items.filter((r) => cache[r.id]).map((r) => ({...r, zh_summary:cache[r.id]}));
  state.historyRecord = null;
  state.sort = "live";
  state.nav = "all";
  renderList();
  let actualCount = 0, actualSummarized = 0, actualExpanded = 0;
  for (const board of actualLive.boards.filter((b) => b.group === "primary" && b.state === "fresh")) {
    if (board.id === "huggingface" && board.order === "Daily Papers 原始顺序") continue;
    for (const row of board.items.slice(0,5)) {
      actualCount++;
      const item = allLiveItems().find((it) => it.id === row.id);
      const rendered = sourcePostHtml(board, row, item, "primary");
      assert.ok(view().includes(rendered)); // rendered in the actual user homepage entry point
      if (cache[row.id]?.tldr) {
        actualSummarized++;
        const combined = summaryListExcerpt(cache[row.id]);
        assert.ok(rendered.includes(combined.text.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;")));
        if (combined.text.length > combined.tldr.length) actualExpanded++;
        if (combined.partial) assert.match(rendered,/来源简介（未核实）/);
      }
    }
  }
  console.log("Current snapshot: " + actualCount + " main-board rows, " + actualSummarized + " summaries from cache projected in memory, " + actualExpanded + " expanded with distinct significance");
  if (actualSummarized >= 2) assert.ok(actualExpanded > 0);
  // Every existing canonical summary remains readable and excerpt-only articles
  // retain the provenance label. No model or generated-content write required.
  let allAnalyzed = 0, allExpanded = 0, allPartial = 0, totalTldr = 0, totalExcerpt = 0;
  for (const [id, analysis] of Object.entries(cache)) {
    const combined = summaryListExcerpt(typeof analysis === "string" ? {tldr:analysis} : analysis);
    if (!combined.tldr) continue;
    allAnalyzed++;
    totalTldr += combined.tldr.length;
    totalExcerpt += combined.text.length;
    if (combined.text.length > combined.tldr.length) allExpanded++;
    if (combined.partial) allPartial++;
    assert.doesNotMatch(combined.text,/https?:\/\/|www\./);
  }
  console.log("Archive: " + allAnalyzed + " summaries, " + allExpanded + " expanded, " + allPartial + " labeled source introductions. Average excerpt chars: " + Math.round(totalTldr/Math.max(1,allAnalyzed)) + " → " + Math.round(totalExcerpt/Math.max(1,allAnalyzed)));

  state.live = {items:[shared]};
  state.sort="live";
  assert.match(renderSourceBoards(), /等待新版来源榜首次成功刷新/);
  console.log("Frontend topic list + excerpts, native rank/metadata, title links, mobile CSS, history pagination, archive and bookmarks passed");
}
main().catch((error) => { console.error(error); process.exitCode = 1; });

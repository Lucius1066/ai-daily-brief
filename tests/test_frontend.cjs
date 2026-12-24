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
vm.runInContext(source.replace("  boot();", "  globalThis.test = {state, render, renderList, renderSidebar, renderSourceBoards, formatFullTime, formatCompactDateTime, sourceHistoryHtml, renderSourceEntry, renderLiveDetail, allLiveItems, sourcePostHtml, previewText};"), global);
const {state, render, renderList, renderSidebar, renderSourceBoards, formatFullTime, formatCompactDateTime, sourceHistoryHtml, renderSourceEntry, renderLiveDetail, allLiveItems, sourcePostHtml, previewText} = global.test;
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

  assert.match(view(), /<details class="post-disclosure post-disclosure-primary">/);
  assert.equal((view().match(/新的共同摘要/g) || []).length, 2); // once per source occurrence, not duplicated within a post
  assert.match(view(), /中文摘要待补/);
  assert.match(view(), /为什么值得关注/);
  assert.match(view(), /关键事实与局限/);

  const analyzed = sourcePostHtml(hn, {...native("sample", "Clickable title", 1), discussion_url:"https://example.test/discussion"}, {
    zh_summary:{tldr:"**完整摘要** [来源](https://example.test/source)", why:"完整摘要 来源", caveats:"不能复现"}, summary:"raw not preferred"
  }, "primary");
  const closed = analyzed.match(/<summary[^>]*>([\s\S]*?)<\/summary>/)[1];
  assert.match(closed, /完整摘要 来源/);
  assert.doesNotMatch(closed, /<a\b|不能复现|raw not preferred/); // native summary has no nested links
  assert.equal((analyzed.match(/完整摘要 来源/g) || []).length,1); // tldr not repeated after opening
  assert.match(analyzed, /关键事实与局限/);
  assert.match(analyzed, /不能复现/);
  assert.match(analyzed, /阅读原文/);
  assert.match(analyzed, /来源讨论/);
  assert.match(analyzed, /完整帖子 \/ 收藏/);
  assert.doesNotMatch(analyzed, /<details[^>]*\sopen(?:=|\s|>)/);
  const raw = sourcePostHtml(ax, {...native("raw","Source title",2),summary:"Actual source abstract"}, {}, "secondary");
  assert.match(raw, /来源简介（未核实）/);
  assert.match(raw, /Actual source abstract/);
  const empty = sourcePostHtml(hn, native("missing","No abstract",3), {}, "primary");
  assert.match(empty, /中文摘要待补/);
  assert.doesNotMatch(empty, /来源简介（未核实）/);
  const escaped = sourcePostHtml(hn, {...native("escape","<script>","1"),summary:"<script>alert(1)</script>"}, {}, "primary");
  assert.doesNotMatch(escaped, /<script>/);
  assert.match(escaped, /&lt;script&gt;/);

  // Mobile CSS contract: title wraps, native disclosure grid has all expected
  // areas, and opening removes the summary clamp. These checks don't pretend
  // to be a real-browser pixel test.
  const css = fs.readFileSync("docs/app.css", "utf8");
  assert.match(css,/\.post-disclosure-summary:focus-visible/);
  assert.match(css,/\.post-disclosure\[open\] \.post-disclosure-preview[^}]*-webkit-line-clamp:\s*unset/);
  const mobile = css.slice(css.lastIndexOf("@media (max-width: 700px)"));
  assert.match(mobile,/grid-template-areas: "rank content toggle" "\. signal time"/);
  assert.match(mobile,/\.post-disclosure-title[^}]*white-space:\s*normal/);
  assert.match(mobile,/\.post-disclosure-content[^}]*grid-area:\s*content/);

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
  assert.equal((first.match(/<details class="post-disclosure post-disclosure-history">/g)||[]).length, 25);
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
  let actualCount = 0, actualSummarized = 0;
  for (const board of actualLive.boards.filter((b) => b.group === "primary" && b.state === "fresh")) {
    if (board.id === "huggingface" && board.order === "Daily Papers 原始顺序") continue;
    for (const row of board.items.slice(0,5)) {
      actualCount++;
      const item = allLiveItems().find((it) => it.id === row.id);
      const rendered = sourcePostHtml(board, row, item, "primary");
      assert.ok(view().includes(rendered)); // rendered in the actual user homepage entry point
      if (cache[row.id]?.tldr) {
        actualSummarized++;
        assert.ok(rendered.includes(previewText(cache[row.id].tldr).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;")));
      }
    }
  }
  console.log("Current snapshot: " + actualCount + " main-board rows, " + actualSummarized + " summaries from cache projected in memory");

  state.live = {items:[shared]};
  state.sort="live";
  assert.match(renderSourceBoards(), /等待新版来源榜首次成功刷新/);
  console.log("Frontend primary native order, secondary preview, source history pagination, direct deep links, archive and bookmarks passed");
}
main().catch((error) => { console.error(error); process.exitCode = 1; });

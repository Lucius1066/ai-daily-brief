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
const hf = src("huggingface", "primary", "Hugging Face");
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
vm.runInContext(source.replace("  boot();", "  globalThis.test = {state, renderList, renderSourceBoards, sourceHistoryHtml, renderSourceEntry, renderLiveDetail, allLiveItems};"), global);
const {state, renderList, renderSourceBoards, sourceHistoryHtml, renderSourceEntry, renderLiveDetail, allLiveItems} = global.test;
state.data = {topics: [], categories: [], issues: []};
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
state.analyses = [{...native("archived","Archived paper",null),sources:[ax],zh_summary:{tldr:"有中文"}}];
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

  state.live = {items:[shared]};
  state.sort="live";
  assert.match(renderSourceBoards(), /等待新版来源榜首次成功刷新/);
  console.log("Frontend primary native order, secondary preview, source history pagination, direct deep links, archive and bookmarks passed");
}
main().catch((error) => { console.error(error); process.exitCode = 1; });

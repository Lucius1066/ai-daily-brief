"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

// Test rendering and local bookmark persistence with a small in-memory DOM.
// The app code is unchanged; intercept only boot() to supply fixture state.
const source = fs.readFileSync("docs/app.js", "utf8");
const storage = new Map();
const elements = new Map();
const element = () => ({
  innerHTML: "",
  querySelectorAll: () => [],
  classList: { toggle() {}, remove() {} },
});
const document = {
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, element());
    return elements.get(id);
  },
  querySelectorAll: () => [],
};
const global = {
  document,
  localStorage: {
    getItem: (k) => storage.get(k),
    setItem: (k, v) => storage.set(k, v),
  },
};
vm.createContext(global);
vm.runInContext(source.replace("  boot();", "  globalThis.test = {state, renderList, renderLiveDetail, allLiveItems, rememberLiveItem};"), global);
const { state, renderList, renderLiveDetail, allLiveItems } = global.test;
state.data = {
  topics: [],
  categories: [],
  issues: [],
};
const fixture = (id, zh = null) => ({
  id, title: id, sources: [], source_count: 1,
  heat_index: 50, summary: "original text", url: "https://example.test/",
  rank_delta: 30, status: "rising", zh_summary: zh,
});
state.live = {items: [fixture("Current live")]};
state.analyses = [fixture("Archived paper", {tldr: "已核实", why: "", caveats: "局限"})];
const view = () => document.getElementById("main-outlet").innerHTML;

state.sort = "live";
renderList();
assert.match(view(), /Current live/);
assert.doesNotMatch(view(), /Archived paper/);
assert.match(view(), /↑30/);
state.sort = "archive";
renderList();
assert.match(view(), /Archived paper/);
assert.doesNotMatch(view(), /Current live/);
assert.doesNotMatch(view(), /↑30/);
renderLiveDetail("Archived paper");
assert.match(view(), /历史条目（非实时排名）/);
assert.match(view(), /已核实/);

// A local bookmark persists when the unsummarized article leaves the live board.
renderLiveDetail("Current live");
document.getElementById("bm-btn").onclick();
assert.match(storage.get("adb_saved_live"), /Current live/);
state.live.items = [];
assert.ok(allLiveItems().some((it) => it.id === "Current live"));
state.sort = "latest";
state.nav = "bookmarks";
renderList();
assert.match(view(), /#\/live\/Current%20live/);
renderLiveDetail("Current live");
assert.match(view(), /Current live/);
assert.doesNotMatch(view(), /已滑出最新榜单/);
document.getElementById("bm-btn").onclick();
assert.ok(!allLiveItems().some((it) => it.id === "Current live"));
console.log("Frontend live, archive, and local bookmark regression checks passed");


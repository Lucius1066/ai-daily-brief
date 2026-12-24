(function () {
  const state = {
    data: null,
    live: null,
    analyses: [],
    historyRecord: null,
    historyBack: "",
    savedLive: loadJSON("adb_saved_live", {}),
    nav: "all",
    category: "",
    source: "",
    date: "",
    sort: "live",
    search: "",
    bookmarks: loadJSON("adb_bookmarks", []),
    notes: loadJSON("adb_notes", {}),
    visited: loadJSON("adb_visited", []),
  };

  function loadJSON(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch {
      return fallback;
    }
  }

  function saveJSON(key, val) {
    try {
      localStorage.setItem(key, JSON.stringify(val));
    } catch {}
  }

  function esc(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderInline(str) {
    return esc(str)
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  }

  function shortDate(isoDate) {
    const m = String(isoDate || "").match(/^\d{4}-(\d{2})-(\d{2})$/);
    return m ? `${Number(m[1])}月${Number(m[2])}日` : isoDate;
  }

  function formatRelativeTime(isoStr) {
    if (!isoStr) return "";
    const t = Date.parse(sourceInstant(isoStr));
    if (Number.isNaN(t)) return "";
    const diffMin = Math.max(0, Math.round((Date.now() - t) / 60000));
    if (diffMin < 15) return "刚刚";
    if (diffMin < 60) return `${diffMin}分钟前`;
    const diffHr = Math.round(diffMin / 60);
    if (diffHr < 24) return `${diffHr}小时前`;
    return `${Math.round(diffHr / 24)}天前`;
  }

  const BEIJING_TZ = "Asia/Shanghai";
  const beijingDateTime = new Intl.DateTimeFormat("en", {
    timeZone: BEIJING_TZ, year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });

  function timeParts(isoStr) {
    const utc = sourceInstant(isoStr);
    const d = new Date(utc);
    if (Number.isNaN(d.getTime())) return null;
    return Object.fromEntries(beijingDateTime.formatToParts(d).map(({type, value}) => [type, value]));
  }

  function sourceInstant(isoStr) {
    const raw = String(isoStr);
    // Source times without an offset use UTC in the collector, not the browser's zone.
    return /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(raw)
      ? raw.replace(" ", "T") + "Z" : raw;
  }

  function formatFullTime(isoStr) {
    if (!isoStr) return "-";
    // Preserve dates that have no time information; don't invent midnight.
    if (/^\d{4}-\d{2}-\d{2}$/.test(isoStr)) return isoStr;
    const p = timeParts(isoStr);
    return p ? p.year + "-" + p.month + "-" + p.day + " " + p.hour + ":" + p.minute + "（北京时间）" : isoStr;
  }

  function formatCompactDateTime(isoStr) {
    if (!isoStr) return "-";
    const m = String(isoStr).match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (m) return Number(m[2]) + "月" + Number(m[3]) + "日";
    const t = Date.parse(sourceInstant(isoStr));
    if (Number.isNaN(t)) return isoStr;
    const diffHr = (Date.now() - t) / 3600000;
    if (diffHr >= 0 && diffHr < 1) return "刚刚";
    if (diffHr >= 1 && diffHr < 24) return Math.round(diffHr) + "小时前";
    const p = timeParts(isoStr);
    return p ? Number(p.month) + "月" + Number(p.day) + "日" : isoStr;
  }

  function domainFromUrl(url) {
    try {
      return new URL(url).hostname.replace(/^www\./, "");
    } catch {
      return "";
    }
  }

  function oneboxBadgeForDomain(domain) {
    const d = (domain || "").toLowerCase();
    if (d.includes("arxiv.org")) return { abbr: "arX", color: "#b31b1b" };
    if (d.includes("alphaxiv.org")) return { abbr: "αX", color: "#6366f1" };
    if (d.includes("huggingface.co")) return { abbr: "HF", color: "#eab308" };
    if (d.includes("github.com")) return { abbr: "GH", color: "#24292f" };
    if (d.includes("ycombinator.com")) return { abbr: "HN", color: "#ff6600" };
    if (d.includes("openai.com")) return { abbr: "OA", color: "#10a37f" };
    if (d.includes("deepmind.google")) return { abbr: "DM", color: "#4285f4" };
    if (d.includes("anthropic.com")) return { abbr: "AN", color: "#d97757" };
    return { abbr: (d[0] || "W").toUpperCase(), color: "#64748b" };
  }

  function renderOneboxCard({ url, title, description = "", meta = "", domain = "" }) {
    const dom = domain || domainFromUrl(url);
    const badge = oneboxBadgeForDomain(dom);
    return `
      <aside class="onebox">
        <header class="source">
          <span class="onebox-site-icon" style="background:${esc(badge.color)}">${esc(badge.abbr)}</span>
          <a href="${esc(url)}" target="_blank" rel="noopener">${esc(dom || url)}</a>
        </header>
        <article class="onebox-body">
          <h3><a href="${esc(url)}" target="_blank" rel="noopener">${esc(title || dom || url)}</a></h3>
          ${description ? `<p>${esc(description)}</p>` : ""}
          ${meta ? `<div class="onebox-meta">${esc(meta)}</div>` : ""}
        </article>
      </aside>`;
  }

  function getCategoryMap() {
    const map = {};
    for (const c of state.data.categories) map[c.id] = c;
    return map;
  }

  function analysisFor(item) {
    const value = item && item.zh_summary;
    const zh = typeof value === "string" ? {tldr: value} : value;
    return zh && ["tldr", "why", "caveats"].some((key) => typeof zh[key] === "string" && zh[key].trim()) ? zh : null;
  }

  function newestAnalysis(previous, current) {
    if (!previous) return current;
    if (!current) return previous;
    const a = Date.parse(previous.updated_at || "");
    const b = Date.parse(current.updated_at || "");
    return Number.isFinite(a) && (!Number.isFinite(b) || a > b) ? previous : current;
  }

  function allLiveItems() {
    const items = new Map();
    const add = (it) => {
      const previous = items.get(it.id);
      // Current metadata wins, but an older/unfilled live snapshot must not
      // hide a canonical analysis that already exists in the archive.
      items.set(it.id, {...previous, ...it, zh_summary: newestAnalysis(analysisFor(previous), analysisFor(it))});
    };
    for (const it of Object.values(state.savedLive)) add(it);
    if (state.historyRecord) add(state.historyRecord);
    for (const it of state.analyses) add(it);
    for (const it of (state.live && state.live.items) || []) add(it);
    return [...items.values()];
  }

  function rememberLiveItem(item) {
    if (state.bookmarks.includes(item.id) || (state.notes[item.id] || []).length) {
      state.savedLive[item.id] = item;
    } else {
      delete state.savedLive[item.id];
    }
    saveJSON("adb_saved_live", state.savedLive);
  }

  function toggleBookmark(topicId) {
    const idx = state.bookmarks.indexOf(topicId);
    if (idx >= 0) state.bookmarks.splice(idx, 1);
    else state.bookmarks.push(topicId);
    saveJSON("adb_bookmarks", state.bookmarks);
  }

  function markVisited(topicId) {
    if (!state.visited.includes(topicId)) {
      state.visited.push(topicId);
      saveJSON("adb_visited", state.visited);
    }
  }

  function initTheme() {
    const saved = localStorage.getItem("adb_theme");
    const theme = saved || "light";
    document.documentElement.setAttribute("data-theme", theme);
    document.getElementById("theme-toggle").addEventListener("click", () => {
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      localStorage.setItem("adb_theme", next);
    });
  }

  function initHeaderControls() {
    const homeLink = document.querySelector(".site-title");
    if (homeLink) homeLink.addEventListener("click", (e) => {
      e.preventDefault();
      state.sort = "live"; state.nav = "all"; state.category = ""; state.date = ""; state.source = "";
      goHome();
    });
    const layout = document.getElementById("d-layout");
    document.getElementById("sidebar-toggle").addEventListener("click", () => {
      if (window.innerWidth <= 980) {
        layout.classList.toggle("sidebar-open");
      } else {
        layout.classList.toggle("sidebar-collapsed");
      }
    });

    const searchWrap = document.getElementById("search-wrap");
    const searchInput = document.getElementById("search-input");
    document.getElementById("search-toggle").addEventListener("click", () => {
      searchWrap.classList.toggle("open");
      if (searchWrap.classList.contains("open")) searchInput.focus();
    });

    searchInput.addEventListener("input", (e) => {
      state.search = e.target.value;
      if (location.hash.startsWith("#/source/")) render();
      else if (location.hash.startsWith("#/topic/") || location.hash.startsWith("#/live/") || location.hash.startsWith("#/entry/")) location.hash = "#/";
      else renderList();
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && document.activeElement !== searchInput && document.activeElement.tagName !== "TEXTAREA") {
        e.preventDefault();
        searchWrap.classList.add("open");
        searchInput.focus();
      }
      if (e.key === "Escape" && searchWrap.classList.contains("open") && !searchInput.value) {
        searchWrap.classList.remove("open");
      }
    });
  }

  function renderSidebar() {
    const hash = location.hash || "#/";
    const sourceRoute = hash.match(/^#\/(?:source|entry)\/([a-z_]+)/);
    const isDailyTopic = hash.startsWith("#/topic/");
    const isDaily = isDailyTopic || (!sourceRoute && hash === "#/" && state.nav === "all" && (state.sort === "latest" || state.sort === "categories"));
    const sourceEl = document.getElementById("sidebar-sources");
    const boards = (state.live && state.live.boards) || [];
    const activeSource = sourceRoute && sourceRoute[1];
    sourceEl.innerHTML = boards.map((board, i) => {
      const active = activeSource === board.id;
      return `<a class="sidebar-link sidebar-source ${i === 3 ? 'sidebar-source-break' : ''} ${active ? 'active' : ''}" href="#/source/${encodeURIComponent(board.id)}" ${active ? 'aria-current="page"' : ''}>
        <span class="cat-box" style="background:${esc(board.color)}"></span><span class="sidebar-source-label">${esc(board.label)}</span>
        ${board.state === 'disabled' ? '<small class="sidebar-source-unavailable">未接入</small>' : ''}</a>`;
    }).join("") || '<span class="sidebar-heading">来源数据尚未加载</span>';
    sourceEl.querySelectorAll("a").forEach((link) => { link.onclick = () => document.getElementById("d-layout").classList.remove("sidebar-open"); });
    document.getElementById("sidebar-daily-section").hidden = !isDaily;

    const catEl = document.getElementById("sidebar-categories");
    catEl.innerHTML = state.data.categories
      .map(
        (c) => `
        <button class="sidebar-link ${state.category === c.id ? "active" : ""}" data-cat="${esc(c.id)}">
          <span class="cat-box" style="background:${esc(c.color)}"></span>
          <span>${esc(c.name)}</span>
        </button>`
      )
      .join("");

    const dateEl = document.getElementById("sidebar-dates");
    dateEl.innerHTML = state.data.issues
      .map(
        (iss) => `
        <button class="sidebar-link ${state.date === iss.date ? "active" : ""}" data-date="${esc(iss.date)}">
          <span>${esc(iss.date)}</span>
        </button>`
      )
      .join("");

    document.querySelectorAll("[data-nav]").forEach((btn) => {
      const isActive = !sourceRoute && (
        (btn.dataset.nav === "live" && hash === "#/" && state.sort === "live")
        || (btn.dataset.nav === "archive" && hash === "#/" && state.sort === "archive")
        || (btn.dataset.nav === "bookmarks" && hash === "#/" && state.nav === "bookmarks")
        || (btn.dataset.nav === "all" && isDaily));
      btn.classList.toggle("active", isActive);
      btn.onclick = () => {
        const target = btn.dataset.nav;
        state.sort = target === "live" ? "live" : target === "archive" ? "archive" : "latest";
        state.nav = target === "bookmarks" ? "bookmarks" : "all";
        state.category = "";
        state.date = "";
        state.source = "";
        document.getElementById("d-layout").classList.remove("sidebar-open");
        goHome();
      };
    });

    catEl.querySelectorAll("[data-cat]").forEach((btn) => {
      btn.onclick = () => {
        state.category = state.category === btn.dataset.cat ? "" : btn.dataset.cat;
        state.nav = "all";
        if (state.sort === "live" || state.sort === "archive" || state.sort === "categories") state.sort = "latest";
        document.getElementById("d-layout").classList.remove("sidebar-open");
        goHome();
      };
    });

    dateEl.querySelectorAll("[data-date]").forEach((btn) => {
      btn.onclick = () => {
        state.date = state.date === btn.dataset.date ? "" : btn.dataset.date;
        state.nav = "all";
        if (state.sort === "live" || state.sort === "archive" || state.sort === "categories") state.sort = "latest";
        document.getElementById("d-layout").classList.remove("sidebar-open");
        goHome();
      };
    });
  }

  function goHome() {
    if (location.hash && location.hash !== "#/") location.hash = "#/";
    else render();
  }

  function getUniqueSources() {
    const map = new Map();
    for (const t of state.data.topics) {
      for (const s of t.sources || []) {
        if (!map.has(s.id)) map.set(s.id, s);
      }
    }
    for (const it of allLiveItems()) {
      for (const s of it.sources || []) {
        if (!map.has(s.id)) map.set(s.id, s);
      }
    }
    return Array.from(map.values());
  }

  function filterTopics() {
    let list = [...state.data.topics];

    if (state.nav === "bookmarks") {
      list.push(...allLiveItems().map((item) => ({
        ...item, liveEntry: true, category: "实时条目", pinned: false,
        date: String(item.published_at || item.first_seen_at || "").slice(0, 10),
        excerpt: item.summary || "",
        raw_markdown: JSON.stringify(item.zh_summary || {}),
      })));
      list = list.filter((t) => state.bookmarks.includes(t.id) || (state.notes[t.id] && state.notes[t.id].length));
    }
    if (state.category) {
      list = list.filter((t) => t.category === state.category);
    }
    if (state.source) {
      list = list.filter((t) => (t.sources || []).some((s) => s.id === state.source));
    }
    if (state.date) {
      list = list.filter((t) => t.date === state.date);
    }
    if (state.search.trim()) {
      const q = state.search.trim().toLowerCase();
      list = list.filter((t) => `${t.title} ${t.excerpt} ${(t.tags || []).join(" ")} ${t.raw_markdown || ""}`.toLowerCase().includes(q));
    }

    list.sort((a, b) => {
      if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
      if (a.date !== b.date) return b.date.localeCompare(a.date);
      return (a.rank || 0) - (b.rank || 0);
    });
    return list;
  }

  function previewText(value) {
    if (typeof value !== "string") return "";
    // The compact excerpt is plain text; links and Markdown remain in the full post.
    return value.replace(/\[([^\]]+)\]\(https?:\/\/[^)]+\)/g, "$1")
      .replace(/\*\*([^*]+)\*\*/g, "$1")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\s+/g, " ").trim();
  }

  function excerptText(value) {
    // Keep descriptive Markdown link labels, not bare URLs that consume a
    // whole excerpt line. The precise original URL remains in the full post.
    return previewText(value)
      .replace(/(?:原文(?:链接)?|来源(?:链接)?|参考(?:链接)?|详情(?:链接)?)[：:]\s*(?=https?:\/\/|www\.)/gi, "")
      .replace(/(?:https?:\/\/|www\.)[^\s<>"'，。！？；、（）【】]+/gi, "")
      .replace(/\s+/g, " ").trim();
  }

  function summaryListExcerpt(zh) {
    const rawTldr = excerptText(zh && zh.tldr);
    const introduction = /^(?:\[简介\]|【简介】|简介[：:])\s*/;
    const partial = Boolean(zh && zh.input_kind === "source_excerpt") || introduction.test(rawTldr);
    const tldr = rawTldr.replace(introduction, "");
    if (!tldr) return { tldr: "", text: "", partial };
    // Exact duplicate sentences are common in older analyses. Avoid
    // repeating them without using fuzzy equivalence that could erase facts.
    const key = (text) => text.trim().toLowerCase().replace(/\s+/g, " ").replace(/[。！？；.!?]+$/, "");
    const used = [key(tldr)];
    const why = excerptText(zh && zh.why);
    const extra = [];
    for (const sentence of why.match(/[^。！？；]+[。！？；]?/g) || []) {
      const clean = sentence.trim(), normalized = key(clean);
      if (!normalized || used.some((prior) => prior.includes(normalized))) continue;
      used.push(normalized);
      extra.push(clean);
    }
    const tail = extra.join(" ");
    const separator = /[。！？；.!?]$/.test(tldr) ? " " : "。 ";
    return { tldr, partial, text: tail ? tldr + separator + tail : tldr };
  }

  // Discourse-style topic list: a real title link, category/source badge,
  // excerpt and truthful source metadata. Full analysis lives in the post.
  function sourcePostHtml(source, row, item, kind) {
    const zh = newestAnalysis(analysisFor(row), analysisFor(item));
    const analysis = summaryListExcerpt(zh);
    const excerpt = excerptText(row.summary) || excerptText(item && item.summary);
    const intro = analysis.text || excerpt || "中文摘要待补，可点击标题阅读原文。";
    const introLabel = (analysis.text ? analysis.partial : Boolean(excerpt)) ? "来源简介（未核实）： " : "";
    const primary = kind === "primary";
    const history = kind === "history";
    const published = row.published_at;
    // Do not substitute a different source's publication date for this row.
    const date = published || row.first_collected_at;
    const dateLabel = date ? (published ? "原始发布时间" : "首次收录") : "来源未提供发布时间";
    const dateText = date ? (published ? "" : "收录 ") + formatCompactDateTime(date) : "—";
    const route = "#/entry/" + encodeURIComponent(source.id) + "/" + encodeURIComponent(row.id);
    const original = row.url || (item && item.url);
    const sourceColor = /^#[0-9a-f]{3,8}$/i.test(source.color || "") ? source.color : "#919191";
    const rowClass = primary ? "primary-list-row" : history ? "source-history-row" : "source-board-row";
    return `<tr class="topic-list-item source-topic-row ${rowClass}">
      <td class="main-link source-topic-main">
        <div class="link-top-line">
          <a class="topic-title source-topic-title ${state.visited.includes(row.id) ? "visited" : ""}" href="${route}">${esc(row.title)}</a>
        </div>
        <div class="link-bottom-line source-topic-tags">
          <a class="badge-category" href="#/source/${encodeURIComponent(source.id)}"><span class="cat-box" style="background:${esc(sourceColor)}"></span>${esc(source.label)}</a>
          ${primary && row.rank != null ? `<span class="discourse-tag">#${esc(row.rank)}</span>` : ""}
          ${analysis.text ? `<span class="source-zh">${analysis.partial ? "中文简介" : "中文摘要"}</span>` : ""}
          ${history && row.legacy ? '<span class="discourse-tag">旧快照迁入</span>' : ""}
          ${typeof original === "string" && /^https?:\/\//i.test(original) ? `<a class="source-topic-origin" href="${esc(original)}" target="_blank" rel="noopener">原文 ↗</a>` : ""}
        </div>
        <p class="topic-excerpt${!analysis.text && !excerpt ? " source-topic-pending" : ""}">${introLabel ? `<span class="source-excerpt-label">${introLabel}</span>` : ""}${esc(intro)}</p>
      </td>
      <td class="source-topic-signal" title="${esc(row.signal || "来源未提供热度")}"><span class="source-topic-mobile-label">热度 </span>${esc(row.signal || "—")}</td>
      <td class="source-topic-date" title="${esc(dateLabel + (date ? " " + formatFullTime(date) : ""))}"><span class="source-topic-mobile-label">${published ? "发布 " : date ? "" : "日期 "}</span>${esc(dateText)}</td>
    </tr>`;
  }

  function sourceTopicTable(source, rows) {
    return `<table class="topic-list source-topic-table" aria-label="${esc(source.label)} 帖子列表">
      <thead><tr><th scope="col">帖子</th><th scope="col" class="source-topic-signal">来源热度</th><th scope="col" class="source-topic-date">发布日期 / 收录</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
  }

  function renderSourceBoards() {
    const live = state.live;
    if (!live || !Array.isArray(live.boards)) {
      return '<div class="empty-msg">等待新版来源榜首次成功刷新（每 4 小时）。旧综合排名不会被当作各来源榜位；已分析与历史日刊仍可查看。</div>';
    }
    const details = new Map(allLiveItems().map((it) => [it.id, it]));
    const q = state.search.trim().toLowerCase();
    const groups = [
      ["primary", "主榜"],
      ["safety", "AI 安全"],
      ["models", "开源模型与研究社区"],
      ["engineering", "工程"],
      ["official", "官方与研究机构"],
    ];
    const primaryList = (board) => {
      // A pre-upgrade HF snapshot used the undated submissions endpoint;
      // never display that order as the current Daily Papers hot list.
      const oldHf = board.id === "huggingface" && board.order === "Daily Papers 原始顺序";
      const fresh = board.state === "fresh" && !oldHf;
      const label = oldHf ? "等待日榜刷新" : fresh ? "已更新" : board.state === "stale" ? "旧数据" : "不可用";
      const rows = (fresh ? board.items : []).slice(0, 5).filter((r) => {
        const item = details.get(r.id) || {};
        return !q || [r.title, r.summary, item.summary, JSON.stringify(item.zh_summary || {})].join(" ").toLowerCase().includes(q);
      }).map((r) => {
        const item = details.get(r.id) || {};
        return sourcePostHtml(board, r, item, "primary");
      }).join("");
      const checked = board.observed_at ? formatFullTime(board.observed_at) : "";
      const sourceDate = fresh && board.items[0] && board.items[0].source_date;
      return `<section class="primary-source-list">
        <header class="primary-list-header">
          <a class="primary-list-name" href="#/source/${encodeURIComponent(board.id)}">${esc(board.label)}</a>
          <span class="primary-list-caption">${esc(board.order)}${sourceDate ? " · " + esc(sourceDate) : ""} · <span class="source-status source-status-${oldHf ? "stale" : esc(board.state)}">${label}</span>${checked ? " · " + esc(checked) : ""}</span>
          <a class="primary-list-history" href="#/source/${encodeURIComponent(board.id)}">收录历史 →</a>
          <a class="source-direct" href="${esc(board.url)}" target="_blank" rel="noopener">源站 ↗</a>
        </header>
        ${oldHf ? '<p class="source-board-error">旧快照是近期投稿序列，不作为当日原生榜展示。</p>' : board.error ? `<p class="source-board-error">${esc(board.error)}</p>` : ""}
        ${rows ? sourceTopicTable(board, rows) : '<p class="source-board-empty">暂无当前数据</p>'}
      </section>`;
    };
    const card = (board) => {
      const stale = board.state === "stale";
      const fresh = board.state === "fresh";
      const label = fresh ? "已更新" : stale ? "旧数据" : board.state === "disabled" ? "暂未接入" : "不可用";
      const primary = board.group === "primary";
      const shown = primary ? (fresh ? board.items : []) : (board.preview_items || board.items);
      const rows = shown.slice(0, 5).filter((r) => {
        const item = details.get(r.id) || {};
        return !q || [r.title, r.summary, item.summary, JSON.stringify(item.zh_summary || {})].join(" ").toLowerCase().includes(q);
      }).map((r) => {
        const item = details.get(r.id) || {};
        return sourcePostHtml(board, r, item, "secondary");
      }).join("");
      return `<article class="source-board ${board.group === "primary" ? "primary-board" : ""}">
        <header class="source-board-header">
          <a class="source-board-name" href="#/source/${encodeURIComponent(board.id)}">${esc(board.label)} <span class="source-history-count">${board.history_count == null ? "" : board.history_count + " 条"}</span></a>
          <span class="source-status source-status-${esc(board.state)}">${label}</span>
        </header>
        <p class="source-board-subtitle">${primary ? esc(board.order) : "最近收录"}${board.observed_at ? " · " + esc(formatFullTime(board.observed_at)) : ""} <a href="${esc(board.url)}" target="_blank" rel="noopener">源站 ↗</a></p>
        ${board.error ? `<p class="source-board-error">${esc(board.error)}${board.notice_url ? ` <a href="${esc(board.notice_url)}" target="_blank" rel="noopener">说明</a>` : ""}</p>` : ""}
        ${rows ? sourceTopicTable(board, rows) : `<p class="source-board-empty">${fresh ? (q ? "没有匹配条目" : "暂无新条目") : "暂无当前数据"}</p>`}
        <a class="source-history-link" href="#/source/${encodeURIComponent(board.id)}">查看全部收录历史 →</a>
      </article>`;
    };
    return `<div class="source-home-meta">每 4 小时更新 · 最近检查 ${esc(formatFullTime(live.generated_at))} · 主榜各自 Top 5 · 次榜最近收录 · 点击来源查看完整历史</div>
      ${groups.map(([group, label]) => {
        const boards = live.boards.filter((b) => b.group === group);
        if (!boards.length) return "";
        return `<section class="source-group ${group === "primary" ? "source-group-primary" : ""}">
          <h2>${label}</h2>${group === "primary" ? `<div class="primary-list-stack">${boards.map(primaryList).join("")}</div>` : `<div class="source-board-grid">${boards.map(card).join("")}</div>`}
        </section>`;
      }).join("")}`;
  }

  const sourceHistoryCache = new Map();

  async function loadSourceHistory(sid) {
    if (!/^[a-z_]+$/.test(sid)) throw new Error("无效来源");
    if (!sourceHistoryCache.has(sid)) {
      const response = await fetch("data/source-history/" + sid + ".json?t=" + Date.now());
      if (!response.ok) throw new Error("该来源历史尚未生成");
      const data = await response.json();
      if (!data.source || data.source.id !== sid || !Array.isArray(data.items)) throw new Error("历史数据格式有误");
      sourceHistoryCache.set(sid, data);
    }
    return sourceHistoryCache.get(sid);
  }

  function sourceHistoryHtml(data, requestedPage) {
    const q = state.search.trim().toLowerCase();
    const details = new Map(allLiveItems().map((it) => [it.id, it]));
    const items = data.items.filter((r) => !q || [r.title, r.summary,
      JSON.stringify(details.get(r.id)?.zh_summary || {})].join(" ").toLowerCase().includes(q));
    const pageSize = 25;
    const pages = Math.max(1, Math.ceil(items.length / pageSize));
    const page = Math.min(Math.max(1, requestedPage || 1), pages);
    const root = "#/source/" + encodeURIComponent(data.source.id);
    const rows = items.slice((page - 1) * pageSize, page * pageSize).map((r) => {
      const item = details.get(r.id);
      return sourcePostHtml(data.source, r, item, "history");
    }).join("");
    return `<div class="source-history-heading">
      <a href="#/">← 来源榜</a>
      <h1>${esc(data.source.label)}</h1>
      <a href="${esc(data.source.url)}" target="_blank" rel="noopener">打开源站 ↗</a>
      <p class="source-home-meta">共 ${data.items.length} 条收录记录${q ? " · 匹配 " + items.length + " 条" : ""} · 按原始发布时间倒序，缺失时使用首次收录；非实时排名</p>
      </div><div class="source-history-list">${rows ? sourceTopicTable(data.source, rows) : '<div class="empty-msg">暂无匹配历史</div>'}</div>
      <div class="source-history-pagination">${page > 1 ? `<a href="${root}/${page - 1}">上一页</a>` : "<span></span>"}
        <span>第 ${page} / ${pages} 页</span>
        ${page < pages ? `<a href="${root}/${page + 1}">下一页</a>` : "<span></span>"}</div>`;
  }

  function historyRecordDetail(source, row) {
    const url = row.id.startsWith("arxiv:") ? "https://arxiv.org/abs/" + row.id.slice(6) : row.url;
    const links = [
      {url, label: "原文"},
      {url: row.discussion_url, label: "来源讨论"},
      {url: row.github_url, label: "GitHub 仓库"},
      ...(row.original_links || []),
    ].filter((l, i, all) => l.url && all.findIndex((x) => x.url === l.url) === i);
    return {
      ...row, url, sources: [source], links,
      placements: [{label: source.label, rank: row.rank, state: "history",
        observed_at: row.last_observed_at, signal: row.signal}],
    };
  }

  async function renderSourceHistory(sid, page, hash) {
    const outlet = document.getElementById("main-outlet");
    outlet.innerHTML = '<div class="empty-msg">加载来源历史…</div>';
    try {
      const data = await loadSourceHistory(sid);
      if (hash !== location.hash) return;
      state.historyBack = hash;
      outlet.innerHTML = sourceHistoryHtml(data, page);
    } catch (error) {
      if (hash === location.hash) outlet.innerHTML = `<div class="empty-msg">${esc(error.message)} · <a href="#/">返回来源榜</a></div>`;
    }
  }

  async function renderSourceEntry(sid, cid, hash) {
    if (!state.historyBack.startsWith("#/source/" + sid + "/")) state.historyBack = "#/source/" + sid;
    const existing = allLiveItems().find((it) => it.id === cid);
    if (existing) { renderLiveDetail(cid); return; }
    const outlet = document.getElementById("main-outlet");
    outlet.innerHTML = '<div class="empty-msg">读取历史条目…</div>';
    try {
      const data = await loadSourceHistory(sid);
      if (hash !== location.hash) return;
      const record = data.items.find((r) => r.id === cid);
      if (!record) throw new Error("本来源未收录该条目");
      state.historyRecord = historyRecordDetail(data.source, record);
      renderLiveDetail(cid);
    } catch (error) {
      if (hash === location.hash) outlet.innerHTML = `<div class="empty-msg">${esc(error.message)} · <a href="#/source/${encodeURIComponent(sid)}">返回来源历史</a></div>`;
    }
  }

  function renderList() {
    const catMap = getCategoryMap();
    const sources = getUniqueSources();
    const list = filterTopics();
    const outlet = document.getElementById("main-outlet");

    const catOptions =
      '<option value="">所有板块</option>' +
      state.data.categories
        .map((c) => `<option value="${esc(c.id)}" ${state.category === c.id ? "selected" : ""}>${esc(c.name)}</option>`)
        .join("");

    const srcOptions =
      '<option value="">所有来源</option>' +
      sources
        .map((s) => `<option value="${esc(s.id)}" ${state.source === s.id ? "selected" : ""}>${esc(s.label)}</option>`)
        .join("");

    const rows = list
      .map((t) => {
        const cat = catMap[t.category] || { name: t.category, color: "#919191" };
        const visited = state.visited.includes(t.id) ? "visited" : "";
        const avatars = (t.sources || [])
          .map((s) => `<span class="d-avatar" style="background:${esc(s.color)}" title="${esc(s.label)}">${esc(s.abbr)}</span>`)
          .join("");
        const tags = (t.tags || [])
          .slice(0, 3)
          .map((tag) => `<span class="discourse-tag">${esc(tag)}</span>`)
          .join("");

        return `
          <tr class="topic-list-item ${t.pinned ? "pinned" : ""}">
            <td class="main-link">
              <div class="link-top-line">
                ${t.pinned ? '<span class="pin-mark" title="置顶">📌</span>' : ""}
                <a class="topic-title ${visited}" href="#/${t.liveEntry ? "live" : "topic"}/${encodeURIComponent(t.id)}">${esc(t.title)}</a>
              </div>
              <div class="link-bottom-line">
                <span class="badge-category" data-cat-jump="${esc(t.category)}">
                  <span class="cat-box" style="background:${esc(cat.color)}"></span>
                  ${esc(cat.name)}
                </span>
                ${tags}
              </div>
              ${t.pinned && t.excerpt ? `<p class="pinned-excerpt">${esc(t.excerpt)}</p>` : ""}
            </td>
            <td class="posters"><div class="avatar-row">${avatars}</div></td>
            <td class="num">${esc(shortDate(t.date))}</td>
          </tr>`;
      })
      .join("");

    const showFilters = state.sort !== "categories";
    const navHtml = `
      <div class="navigation-container">
        ${showFilters && state.sort !== "live" && state.sort !== "archive" ? `<select id="cat-select" class="d-select" aria-label="板块筛选">${catOptions}</select>` : ""}
        ${showFilters && state.sort !== "live" ? `<select id="src-select" class="d-select" aria-label="来源筛选">${srcOptions}</select>` : ""}
        <div class="nav-tabs">
          <button class="nav-tab ${state.sort === "live" ? "active" : ""}" data-sort="live">来源榜</button>
          <button class="nav-tab ${state.sort === "latest" ? "active" : ""}" data-sort="latest">历史日刊</button>
          <button class="nav-tab ${state.sort === "archive" ? "active" : ""}" data-sort="archive">已分析</button>
          ${state.nav === "all" && (state.sort === "latest" || state.sort === "categories")
            ? `<button class="nav-tab ${state.sort === "categories" ? "active" : ""}" data-sort="categories">日刊板块</button>` : ""}
        </div>
      </div>`;

    if (state.sort === "live") {
      outlet.innerHTML = navHtml + renderSourceBoards();
    } else if (state.sort === "archive") {
      const q = state.search.trim().toLowerCase();
      const archived = allLiveItems().filter((it) => it.zh_summary
        && (!state.source || (it.sources || []).some((src) => src.id === state.source))
        && (!q || [it.title, it.summary, JSON.stringify(it.zh_summary)].join(" ").toLowerCase().includes(q)))
        .sort((a, b) => String(b.zh_summary.updated_at || "").localeCompare(String(a.zh_summary.updated_at || "")));
      outlet.innerHTML = navHtml + '<div class="source-home-meta">中文分析与来源简介 · 滑出来源榜后仍保留</div>'
        + (archived.length ? `<div class="source-archive">${archived.map((it) => {
          const analysis = summaryListExcerpt(analysisFor(it));
          return `<article class="archive-row"><a class="topic-title" href="#/live/${encodeURIComponent(it.id)}">${esc(it.title)}</a>
            <p class="topic-excerpt">${analysis.partial ? '<span class="source-excerpt-label">来源简介（未核实）： </span>' : ""}${esc(analysis.text)}</p></article>`;
        }).join("")}</div>`
          : '<div class="empty-msg">暂无匹配的已分析条目</div>');
    } else if (state.sort === "categories") {
      const catRows = state.data.categories
        .map((c) => {
          const count = state.data.topics.filter((t) => t.category === c.id).length;
          return `
            <tr class="cat-row">
              <td class="cat-row-main" style="border-left-color:${esc(c.color)}">
                <div class="cat-row-title" data-cat-jump="${esc(c.id)}">${esc(c.name)}</div>
                <p class="cat-row-desc">${esc(c.desc)}</p>
              </td>
              <td class="num">${count} 帖</td>
            </tr>`;
        })
        .join("");

      const latestMini = state.data.topics
        .slice(0, 8)
        .map((t) => {
          const cat = catMap[t.category] || { name: t.category, color: "#919191" };
          const lead = (t.sources && t.sources[0]) || { abbr: "AI", label: "Brief", color: "#0088cc" };
          return `
            <div class="latest-mini-row">
              <span class="d-avatar" style="background:${esc(lead.color)};margin-top:2px" title="${esc(lead.label)}">${esc(lead.abbr)}</span>
              <div class="latest-mini-body">
                <a class="latest-mini-title" href="#/topic/${encodeURIComponent(t.id)}">${esc(t.title)}</a>
                <div class="link-bottom-line">
                  <span class="badge-category" data-cat-jump="${esc(t.category)}">
                    <span class="cat-box" style="background:${esc(cat.color)}"></span>
                    ${esc(cat.name)}
                  </span>
                </div>
              </div>
            </div>`;
        })
        .join("");

      outlet.innerHTML = `
        ${navHtml}
        <div class="categories-and-latest">
          <div>
            <table class="cat-table">
              <thead><tr><th>板块</th><th class="num">话题</th></tr></thead>
              <tbody>${catRows}</tbody>
            </table>
          </div>
          <div>
            <table class="cat-table">
              <thead><tr><th>最新话题</th></tr></thead>
            </table>
            <div>${latestMini}</div>
          </div>
        </div>
      `;
    } else {
      outlet.innerHTML = `
        ${navHtml}
        ${
          list.length
            ? `<table class="topic-list">
                <thead>
                  <tr>
                    <th>话题</th>
                    <th class="posters"></th>
                    <th class="num">动态</th>
                  </tr>
                </thead>
                <tbody>${rows}</tbody>
              </table>`
            : `<div class="empty-msg">没有匹配的话题</div>`
        }
      `;
    }

    const catSel = document.getElementById("cat-select");
    if (catSel) {
      catSel.onchange = (e) => {
        state.category = e.target.value;
        renderSidebar();
        renderList();
      };
    }
    const srcSel = document.getElementById("src-select");
    if (srcSel) {
      srcSel.onchange = (e) => {
        state.source = e.target.value;
        renderList();
      };
    }
    outlet.querySelectorAll("[data-sort]").forEach((btn) => {
      btn.onclick = () => {
        state.sort = btn.dataset.sort;
        state.nav = "all";
        state.category = "";
        state.date = "";
        state.source = "";
        renderSidebar();
        renderList();
      };
    });
    outlet.querySelectorAll("[data-cat-jump]").forEach((el) => {
      el.onclick = () => {
        state.category = el.dataset.catJump;
        if (state.sort === "categories") state.sort = "latest";
        renderSidebar();
        renderList();
      };
    });
  }

  function renderDetail(topicId) {
    const topic = state.data.topics.find((t) => t.id === topicId);
    const outlet = document.getElementById("main-outlet");
    if (!topic) {
      outlet.innerHTML = `<div class="empty-msg">未找到该话题 · <a href="#/">返回列表</a></div>`;
      return;
    }

    markVisited(topic.id);
    const catMap = getCategoryMap();
    const cat = catMap[topic.category] || { name: topic.category, color: "#919191" };
    const mainSrc = (topic.sources && topic.sources[0]) || { abbr: "AI", label: "Brief", color: "#0088cc" };
    const bookmarked = state.bookmarks.includes(topic.id);
    const sameDay = state.data.topics.filter((t) => t.date === topic.date);
    const notes = state.notes[topic.id] || [];

    let proseHtml = "";
    if (topic.kind === "digest") {
      const bullets = (topic.bullets || []).map((b) => `<li>${renderInline(b)}</li>`).join("");
      const links = sameDay
        .filter((t) => t.kind === "deep_dive")
        .map((t) => `<li><a href="#/topic/${encodeURIComponent(t.id)}">${esc(t.title)}</a></li>`)
        .join("");
      proseHtml = `
        <blockquote>${renderInline(topic.excerpt)}</blockquote>
        ${bullets ? `<h4>今日总览</h4><ul>${bullets}</ul>` : ""}
        ${links ? `<h4>本期精选深挖</h4><ul>${links}</ul>` : ""}
      `;
    } else {
      const fields = topic.fields || {};
      const order = [
        ["来源与信号", "来源与信号"],
        ["是什么", "核心内容"],
        ["为什么值得关注", "为什么值得关注"],
        ["关键事实与局限", "关键事实与局限"],
        ["速览要点", "要点"],
      ];
      proseHtml = order
        .filter(([k]) => fields[k])
        .map(([k, label]) => `<h4>${esc(label)}</h4><p>${renderInline(fields[k])}</p>`)
        .join("");
    }

    const oneboxesHtml = (topic.links || [])
      .map((lk, idx) =>
        renderOneboxCard({
          url: lk.url,
          title: idx === 0 ? `${lk.label} · ${topic.title}` : lk.label,
          description: idx === 0 ? topic.excerpt : "",
          meta: idx === 0 && topic.signal_text ? topic.signal_text.replace(/`/g, "") : "",
        })
      )
      .join("");

    const notePosts = notes
      .map(
        (n, idx) => `
        <article class="note-post">
          <div class="post-avatar" style="background:#64748b">我</div>
          <div>
            <div class="post-meta">
              <div><span class="post-author">我的笔记</span></div>
              <span>${esc(n.time)} · #${idx + 2}</span>
            </div>
            <div class="cooked"><p>${renderInline(n.text)}</p></div>
            <div class="post-controls">
              <button class="d-btn-flat" data-del-note="${idx}">删除</button>
            </div>
          </div>
        </article>`
      )
      .join("");

    const timelineItems = sameDay
      .map(
        (t) =>
          `<a class="timeline-item ${t.id === topic.id ? "current" : ""}" href="#/topic/${encodeURIComponent(t.id)}">${esc(t.title)}</a>`
      )
      .join("");

    outlet.innerHTML = `
      <div class="topic-header">
        <h1>${esc(topic.title)}</h1>
        <div class="link-bottom-line">
          <span class="badge-category" data-cat-jump="${esc(topic.category)}">
            <span class="cat-box" style="background:${esc(cat.color)}"></span>
            ${esc(cat.name)}
          </span>
          ${(topic.tags || []).map((tag) => `<span class="discourse-tag">${esc(tag)}</span>`).join("")}
        </div>
      </div>

      <div class="topic-wrap">
        <div>
          <article class="topic-post">
            <div class="post-avatar" style="background:${esc(mainSrc.color)}" title="${esc(mainSrc.label)}">${esc(mainSrc.abbr)}</div>
            <div>
              <div class="post-meta">
                <div>
                  <span class="post-author">${esc(mainSrc.label)}</span>
                  <span>${(topic.sources || []).map((s) => esc(s.label)).join(" · ")}</span>
                </div>
                <span>${esc(shortDate(topic.date))}</span>
              </div>

              <div class="cooked">
                ${proseHtml}
              </div>

              ${oneboxesHtml ? `<div class="onebox-compact-grid">${oneboxesHtml}</div>` : ""}

              <div class="post-controls">
                <button class="d-btn-flat ${bookmarked ? "active" : ""}" id="bm-btn">${bookmarked ? "★ 已收藏" : "☆ 收藏"}</button>
                <a class="d-btn-flat" href="${esc(state.data.site.discussions_url)}" target="_blank" rel="noopener">Discussions ↗</a>
                <a class="d-btn-flat" href="https://github.com/${esc(state.data.site.repo)}/blob/main/docs/posts/${esc(topic.date)}.md" target="_blank" rel="noopener">Markdown</a>
              </div>
            </div>
          </article>

          ${notePosts}

          <div class="reply-box">
            <textarea id="note-input" placeholder="添加阅读笔记或后续追问（保存在本地浏览器）..."></textarea>
            <div class="reply-bar">
              <button class="d-btn-primary" id="add-note-btn">回复笔记</button>
            </div>
          </div>
        </div>

        <aside class="timeline-container">
          <div class="timeline-scrollarea">
            <div class="timeline-label">${esc(shortDate(topic.date))}</div>
            <div class="timeline-counter">1 / ${notes.length + 1}</div>
            <a class="timeline-back" href="#/">← 返回话题列表</a>
          </div>
          <div class="timeline-label">本期话题</div>
          <div class="timeline-list">${timelineItems}</div>
        </aside>
      </div>
    `;

    outlet.querySelector("[data-cat-jump]").onclick = () => {
      state.category = topic.category;
      state.sort = "latest";
      goHome();
    };

    document.getElementById("bm-btn").onclick = () => {
      toggleBookmark(topic.id);
      renderDetail(topic.id);
    };

    document.getElementById("add-note-btn").onclick = () => {
      const ta = document.getElementById("note-input");
      const text = ta.value.trim();
      if (!text) return;
      if (!state.notes[topic.id]) state.notes[topic.id] = [];
      state.notes[topic.id].push({
        text,
        time: formatFullTime(new Date().toISOString()),
      });
      saveJSON("adb_notes", state.notes);
      renderDetail(topic.id);
    };

    outlet.querySelectorAll("[data-del-note]").forEach((btn) => {
      btn.onclick = () => {
        state.notes[topic.id].splice(Number(btn.dataset.delNote), 1);
        saveJSON("adb_notes", state.notes);
        renderDetail(topic.id);
      };
    });
  }

  function renderLiveDetail(liveId) {
    const liveItems = (state.live && state.live.items) || [];
    const isCurrent = liveItems.some((it) => it.id === liveId);
    const item = allLiveItems().find((it) => it.id === liveId);
    const outlet = document.getElementById("main-outlet");
    if (!item) {
      outlet.innerHTML = `<div class="empty-msg">该实时条目已滑出最新榜单 · <a href="#/">返回列表</a></div>`;
      return;
    }

    markVisited(item.id);
    const mainSrc = (item.sources && item.sources[0]) || { abbr: "AI", label: "Feed", color: "#0088cc" };
    const bookmarked = state.bookmarks.includes(item.id);
    const notes = state.notes[item.id] || [];
    const zh = analysisFor(item);

    let zhBlock = "";
    if (zh) {
      const used = new Set();
      const sections = [["tldr", "AI 中文摘要分析"], ["why", "为什么值得关注"], ["caveats", "关键事实与局限"]].map(([key, label]) => {
        const plain = previewText(zh[key]);
        if (!plain || used.has(plain)) return "";
        used.add(plain);
        return `<h4>${label}</h4><p>${renderInline(zh[key])}</p>`;
      });
      zhBlock = sections.join("");
    } else {
      zhBlock = `
        <h4>AI 中文摘要分析</h4>
        <div class="llm-pending-note">中文分析待核实。可先阅读原文。</div>
        ${item.summary ? `<h4>原始摘要</h4><p>${esc(item.summary)}</p>` : ""}
      `;
    }

    const breakdownHtml = (item.placements || []).map((p) =>
      `<li>${esc(p.label)}${p.rank == null ? "" : " #" + esc(p.rank)} ${esc(p.signal || "")} · ${esc(formatFullTime(p.observed_at))}${p.state === "stale" ? "（旧数据）" : ""}</li>`
    ).join("") || (item.signal_breakdown || []).map((line) => `<li>${esc(line)}</li>`).join("");
    const sharedAlignment = (item.sources || []).some((s) => s.id === "lesswrong")
      && (item.sources || []).some((s) => s.id === "alignmentforum");
    const links = item.links || [{ label: "原文链接", domain: item.domain, url: item.url, kind: "primary" }];
    const oneboxesHtml = links
      .map((lk, idx) =>
        renderOneboxCard({
          url: lk.url,
          domain: lk.domain,
          title: idx === 0 ? item.title : lk.label,
          description: idx === 0 ? item.summary : "",
          meta: idx === 0 ? "" : lk.url,
        })
      )
      .join("");

    const notePosts = notes
      .map(
        (n, idx) => `
        <article class="note-post">
          <div class="post-avatar" style="background:#64748b">我</div>
          <div>
            <div class="post-meta">
              <div><span class="post-author">我的笔记</span></div>
              <span>${esc(n.time)} · #${idx + 2}</span>
            </div>
            <div class="cooked"><p>${renderInline(n.text)}</p></div>
            <div class="post-controls">
              <button class="d-btn-flat" data-del-note="${idx}">删除</button>
            </div>
          </div>
        </article>`
      )
      .join("");

    outlet.innerHTML = `
      <div class="topic-header">
        <h1>${esc(item.title)}</h1>
        <div class="link-bottom-line">
          <span class="badge-category">
            <span class="cat-box" style="background:${esc(mainSrc.color)}"></span>
            ${isCurrent ? "来源榜条目" : "历史条目"}
          </span>
          ${(item.sources || []).map((s) => `<span class="discourse-tag">${esc(s.label)}</span>`).join("")}
        </div>
      </div>

      <div class="topic-wrap">
        <div>
          <article class="topic-post">
            <div class="post-avatar" style="background:${esc(mainSrc.color)}" title="${esc(mainSrc.label)}">${esc(mainSrc.abbr)}</div>
            <div>
              <div class="post-meta">
                <div>
                  <span class="post-author">${esc(mainSrc.label)}</span>
                  <span>${(item.sources || []).map((s) => esc(s.label)).join(" · ")}</span>
                </div>
              </div>

              <div class="signal-kv-list">
                <span><strong>原始时间：</strong>${esc(item.published_at ? formatFullTime(item.published_at) : "来源未提供")}</span>
                ${item.first_collected_at ? `<span><strong>首次收录：</strong>${esc(formatFullTime(item.first_collected_at))}</span>` : ""}
              </div>

              <div class="cooked">
                ${zhBlock}
                ${breakdownHtml ? `<h4>${isCurrent ? "各来源原始信号" : "历史来源观测"}</h4><ul>${breakdownHtml}</ul>` : ""}
                ${sharedAlignment ? "<p>LessWrong 与 Alignment Forum 的同一文章共享摘要，不代表两份独立证据。</p>" : ""}
              </div>

              <div class="onebox-compact-grid">
                ${oneboxesHtml}
              </div>

              <div class="post-controls">
                <button class="d-btn-flat ${bookmarked ? "active" : ""}" id="bm-btn">${bookmarked ? "★ 已收藏" : "☆ 收藏"}</button>
                <a class="d-btn-flat" href="${esc(item.url)}" target="_blank" rel="noopener">直达原文 ↗</a>
              </div>
            </div>
          </article>

          ${notePosts}

          <div class="reply-box">
            <textarea id="note-input" placeholder="记录阅读笔记或想让 Dot 深挖的问题（保存在本地浏览器）..."></textarea>
            <div class="reply-bar">
              <button class="d-btn-primary" id="add-note-btn">回复笔记</button>
            </div>
          </div>
        </div>

        <aside class="timeline-container">
          <div class="timeline-scrollarea">
            <div class="timeline-label">阅读详情</div>
            <div class="timeline-counter">1 / ${notes.length + 1}</div>
            <a class="timeline-back" href="${esc(state.historyBack || "#/")}" id="back-to-live">${state.historyBack ? "← 返回来源历史" : "← 返回来源榜"}</a>
          </div>
        </aside>
      </div>
    `;

    document.getElementById("back-to-live").onclick = () => {
      state.sort = "live";
      state.nav = "all";
      state.category = "";
      state.date = "";
    };

    document.getElementById("bm-btn").onclick = () => {
      toggleBookmark(item.id);
      rememberLiveItem(item);
      renderLiveDetail(item.id);
    };

    document.getElementById("add-note-btn").onclick = () => {
      const ta = document.getElementById("note-input");
      const text = ta.value.trim();
      if (!text) return;
      if (!state.notes[item.id]) state.notes[item.id] = [];
      state.notes[item.id].push({
        text,
        time: formatFullTime(new Date().toISOString()),
      });
      saveJSON("adb_notes", state.notes);
      rememberLiveItem(item);
      renderLiveDetail(item.id);
    };

    outlet.querySelectorAll("[data-del-note]").forEach((btn) => {
      btn.onclick = () => {
        state.notes[item.id].splice(Number(btn.dataset.delNote), 1);
        saveJSON("adb_notes", state.notes);
        rememberLiveItem(item);
        renderLiveDetail(item.id);
      };
    });
  }

  function render() {
    if (!state.data) return;
    renderSidebar();
    const hash = location.hash || "#/";
    const mSource = hash.match(/^#\/source\/([a-z_]+)(?:\/(\d+))?$/);
    if (mSource) {
      state.sort = "live"; state.nav = "all"; state.category = ""; state.date = ""; state.source = "";
      renderSourceHistory(mSource[1], Number(mSource[2] || 1), hash); return;
    }
    const mEntry = hash.match(/^#\/entry\/([a-z_]+)\/(.+)$/);
    if (mEntry) {
      state.sort = "live"; state.nav = "all"; state.category = ""; state.date = ""; state.source = "";
      renderSourceEntry(mEntry[1], decodeURIComponent(mEntry[2]), hash); return;
    }
    state.historyBack = "";
    const mTopic = hash.match(/^#\/topic\/(.+)$/);
    if (mTopic) {
      state.sort = "latest"; state.nav = "all";
      renderDetail(decodeURIComponent(mTopic[1]));
      return;
    }
    const mLive = hash.match(/^#\/live\/(.+)$/);
    if (mLive) {
      renderLiveDetail(decodeURIComponent(mLive[1]));
      return;
    }
    renderList();
  }

  async function boot() {
    initTheme();
    initHeaderControls();
    window.addEventListener("hashchange", render);

    try {
      const ts = Date.now();
      const [forumResp, liveResp, archiveResp] = await Promise.all([
        fetch("data/forum.json?t=" + ts),
        fetch("data/live.json?t=" + ts).catch(() => null),
        fetch("data/analyses.json?t=" + ts).catch(() => null),
      ]);
      if (!forumResp.ok) throw new Error(`HTTP ${forumResp.status}`);
      state.data = await forumResp.json();
      if (liveResp && liveResp.ok) {
        state.live = await liveResp.json();
      }
      if (archiveResp && archiveResp.ok) {
        try { state.analyses = (await archiveResp.json()).items || []; } catch {}
      }
      for (const it of allLiveItems()) {
        if (state.bookmarks.includes(it.id) || (state.notes[it.id] || []).length) rememberLiveItem(it);
      }
      render();
    } catch (err) {
      document.getElementById("main-outlet").innerHTML = `<div class="empty-msg">加载失败：${esc(err.message)}</div>`;
    }
  }

  boot();
})();

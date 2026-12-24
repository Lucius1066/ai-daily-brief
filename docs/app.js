(function () {
  const state = {
    data: null,
    live: null,
    analyses: [],
    savedLive: loadJSON("adb_saved_live", {}),
    nav: "all",
    category: "",
    source: "",
    date: "",
    sort: "latest",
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
    const t = Date.parse(isoStr);
    if (Number.isNaN(t)) return "";
    const diffMin = Math.max(0, Math.round((Date.now() - t) / 60000));
    if (diffMin < 15) return "刚刚";
    if (diffMin < 60) return `${diffMin}分钟前`;
    const diffHr = Math.round(diffMin / 60);
    if (diffHr < 24) return `${diffHr}小时前`;
    return `${Math.round(diffHr / 24)}天前`;
  }

  function formatFullTime(isoStr) {
    if (!isoStr) return "-";
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return isoStr;
    return d.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });
  }

  function formatCompactDateTime(isoStr) {
    if (!isoStr) return "-";
    const m = String(isoStr).match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (m) return `${Number(m[2])}月${Number(m[3])}日`;
    const t = Date.parse(isoStr);
    if (Number.isNaN(t)) return isoStr;
    const diffHr = (Date.now() - t) / 3600000;
    if (diffHr >= 0 && diffHr < 1) return "刚刚";
    if (diffHr >= 1 && diffHr < 24) return `${Math.round(diffHr)}小时前`;
    const d = new Date(t);
    return `${d.getMonth() + 1}月${d.getDate()}日`;
  }

  function heatClass(score) {
    const n = Number(score);
    if (Number.isNaN(n)) return "heat-num-low";
    if (n >= 72) return "heat-num-high";
    if (n >= 60) return "heat-num-mid";
    return "heat-num-low";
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

  function allLiveItems() {
    const items = new Map(Object.values(state.savedLive).map((it) => [it.id, it]));
    for (const it of state.analyses) items.set(it.id, it);
    for (const it of (state.live && state.live.items) || []) items.set(it.id, it);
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
      if (location.hash.startsWith("#/topic/") || location.hash.startsWith("#/live/")) location.hash = "#/";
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
      const isLiveNav = btn.dataset.nav === "live" && state.sort === "live";
      const isActive = isLiveNav || (state.sort !== "live" && state.sort !== "archive" && !state.category && !state.date && state.nav === btn.dataset.nav);
      btn.classList.toggle("active", isActive);
      btn.onclick = () => {
        if (btn.dataset.nav === "live") {
          state.sort = "live";
          state.nav = "all";
        } else {
          state.nav = btn.dataset.nav;
          if (state.sort === "live" || state.sort === "archive") state.sort = "latest";
        }
        state.category = "";
        state.date = "";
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

    if (state.sort === "top") {
      list.sort((a, b) => (b.heat_index || 0) - (a.heat_index || 0) || (b.source_count || 0) - (a.source_count || 0));
    } else if (state.sort === "consensus") {
      list = list.filter((t) => t.category === "consensus" || (t.source_count >= 2 && !t.pinned));
      list.sort((a, b) => (b.source_count || 0) - (a.source_count || 0));
    } else {
      list.sort((a, b) => {
        if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
        if (a.date !== b.date) return b.date.localeCompare(a.date);
        return (a.rank || 0) - (b.rank || 0);
      });
    }
    return list;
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
        const heatDisplay = t.pinned ? "—" : String(t.heat_index != null ? t.heat_index : (t.heat || "—"));
        const hClass = t.pinned ? "heat-num-low" : heatClass(t.heat_index);
        const heatTip = t.signal_text ? t.signal_text.replace(/`/g, "") : `综合热度 ${heatDisplay}/100`;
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
            <td class="num" title="${esc(heatTip)}"><span class="${hClass}">${esc(heatDisplay)}</span></td>
            <td class="num col-sources">${t.source_count || 1}</td>
            <td class="num">${esc(shortDate(t.date))}</td>
          </tr>`;
      })
      .join("");

    const showFilters = state.sort !== "categories";
    const navHtml = `
      <div class="navigation-container">
        ${showFilters && state.sort !== "live" && state.sort !== "archive" ? `<select id="cat-select" class="d-select" aria-label="板块筛选">${catOptions}</select>` : ""}
        ${showFilters ? `<select id="src-select" class="d-select" aria-label="来源筛选">${srcOptions}</select>` : ""}
        <div class="nav-tabs">
          <button class="nav-tab ${state.sort === "latest" ? "active" : ""}" data-sort="latest">最新</button>
          <button class="nav-tab ${state.sort === "live" ? "active" : ""}" data-sort="live">实时</button>
          <button class="nav-tab ${state.sort === "archive" ? "active" : ""}" data-sort="archive">已分析</button>
          <button class="nav-tab ${state.sort === "top" ? "active" : ""}" data-sort="top">热门</button>
          <button class="nav-tab ${state.sort === "consensus" ? "active" : ""}" data-sort="consensus">跨榜</button>
          <button class="nav-tab ${state.sort === "categories" ? "active" : ""}" data-sort="categories">板块</button>
        </div>
      </div>`;

    if (state.sort === "live" || state.sort === "archive") {
      const isArchive = state.sort === "archive";
      const liveData = state.live;
      let liveItems = isArchive
        ? allLiveItems().filter((it) => it.zh_summary).sort((a, b) =>
            String(b.zh_summary.updated_at || "").localeCompare(String(a.zh_summary.updated_at || "")))
        : liveData && Array.isArray(liveData.items) ? [...liveData.items] : [];
      if (state.source) {
        liveItems = liveItems.filter((it) => (it.sources || []).some((s) => s.id === state.source));
      }
      if (state.search.trim()) {
        const q = state.search.trim().toLowerCase();
        liveItems = liveItems.filter((it) => [it.title, it.summary, JSON.stringify(it.zh_summary || {})].join(" ").toLowerCase().includes(q));
      }

      const statuses = (liveData && liveData.source_status) || {};
      const totalSrc = Object.keys(statuses).length;
      const okSrc = Object.values(statuses).filter((x) => x && x.ok).length;

      const liveRows = liveItems
        .map((it) => {
          const visited = state.visited.includes(it.id) ? "visited" : "";
          const badge =
            !isArchive && it.status === "new"
              ? '<span class="badge-velocity is-new">NEW</span>'
              : !isArchive && it.status === "rising" && it.rank_delta > 0
                ? `<span class="badge-velocity is-rising">↑${it.rank_delta}</span>`
                : "";
          const avatars = (it.sources || [])
            .map((s) => `<span class="d-avatar" style="background:${esc(s.color)}" title="${esc(s.label)}">${esc(s.abbr)}</span>`)
            .join("");
          const srcLabels = (it.sources || []).map((s) => `<span class="discourse-tag">${esc(s.label)}</span>`).join("");
          const zhTag = it.zh_summary ? '<span class="discourse-tag">含中文分析</span>' : "";
          const seenTag = it.first_seen_at ? `<span class="discourse-tag">发现 ${esc(formatFullTime(it.first_seen_at))}</span>` : "";
          const heatVal = it.heat_index != null ? it.heat_index : "—";
          const hClass = heatClass(it.heat_index);
          const hd = it.heat_detail || {};
          const decayHint = hd.decay_factor != null ? `基础 ${hd.base} × 衰减 ${hd.decay_factor} (半衰期 ${hd.half_life_h}h)` : "";
          const breakdownTip = [decayHint, ...(it.signal_breakdown || [])].filter(Boolean).join(" | ");
          const pubDisplay = formatCompactDateTime(it.published_at || it.first_seen_at);
          const timeTip = `最早发布: ${formatFullTime(it.published_at)} | 首次发现: ${formatFullTime(it.first_seen_at)}`;

          return `
            <tr class="topic-list-item">
              <td class="main-link">
                <div class="link-top-line">
                  ${badge}<a class="topic-title ${visited}" href="#/live/${encodeURIComponent(it.id)}">${esc(it.title)}</a>
                </div>
                <div class="link-bottom-line">
                  ${srcLabels}
                  ${seenTag}
                  ${zhTag}
                </div>
              </td>
              <td class="posters"><div class="avatar-row">${avatars}</div></td>
              <td class="num" title="${esc(breakdownTip)}"><span class="${hClass}">${esc(heatVal)}</span></td>
              <td class="num col-sources">${it.source_count || 1}</td>
              <td class="num" title="${esc(timeTip)}">${esc(pubDisplay)}</td>
            </tr>`;
        })
        .join("");

      outlet.innerHTML = `
        ${navHtml}
        ${isArchive ? '<div class="live-meta-bar">已核实中文分析归档 · 所列热度为最近一次观测值</div>' : `        <div class="live-meta-bar">
          <span><span class="live-dot"></span>每 ${liveData ? liveData.cadence_hours || 4 : 4} 小时自动刷新 · 上次更新 ${esc(formatFullTime(liveData && liveData.generated_at))}</span>
          <span>信源健康 ${okSrc}/${totalSrc} · 热度已归一化 (0–100)</span>
        </div>`}
        ${
          liveItems.length
            ? `<table class="topic-list">
                <thead>
                  <tr>
                    <th>${isArchive ? "已分析条目（点进看原文和局限）" : "实时候选（点进看分析与引用卡片）"}</th>
                    <th class="posters"></th>
                    <th class="num" title="统一 0–100 跨榜归一化热度指数">热度</th>
                    <th class="num col-sources">榜数</th>
                    <th class="num" title="追溯到的最早真实发布时间，悬停可见首次发现时间">发布时间</th>
                  </tr>
                </thead>
                <tbody>${liveRows}</tbody>
              </table>`
            : `<div class="empty-msg">暂无实时数据</div>`
        }
      `;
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
                  <span class="discourse-tag">热度 ${esc(t.pinned ? "总览" : (t.heat_index != null ? t.heat_index : (t.heat || "—")))}</span>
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
                    <th class="num">热度</th>
                    <th class="num col-sources">榜数</th>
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
        if (state.sort === "live" || state.sort === "archive") state.nav = "all";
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
        time: new Date().toLocaleString("zh-CN", { hour12: false }),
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
    const zh = item.zh_summary;

    let zhBlock = "";
    if (zh) {
      zhBlock = `
        <h4>AI 中文摘要分析</h4>
        ${zh.tldr ? `<p>${renderInline(zh.tldr)}</p>` : ""}
        ${zh.why ? `<h4>为什么值得关注</h4><p>${renderInline(zh.why)}</p>` : ""}
        ${zh.caveats ? `<h4>关键事实与局限</h4><p>${renderInline(zh.caveats)}</p>` : ""}
      `;
    } else {
      zhBlock = `
        <h4>AI 中文摘要分析</h4>
        <div class="llm-pending-note">中文深度摘要暂为空（方案 2：预留给 Dot 定时巡检或后续 LLM 流程按 <code>${esc(item.id)}</code> 回填至 <code>data/summaries.json</code>）。</div>
        ${item.summary ? `<h4>原始摘要</h4><p>${esc(item.summary)}</p>` : ""}
      `;
    }

    const hd = item.heat_detail || {};
    const decayLine =
      hd.decay_factor != null
        ? `<li>热度计算：基础分 <strong>${esc(hd.base)}</strong> × 时间衰减 <strong>${esc(hd.decay_factor)}</strong>（渠道混合半衰期 ${esc(hd.half_life_h)}h，有效经过 ${esc(hd.effective_age_h)}h${hd.fatigue ? `，霸屏疲劳 -${esc(hd.fatigue)}` : ""}）= <strong>${esc(item.heat_index)}</strong></li>`
        : "";
    const breakdownHtml =
      (item.signal_breakdown || []).map((line) => `<li>${esc(line)}</li>`).join("") + decayLine;

    const links = item.links || [{ label: "原文链接", domain: item.domain, url: item.url, kind: "primary" }];
    const oneboxesHtml = links
      .map((lk, idx) =>
        renderOneboxCard({
          url: lk.url,
          domain: lk.domain,
          title: idx === 0 ? item.title : lk.label,
          description: idx === 0 ? item.summary : "",
          meta: idx === 0 ? (item.signal_breakdown || []).join(" · ") : lk.url,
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

    const neighbors = liveItems
      .slice(0, 12)
      .map(
        (it) =>
          `<a class="timeline-item ${it.id === item.id ? "current" : ""}" href="#/live/${encodeURIComponent(it.id)}">[${esc(it.heat_index)}] ${esc(it.title)}</a>`
      )
      .join("");

    outlet.innerHTML = `
      <div class="topic-header">
        <h1>${esc(item.title)}</h1>
        <div class="link-bottom-line">
          <span class="badge-category">
            <span class="cat-box" style="background:${esc(mainSrc.color)}"></span>
            ${isCurrent ? "实时热榜" : "历史条目（非实时排名）"}
          </span>
          ${(item.sources || []).map((s) => `<span class="discourse-tag">${esc(s.label)}</span>`).join("")}
          <span class="discourse-tag">热度指数 ${esc(item.heat_index)} / 100</span>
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
                <span>热度 <strong class="${heatClass(item.heat_index)}">${esc(item.heat_index)}</strong> / 100</span>
              </div>

              <div class="signal-kv-list">
                <span><strong>最早发布：</strong>${esc(formatFullTime(item.published_at))}</span>
                <span><strong>首次发现：</strong>${esc(formatFullTime(item.first_seen_at))}（持续 ${item.consecutive_runs || item.seen_runs || 1} 轮）</span>
                <span><strong>覆盖：</strong>${item.source_count || 1} 榜</span>
              </div>

              <div class="cooked">
                ${zhBlock}
                ${breakdownHtml ? `<h4>各榜单原始信号</h4><ul>${breakdownHtml}</ul>` : ""}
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
            <div class="timeline-label">热度指数 ${esc(item.heat_index)} / 100</div>
            <div class="timeline-counter">1 / ${notes.length + 1}</div>
            <a class="timeline-back" href="#/" id="back-to-live">← 返回实时热榜</a>
          </div>
          <div class="timeline-label">实时热榜 Top 12</div>
          <div class="timeline-list">${neighbors}</div>
        </aside>
      </div>
    `;

    document.getElementById("back-to-live").onclick = () => {
      state.sort = "live";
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
        time: new Date().toLocaleString("zh-CN", { hour12: false }),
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
    const mTopic = hash.match(/^#\/topic\/(.+)$/);
    if (mTopic) {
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

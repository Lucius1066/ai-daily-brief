(function () {
  const state = {
    data: null,
    nav: "all",
    category: null,
    source: null,
    date: null,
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

  function renderInlineMd(str) {
    return esc(str)
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  }

  function initTheme() {
    const saved = localStorage.getItem("adb_theme");
    const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    const theme = saved || (prefersDark ? "dark" : "light");
    applyTheme(theme);

    document.getElementById("theme-toggle").addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
      applyTheme(current === "dark" ? "light" : "dark");
    });
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("adb_theme", theme);
    const btn = document.getElementById("theme-toggle");
    if (btn) btn.textContent = theme === "dark" ? "☀ 浅色" : "☾ 暗色";
  }

  function getCategoryMap() {
    const map = {};
    for (const c of state.data.categories) map[c.id] = c;
    return map;
  }

  function toggleBookmark(topicId) {
    const idx = state.bookmarks.indexOf(topicId);
    if (idx >= 0) state.bookmarks.splice(idx, 1);
    else state.bookmarks.push(topicId);
    saveJSON("adb_bookmarks", state.bookmarks);
    updateCounters();
  }

  function markVisited(topicId) {
    if (!state.visited.includes(topicId)) {
      state.visited.push(topicId);
      saveJSON("adb_visited", state.visited);
    }
  }

  function updateCounters() {
    if (!state.data) return;
    const topics = state.data.topics;
    const set = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.textContent = String(val);
    };
    set("count-all", topics.length);
    set("count-consensus", topics.filter((t) => t.category === "consensus" || t.source_count >= 2).length);
    set("count-deep", topics.filter((t) => t.kind === "deep_dive").length);
    set("count-bookmarks", state.bookmarks.length);
    set("bookmark-count", state.bookmarks.length);

    const bBtn = document.getElementById("bookmark-filter-btn");
    if (bBtn) bBtn.classList.toggle("active", state.nav === "bookmarks");
  }

  function renderSidebar() {
    const topics = state.data.topics;
    const catContainer = document.getElementById("sidebar-categories");
    catContainer.innerHTML = state.data.categories
      .map((c) => {
        const count = topics.filter((t) => t.category === c.id).length;
        const active = state.category === c.id ? "active" : "";
        return `
          <button class="sidebar-item ${active}" data-cat="${esc(c.id)}">
            <span class="cat-square" style="background:${esc(c.color)}"></span>
            <span>${esc(c.name)}</span>
            <span class="nav-count">${count}</span>
          </button>`;
      })
      .join("");

    // Collect unique sources
    const srcMap = new Map();
    for (const t of topics) {
      for (const s of t.sources || []) {
        if (!srcMap.has(s.id)) srcMap.set(s.id, s);
      }
    }
    const srcContainer = document.getElementById("sidebar-sources");
    srcContainer.innerHTML = Array.from(srcMap.values())
      .map((s) => {
        const active = state.source === s.id ? "active" : "";
        return `<button class="source-chip ${active}" data-src="${esc(s.id)}">
          <span class="cat-square" style="background:${esc(s.color)};border-radius:50%"></span>${esc(s.label)}
        </button>`;
      })
      .join("");

    const dateContainer = document.getElementById("sidebar-dates");
    dateContainer.innerHTML = state.data.issues
      .map((iss) => {
        const active = state.date === iss.date ? "active" : "";
        return `
          <button class="sidebar-item ${active}" data-date="${esc(iss.date)}">
            <span class="nav-icon">◷</span>
            <span>${esc(iss.date)}</span>
            <span class="nav-count">${iss.topic_count}</span>
          </button>`;
      })
      .join("");

    document.querySelectorAll("[data-nav]").forEach((btn) => {
      btn.classList.toggle("active", !state.category && !state.date && state.nav === btn.dataset.nav);
      btn.onclick = () => {
        state.nav = btn.dataset.nav;
        state.category = null;
        state.date = null;
        goHome();
      };
    });

    catContainer.querySelectorAll("[data-cat]").forEach((btn) => {
      btn.onclick = () => {
        state.category = state.category === btn.dataset.cat ? null : btn.dataset.cat;
        state.nav = "all";
        goHome();
      };
    });

    srcContainer.querySelectorAll("[data-src]").forEach((btn) => {
      btn.onclick = () => {
        state.source = state.source === btn.dataset.src ? null : btn.dataset.src;
        goHome();
      };
    });

    dateContainer.querySelectorAll("[data-date]").forEach((btn) => {
      btn.onclick = () => {
        state.date = state.date === btn.dataset.date ? null : btn.dataset.date;
        goHome();
      };
    });

    updateCounters();
  }

  function goHome() {
    if (location.hash && location.hash !== "#/") {
      location.hash = "#/";
    } else {
      render();
    }
  }

  function getFilteredTopics() {
    let list = [...state.data.topics];

    if (state.nav === "consensus") {
      list = list.filter((t) => t.category === "consensus" || (t.source_count >= 2 && t.kind !== "digest"));
    } else if (state.nav === "deep_dive") {
      list = list.filter((t) => t.kind === "deep_dive");
    } else if (state.nav === "bookmarks") {
      list = list.filter((t) => state.bookmarks.includes(t.id) || (state.notes[t.id] && state.notes[t.id].length > 0));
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
      list = list.filter((t) => {
        const hay = `${t.title} ${t.excerpt} ${(t.tags || []).join(" ")} ${t.signal_text || ""} ${t.raw_markdown || ""}`.toLowerCase();
        return hay.includes(q);
      });
    }

    if (state.sort === "top") {
      list.sort((a, b) => (b.source_count || 0) - (a.source_count || 0) || (a.rank || 999) - (b.rank || 999));
    } else if (state.sort === "consensus") {
      list.sort((a, b) => (b.category === "consensus" ? 1 : 0) - (a.category === "consensus" ? 1 : 0) || (b.source_count || 0) - (a.source_count || 0));
    } else {
      // Latest: pinned digest first, then date desc, then rank asc
      list.sort((a, b) => {
        if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
        if (a.date !== b.date) return b.date.localeCompare(a.date);
        return (a.rank || 0) - (b.rank || 0);
      });
    }

    return list;
  }

  function renderTopicList() {
    const catMap = getCategoryMap();
    const list = getFilteredTopics();
    const main = document.getElementById("main-content");

    let banner = "";
    if (state.category && catMap[state.category]) {
      const c = catMap[state.category];
      banner = `
        <div class="cat-banner" style="border-left-color:${esc(c.color)}">
          <div>
            <h2>${esc(c.name)}</h2>
            <p>${esc(c.desc)}</p>
          </div>
          <button class="icon-btn" id="clear-cat-btn">清除筛选</button>
        </div>`;
    }

    const activeFilters = [];
    if (state.source) activeFilters.push(`信源: ${state.source}`);
    if (state.date) activeFilters.push(`日期: ${state.date}`);
    if (state.search.trim()) activeFilters.push(`搜索: "${state.search.trim()}"`);

    const rowsHtml = list.length
      ? list
          .map((t) => {
            const cat = catMap[t.category] || { name: t.category, color: "#64748b" };
            const visited = state.visited.includes(t.id) ? "visited" : "";
            const isHot = t.category === "consensus" || t.source_count >= 2;
            const starred = state.bookmarks.includes(t.id) ? "★ " : "";
            const noteCount = (state.notes[t.id] || []).length;
            const avatars = (t.sources || [])
              .map(
                (s) =>
                  `<span class="src-avatar" style="background:${esc(s.color)}" title="${esc(s.label)}">${esc(s.abbr)}</span>`
              )
              .join("");

            const tagsHtml = (t.tags || [])
              .map((tag) => `<span class="tag-pill">${esc(tag)}</span>`)
              .join("");

            return `
              <tr class="topic-row ${t.pinned ? "pinned" : ""}">
                <td class="topic-main">
                  <div class="topic-title-line">
                    ${t.pinned ? '<span class="pin-icon" title="置顶早报">📌</span>' : ""}
                    <a class="topic-link ${visited}" href="#/topic/${encodeURIComponent(t.id)}">${starred}${esc(t.title)}</a>
                    ${noteCount ? `<span class="tag-pill">📝 ${noteCount} 条笔记</span>` : ""}
                  </div>
                  <div class="topic-meta">
                    <span class="cat-badge" data-jump-cat="${esc(t.category)}">
                      <span class="cat-square" style="background:${esc(cat.color)}"></span>
                      ${esc(cat.name)}
                    </span>
                    ${tagsHtml}
                  </div>
                  ${t.excerpt ? `<p class="topic-excerpt">${esc(t.excerpt)}</p>` : ""}
                </td>
                <td class="posters-col">
                  <div class="avatar-stack">${avatars}</div>
                </td>
                <td class="num">
                  <span class="heat-value ${isHot ? "hot" : ""}">${esc(t.heat || "精选")}</span>
                </td>
                <td class="num">${t.source_count || 1} 榜</td>
                <td class="num date-cell">${esc(t.date.slice(5))}</td>
              </tr>`;
          })
          .join("")
      : "";

    main.innerHTML = `
      ${banner}
      <div class="list-controls">
        <div class="nav-pills">
          <button class="pill-btn ${state.sort === "latest" ? "active" : ""}" data-sort="latest">最新 Latest</button>
          <button class="pill-btn ${state.sort === "top" ? "active" : ""}" data-sort="top">热门 Top</button>
          <button class="pill-btn ${state.sort === "consensus" ? "active" : ""}" data-sort="consensus">跨榜优先</button>
        </div>
        <div class="stats-strip">
          <span>共 <strong>${list.length}</strong> 条话题</span>
          ${activeFilters.length ? `<span>· ${esc(activeFilters.join(" · "))}</span><button class="icon-btn" id="reset-all-btn">重置</button>` : ""}
        </div>
      </div>

      ${
        list.length
          ? `<table class="topic-list">
              <thead>
                <tr>
                  <th>主题 Topic</th>
                  <th class="posters-col">来源榜单</th>
                  <th class="num">热度信号</th>
                  <th class="num">覆盖</th>
                  <th class="num">日期</th>
                </tr>
              </thead>
              <tbody>${rowsHtml}</tbody>
            </table>`
          : `<div class="empty-state">没有匹配的话题，试试切换分类或清空搜索词。</div>`
      }
    `;

    main.querySelectorAll("[data-sort]").forEach((btn) => {
      btn.onclick = () => {
        state.sort = btn.dataset.sort;
        renderTopicList();
      };
    });

    main.querySelectorAll("[data-jump-cat]").forEach((el) => {
      el.onclick = () => {
        state.category = el.dataset.jumpCat;
        renderSidebar();
        renderTopicList();
      };
    });

    const clearCat = document.getElementById("clear-cat-btn");
    if (clearCat) {
      clearCat.onclick = () => {
        state.category = null;
        renderSidebar();
        renderTopicList();
      };
    }

    const resetBtn = document.getElementById("reset-all-btn");
    if (resetBtn) {
      resetBtn.onclick = () => {
        state.nav = "all";
        state.category = null;
        state.source = null;
        state.date = null;
        state.search = "";
        document.getElementById("search-input").value = "";
        renderSidebar();
        renderTopicList();
      };
    }
  }

  function renderTopicDetail(topicId) {
    const topic = state.data.topics.find((t) => t.id === topicId);
    const main = document.getElementById("main-content");
    if (!topic) {
      main.innerHTML = `<div class="empty-state">未找到该话题。<br/><br/><a class="back-btn" href="#/">← 返回话题列表</a></div>`;
      return;
    }

    markVisited(topic.id);
    const catMap = getCategoryMap();
    const cat = catMap[topic.category] || { name: topic.category, color: "#64748b" };
    const leadSource = (topic.sources && topic.sources[0]) || { abbr: "AI", label: "Brief", color: "#0088cc" };
    const isBookmarked = state.bookmarks.includes(topic.id);
    const sameDayTopics = state.data.topics.filter((t) => t.date === topic.date);

    let bodyBlocks = "";
    if (topic.kind === "digest") {
      const bullets = (topic.bullets || []).map((b) => `<li>${renderInlineMd(b)}</li>`).join("");
      const deepCards = sameDayTopics
        .filter((t) => t.kind === "deep_dive")
        .map(
          (t) =>
            `<a class="link-card" href="#/topic/${encodeURIComponent(t.id)}">✦ ${esc(t.title)}</a>`
        )
        .join("");

      bodyBlocks = `
        <div class="field-block">
          <h3>今日核心脉络</h3>
          <p>${renderInlineMd(topic.excerpt)}</p>
        </div>
        ${bullets ? `<div class="field-block"><h3>今日总览</h3><ul class="digest-bullets">${bullets}</ul></div>` : ""}
        ${deepCards ? `<div class="field-block"><h3>本期精选深挖直达</h3><div class="link-cards">${deepCards}</div></div>` : ""}
      `;
    } else {
      const fieldOrder = ["来源与信号", "是什么", "为什么值得关注", "关键事实与局限", "速览要点"];
      const fields = topic.fields || {};
      bodyBlocks = fieldOrder
        .filter((k) => fields[k])
        .map(
          (k) => `
          <div class="field-block">
            <h3>${esc(k)}</h3>
            <p>${renderInlineMd(fields[k])}</p>
          </div>`
        )
        .join("");
    }

    const linkCards = (topic.links || [])
      .map(
        (lk) =>
          `<a class="link-card" href="${esc(lk.url)}" target="_blank" rel="noopener">↗ ${esc(lk.label)}</a>`
      )
      .join("");

    const notes = state.notes[topic.id] || [];
    const notesHtml = notes
      .map(
        (n, idx) => `
        <div class="note-item">
          <div class="note-item-head">
            <span><strong>我的阅读笔记</strong> · ${esc(n.time)}</span>
            <button class="icon-btn" data-del-note="${idx}" style="height:24px;font-size:11px;padding:0 8px;">删除</button>
          </div>
          <div>${renderInlineMd(n.text)}</div>
        </div>`
      )
      .join("");

    const relatedHtml = sameDayTopics
      .map(
        (t) =>
          `<a class="related-link ${t.id === topic.id ? "current" : ""}" href="#/topic/${encodeURIComponent(t.id)}">${
            t.pinned ? "📌 " : ""
          }${esc(t.title)}</a>`
      )
      .join("");

    main.innerHTML = `
      <div class="thread-topbar">
        <a class="back-btn" href="#/">← 返回话题列表</a>
        <div style="display:flex;gap:8px;">
          <button class="icon-btn ${isBookmarked ? "active" : ""}" id="detail-bookmark-btn">
            ${isBookmarked ? "★ 已收藏" : "☆ 收藏此帖"}
          </button>
          <a class="icon-btn" href="${esc(state.data.site.discussions_url)}" target="_blank" rel="noopener">在 Discussions 讨论 ↗</a>
        </div>
      </div>

      <div class="thread-header">
        <h1>${esc(topic.title)}</h1>
        <div class="topic-meta">
          <span class="cat-badge">
            <span class="cat-square" style="background:${esc(cat.color)}"></span>
            ${esc(cat.name)}
          </span>
          ${(topic.tags || []).map((tag) => `<span class="tag-pill">${esc(tag)}</span>`).join("")}
          <span class="tag-pill">期号 ${esc(topic.date)}</span>
        </div>
      </div>

      <div class="thread-layout">
        <div>
          <article class="discourse-post">
            <div>
              <div class="post-avatar-lg" style="background:${esc(leadSource.color)}" title="${esc(leadSource.label)}">${esc(leadSource.abbr)}</div>
            </div>
            <div>
              <div class="post-header-row">
                <div>
                  <span class="post-author">AI Research Agent</span>
                  <span>来源：${(topic.sources || []).map((s) => esc(s.label)).join(" · ")}</span>
                </div>
                <span>${esc(topic.date)} · #1</span>
              </div>

              <div class="post-body-card">
                ${bodyBlocks}
                ${linkCards ? `<div><div class="aside-title" style="margin-bottom:6px;">原始出处与社区讨论</div><div class="link-cards">${linkCards}</div></div>` : ""}
              </div>

              <div class="post-actions">
                <button class="icon-btn ${isBookmarked ? "active" : ""}" id="post-bookmark-btn">
                  ${isBookmarked ? "★ 已加入收藏" : "☆ 收藏"}
                </button>
                <a class="icon-btn" href="https://github.com/${esc(state.data.site.repo)}/blob/main/docs/posts/${esc(topic.date)}.md" target="_blank" rel="noopener">查看原始 Markdown</a>
              </div>
            </div>
          </article>

          <section class="note-section">
            <h3>阅读笔记与追问记录（保存在本地浏览器，${notes.length} 条）</h3>
            ${notesHtml || '<p style="font-size:13px;color:var(--text-muted);margin:0 0 12px;">暂无笔记。你可以在下面记录想法，或者把想让 Dot 继续深挖的问题记在这里。</p>'}
            <div class="note-composer">
              <textarea id="note-textarea" placeholder="写下你的批注、质疑点或后续研究备忘..."></textarea>
              <div class="note-composer-bar">
                <span style="font-size:12px;color:var(--text-light);">支持 **加粗**、&#96;代码&#96; 与 [链接](url)</span>
                <button class="primary-btn" id="save-note-btn">保存笔记</button>
              </div>
            </div>
          </section>
        </div>

        <aside class="thread-aside">
          <div class="aside-title">同日早报 (${esc(topic.date)})</div>
          ${relatedHtml}
        </aside>
      </div>
    `;

    const bindBookmark = (btnId) => {
      const el = document.getElementById(btnId);
      if (el) {
        el.onclick = () => {
          toggleBookmark(topic.id);
          renderTopicDetail(topic.id);
        };
      }
    };
    bindBookmark("detail-bookmark-btn");
    bindBookmark("post-bookmark-btn");

    document.getElementById("save-note-btn").onclick = () => {
      const ta = document.getElementById("note-textarea");
      const text = ta.value.trim();
      if (!text) return;
      if (!state.notes[topic.id]) state.notes[topic.id] = [];
      state.notes[topic.id].push({
        text,
        time: new Date().toLocaleString("zh-CN", { hour12: false }),
      });
      saveJSON("adb_notes", state.notes);
      renderTopicDetail(topic.id);
    };

    main.querySelectorAll("[data-del-note]").forEach((btn) => {
      btn.onclick = () => {
        const idx = Number(btn.dataset.delNote);
        state.notes[topic.id].splice(idx, 1);
        saveJSON("adb_notes", state.notes);
        renderTopicDetail(topic.id);
      };
    });
  }

  function render() {
    if (!state.data) return;
    renderSidebar();
    const hash = location.hash || "#/";
    const m = hash.match(/^#\/topic\/(.+)$/);
    if (m) {
      renderTopicDetail(decodeURIComponent(m[1]));
    } else {
      renderTopicList();
    }
  }

  async function boot() {
    initTheme();

    const searchInput = document.getElementById("search-input");
    searchInput.addEventListener("input", (e) => {
      state.search = e.target.value;
      if (location.hash && location.hash.startsWith("#/topic/")) {
        location.hash = "#/";
      } else {
        renderTopicList();
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && document.activeElement !== searchInput && document.activeElement.tagName !== "TEXTAREA") {
        e.preventDefault();
        searchInput.focus();
      }
    });

    document.getElementById("bookmark-filter-btn").addEventListener("click", () => {
      state.nav = state.nav === "bookmarks" ? "all" : "bookmarks";
      state.category = null;
      goHome();
    });

    window.addEventListener("hashchange", render);

    try {
      const resp = await fetch("data/forum.json?t=" + Date.now());
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      state.data = await resp.json();
      render();
    } catch (err) {
      document.getElementById("main-content").innerHTML = `<div class="empty-state">加载论坛数据失败：${esc(err.message)}</div>`;
    }
  }

  boot();
})();

const $ = (id) => document.getElementById(id);

const STATUS = {
  queued: { text: "排队中", cls: "running" },
  running: { text: "生成中", cls: "running" },
  succeeded: { text: "已完成", cls: "ok" },
  failed: { text: "生成失败", cls: "bad" },
  unknown: { text: "未生成", cls: "" },
};

const CHART_BARS = [
  [38, 62, 45, 78, 56, 88, 70],
  [52, 44, 68, 58, 82, 64, 90],
  [30, 48, 72, 55, 68, 86, 60],
];

const state = {
  cities: [],
  favorites: [],
  reports: [],
  reportsLoaded: false,
  historyOpen: false,
  reportsPromise: null,
  genCity: "",
  genType: "daily",
  genTemplate: null,
  formatEdited: false,
};

function escapeHTML(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => el.classList.remove("show"), 2600);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error((data && (data.detail || data.message)) || `请求失败（${response.status}）`);
  }
  return data;
}

function reportTitle(item) {
  if (item.title) return item.title;
  const kind =
    item.report_type === "weekly"
      ? "周报"
      : item.report_type === "custom"
        ? "分析报告"
        : "日报";
  return `${item.city || ""}环境空气质量${kind}`;
}

function reportPeriod(item) {
  if (item.report_type === "weekly" && item.start_date) {
    return `${item.start_date} ~ ${item.end_date || item.date || ""}`;
  }
  return item.date || "";
}

function shortPeriod(item) {
  if (item.report_type === "weekly" && item.start_date) {
    const end = item.end_date || item.date || "";
    return `${item.start_date.slice(5)} ~ ${end.slice(5)}`;
  }
  return String(item.date || "").slice(5);
}

function paperHTML(title, index, compact) {
  const bars = CHART_BARS[index % CHART_BARS.length];
  const chart = compact
    ? ""
    : `<span class="wb-mini-chart">${bars.map((h) => `<i style="height:${h}%"></i>`).join("")}</span>`;
  return `
    <span class="wb-paper">
      <span class="wb-paper-title">${escapeHTML(title)}</span>
      <span class="wb-line head w70"></span>
      <span class="wb-line w95"></span>
      <span class="wb-line w88"></span>
      ${chart}
      <span class="wb-line w80"></span>
      <span class="wb-line w95"></span>
      <span class="wb-line w60"></span>
    </span>`;
}

function favorites() {
  return state.favorites.filter((city) => state.cities.includes(city));
}

function loadFavorites() {
  let saved = null;
  try {
    saved = JSON.parse(localStorage.getItem("wb.favorites") || "null");
  } catch (err) {
    saved = null;
  }
  if (Array.isArray(saved)) {
    state.favorites = saved.filter(
      (city) => typeof city === "string" && state.cities.includes(city)
    );
  } else {
    state.favorites = state.cities.slice(0, 2);
  }
}

function saveFavorites() {
  localStorage.setItem("wb.favorites", JSON.stringify(state.favorites));
}

function toggleFavorite(city) {
  if (state.favorites.includes(city)) {
    state.favorites = state.favorites.filter((item) => item !== city);
  } else {
    state.favorites.push(city);
  }
  saveFavorites();
  renderTemplates();
  renderFavorites();
}

function openTemplate(city, type = "daily") {
  openGenerate(city, type);
}

function plainOutline(framework) {
  return String(framework || "")
    .split("\n")
    .filter((line) => !/^#\s+/.test(line.trim()))
    .map((line) => line.replace(/^#{2,6}\s+/, ""))
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function formatText() {
  const words = $("genWords").value;
  const style = $("genStyle").value;
  const layout = $("genLayout").value;
  const output = $("genOutput").value;
  const kind = state.genType === "weekly" ? "周报" : "日报";
  return [
    `按${kind}模板排版，语言专业、简洁；数值与统计档案一致，推断注明依据。正文篇幅约${words}字，数据口径、单位及时间范围保持一致。`,
    `输出格式：${output === "pdf" ? "PDF（.pdf）" : "Word（.docx）"}。`,
    `语言风格：${style}。`,
    `文档版式：${layout}。`,
  ].join("\n");
}

function today() {
  const now = new Date();
  return [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, "0"),
    String(now.getDate()).padStart(2, "0"),
  ].join("-");
}

function updateGenCounts() {
  $("genOutlineCount").textContent = $("genOutline").value.length;
  $("genFormatCount").textContent = $("genFormat").value.length;
}

function openGenerate(city, type = "daily") {
  state.genCity = city;
  state.genType = type;
  state.formatEdited = false;
  $("genError").textContent = "";
  $("genModal").hidden = false;
  $("genMask").classList.add("show");
  $("genSubmit").disabled = false;
  $("genSubmit").textContent = "生成报告 →";
  $("genCity").innerHTML = state.cities
    .map((item) => `<option value="${escapeHTML(item)}">${escapeHTML(item)}</option>`)
    .join("");
  $("genCity").value = city;
  const weekly = type === "weekly";
  $("genDateWrap").hidden = weekly;
  $("genRangeWrap").hidden = !weekly;
  loadGenerate(city, type);
}

async function loadGenerate(city, type = "daily") {
  state.genCity = city;
  state.genType = type;
  const weekly = type === "weekly";
  try {
    const template = await api(
      `/api/template?city=${encodeURIComponent(city)}&report_type=${weekly ? "weekly" : "daily"}`
    );
    state.genTemplate = template;
    $("genTitle").textContent = `生成${template.title}`;
    $("genOutline").value = plainOutline(template.framework_text);
    const [min, max] = template.date_range || [];
    const wordsEl = $("genWords");
    const wanted = String(template.word_limit || (weekly ? 3000 : 1500));
    if ([...wordsEl.options].some((option) => option.value === wanted)) {
      wordsEl.value = wanted;
    }
    const applyRange = (el, value) => {
      if (!min || !max) return;
      el.min = min;
      el.max = max;
      if (!el.value || el.value < min || el.value > max) {
        el.value = value >= min && value <= max ? value : max;
      }
    };
    if (weekly) {
      const [start, end] = template.default_period || [];
      applyRange($("genStart"), start || max);
      applyRange($("genEnd"), end || max);
    } else {
      applyRange($("genDate"), today());
    }
    if (!state.formatEdited) {
      $("genFormat").value = formatText();
    }
    updateGenCounts();
  } catch (err) {
    $("genError").textContent = err.message;
  }
}

function closeGenerate() {
  $("genModal").hidden = true;
  $("genMask").classList.remove("show");
}

async function submitGenerate() {
  const outline = $("genOutline").value.trim();
  const format = $("genFormat").value.trim();
  const city = $("genCity").value || state.genCity;
  const weekly = state.genType === "weekly";
  const kindLabel = weekly ? "周报" : "日报";
  const date = $("genDate").value;
  const start = $("genStart").value;
  const end = $("genEnd").value;
  if (!outline) {
    $("genError").textContent = "请先填写大纲内容要求";
    return;
  }
  if (weekly && (!start || !end)) {
    $("genError").textContent = "请选择统计开始和结束日期";
    return;
  }
  if (weekly && start > end) {
    $("genError").textContent = "统计开始日期不能晚于结束日期";
    return;
  }
  if (!weekly && !date) {
    $("genError").textContent = "请选择分析日期";
    return;
  }
  const btn = $("genSubmit");
  btn.disabled = true;
  btn.textContent = "正在打开对话…";
  $("genError").textContent = "";
  const title = state.genTemplate?.title || `${city}环境空气质量${kindLabel}`;
  const words = Number($("genWords").value) || (weekly ? 3000 : 1500);
  const exportFormat = $("genOutput").value || "word";
  const exportLabel = exportFormat === "pdf" ? "PDF（.pdf）" : "Word（.docx）";
  const head = weekly
    ? `请生成《${title}》，报告类型：周报，城市：${city}，统计周期：${start} 至 ${end}。`
    : `请生成《${title}》，报告类型：日报，城市：${city}，日期：${date}。`;
  const args = weekly
    ? `report_type=weekly，start_date=${start}，end_date=${end}`
    : `report_type=daily，date=${date}`;
  const prompt = [
    head,
    `【生成参数】${args}`,
    "",
    "【大纲内容要求】",
    outline,
    "",
    "【报告格式要求】",
    format,
    "",
    `正文篇幅约 ${words} 字。`,
    `【导出格式】${exportLabel}（export_format=${exportFormat}），请按此格式生成。`,
  ].join("\n");
  try {
    const data = await api("/api/chat/sessions", { method: "POST" });
    sessionStorage.setItem(
      `wb.pending.${data.session_id}`,
      JSON.stringify({ prompt, kind: "report" })
    );
    window.location.href = data.url;
  } catch (err) {
    btn.disabled = false;
    btn.textContent = "生成报告 →";
    $("genError").textContent = err.message;
  }
}

function renderFavorites() {
  const grid = $("favoriteGrid");
  const list = favorites();
  grid.innerHTML = "";
  $("favEmpty").hidden = list.length > 0;
  list.forEach((city, index) => {
    const card = document.createElement("div");
    card.className = "wb-fav-card";
    card.tabIndex = 0;
    card.setAttribute("role", "button");
    card.dataset.city = city;
    card.innerHTML = `
      <button class="wb-fav-remove" type="button" data-remove="${escapeHTML(city)}" aria-label="取消收藏">×</button>
      ${paperHTML(`${city}环境空气质量日报`, index + 1, true)}
      <span class="wb-tpl-meta"><span class="wb-doc">▤</span>${escapeHTML(city)}空气质量日报</span>`;
    card.addEventListener("click", (event) => {
      if (event.target.closest("[data-remove]")) return;
      openTemplate(city);
    });
    card.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openTemplate(city);
      }
    });
    card.querySelector("[data-remove]").addEventListener("click", (event) => {
      event.stopPropagation();
      toggleFavorite(city);
      toast(`已取消收藏 ${city}`);
    });
    grid.appendChild(card);
  });
}

function templateEntries() {
  const entries = [];
  state.cities.forEach((city) => {
    entries.push({
      city,
      type: "daily",
      title: `${city}环境空气质量日报`,
    });
  });
  state.cities.forEach((city) => {
    entries.push({
      city,
      type: "weekly",
      title: `${city}环境空气质量周报`,
    });
  });
  return entries;
}

function renderTemplates() {
  const grid = $("templateGrid");
  const keyword = ($("tplSearch").value || "").trim().toLowerCase();
  const list = templateEntries().filter((entry) => {
    if (!keyword) return true;
    return entry.title.toLowerCase().includes(keyword);
  });
  grid.innerHTML = "";
  if (!list.length) {
    const empty = document.createElement("p");
    empty.className = "wb-empty";
    empty.textContent = keyword ? `没有匹配「${keyword}」的模板` : "暂无可用模板";
    grid.appendChild(empty);
    return;
  }
  list.forEach((entry, index) => {
    const { city, type, title } = entry;
    const weekly = type === "weekly";
    const card = document.createElement("div");
    card.className = "wb-tpl";
    card.tabIndex = 0;
    card.setAttribute("role", "button");
    card.setAttribute("aria-label", `使用模板 ${title}`);
    card.dataset.city = city;
    card.dataset.kind = type;
    const fav = !weekly && state.favorites.includes(city);
    const favButton = weekly
      ? ""
      : `<button class="wb-fav-toggle${fav ? " on" : ""}" type="button" data-fav="${escapeHTML(city)}" aria-label="收藏模板">${fav ? "★" : "☆"}</button>`;
    card.innerHTML = `
      ${favButton}
      ${paperHTML(title, index, false)}
      <span class="wb-tpl-meta"><span class="wb-doc">▤</span>${escapeHTML(title)}</span>`;
    card.addEventListener("click", (event) => {
      if (event.target.closest("[data-fav]")) return;
      openTemplate(city, type);
    });
    card.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openTemplate(city, type);
      }
    });
    const favEl = card.querySelector("[data-fav]");
    if (favEl) {
      favEl.addEventListener("click", (event) => {
        event.stopPropagation();
        toggleFavorite(city);
      });
    }
    grid.appendChild(card);
  });
}

function sessionSidebarHTML() {
  if (!state.reportsLoaded) {
    return '<div class="wb-session-empty">加载中…</div>';
  }
  if (!state.reports.length) {
    return '<div class="wb-session-empty">还没有历史会话</div>';
  }
  return state.reports
    .slice(0, 8)
    .map((item) => {
      const status = STATUS[item.status] || STATUS.unknown;
      return `
        <div class="wb-session-row">
          <button class="wb-session" type="button" data-report="${escapeHTML(item.id)}"${
            item.session_id ? ` data-session="${escapeHTML(item.session_id)}"` : ""
          } title="${escapeHTML(reportTitle(item))}">
            ${escapeHTML(item.city || item.title || "")} · ${escapeHTML(shortPeriod(item))}
            <em>${escapeHTML(status.text)}</em>
          </button>
          <button class="wb-session-del" type="button" data-delete="${escapeHTML(item.id)}"
            data-session="${escapeHTML(item.session_id || "")}" title="删除会话" aria-label="删除会话">×</button>
        </div>`;
    })
    .join("");
}

function renderHistoryList() {
  $("historyList").innerHTML = sessionSidebarHTML();
}

function renderReportDrawer() {
  const list = $("reportList");
  $("drawerCount").textContent = state.reportsLoaded ? `${state.reports.length} 份` : "";
  if (!state.reportsLoaded) {
    list.innerHTML = '<div class="wb-drawer-empty">加载中…</div>';
    return;
  }
  if (!state.reports.length) {
    list.innerHTML = '<div class="wb-drawer-empty">还没有报告。<br>点「新建对话」在问答里生成第一份报告。</div>';
    return;
  }
  list.innerHTML = state.reports
    .map((item) => {
      const status = STATUS[item.status] || STATUS.unknown;
      const meta = [item.city, reportPeriod(item)].filter(Boolean).join(" · ");
      return `
        <div class="wb-report-row">
          <button class="wb-report-item" type="button" data-report="${escapeHTML(item.id)}"${
            item.session_id ? ` data-session="${escapeHTML(item.session_id)}"` : ""
          }>
            <b>${escapeHTML(reportTitle(item))}</b>
            <p>
              <span>${escapeHTML(meta)}</span>
              <span class="wb-tag ${status.cls}">${escapeHTML(status.text)}</span>
              ${item.word_count ? `<span>${item.word_count} 字</span>` : ""}
              <span>${escapeHTML(item.created_at || "")}</span>
            </p>
          </button>
          <button class="wb-report-del" type="button" data-delete="${escapeHTML(item.id)}"
            data-session="${escapeHTML(item.session_id || "")}" title="删除报告" aria-label="删除报告">×</button>
        </div>`;
    })
    .join("");
}

async function loadReports(force = false) {
  if (state.reportsLoaded && !force) return state.reports;
  if (state.reportsPromise) return state.reportsPromise;
  state.reportsPromise = api("/api/reports")
    .then((data) => {
      state.reports = Array.isArray(data.reports) ? data.reports : [];
      state.reportsLoaded = true;
      renderHistoryList();
      renderReportDrawer();
      return state.reports;
    })
    .catch((err) => {
      state.reportsLoaded = true;
      state.reports = [];
      renderHistoryList();
      renderReportDrawer();
      toast(`历史会话加载失败：${err.message}`);
      return [];
    })
    .finally(() => {
      state.reportsPromise = null;
    });
  return state.reportsPromise;
}

function goReport(button) {
  const session = button.dataset.session;
  window.location.href = session
    ? `/chat?c=${encodeURIComponent(session)}`
    : `/chat/${encodeURIComponent(button.dataset.report)}`;
}

async function deleteReport(button) {
  const id = button.dataset.delete;
  if (!id) return;
  const hasSession = !!button.dataset.session;
  button.disabled = true;
  try {
    await api(`/api/reports/${encodeURIComponent(id)}`, { method: "DELETE" });
    state.reports = state.reports.filter((item) => item.id !== id);
    renderHistoryList();
    renderReportDrawer();
    toast(hasSession ? "已删除会话" : "已删除报告");
  } catch (err) {
    button.disabled = false;
    toast(err.message);
  }
}

function setHistoryOpen(open) {
  state.historyOpen = open;
  $("historyToggle").setAttribute("aria-expanded", String(open));
  $("historyList").hidden = !open;
  if (open) loadReports();
}

async function openDrawer() {
  $("reportDrawer").classList.add("open");
  $("reportDrawer").setAttribute("aria-hidden", "false");
  $("drawerMask").classList.add("show");
  renderReportDrawer();
  await loadReports();
}

function closeDrawer() {
  $("reportDrawer").classList.remove("open");
  $("reportDrawer").setAttribute("aria-hidden", "true");
  $("drawerMask").classList.remove("show");
}

function switchTab(tab) {
  document.querySelectorAll(".wb-tab").forEach((el) => {
    const active = el.dataset.tab === tab;
    el.classList.toggle("active", active);
    el.setAttribute("aria-selected", String(active));
  });
  $("templatesView").hidden = tab !== "templates";
  $("outlineView").hidden = tab !== "outline";
}

function bindEvents() {
  $("newChatBtn").addEventListener("click", () => {
    window.location.href = "/chat";
  });
  $("goNewBtn").addEventListener("click", () => {
    window.location.href = "/new";
  });
  $("myReportsBtn").addEventListener("click", openDrawer);
  $("drawerClose").addEventListener("click", closeDrawer);
  $("drawerMask").addEventListener("click", closeDrawer);

  $("genClose").addEventListener("click", closeGenerate);
  $("genCancel").addEventListener("click", closeGenerate);
  $("genMask").addEventListener("click", closeGenerate);
  $("genSubmit").addEventListener("click", submitGenerate);
  $("genCity").addEventListener("change", (event) => {
    state.formatEdited = false;
    loadGenerate(event.target.value, state.genType);
  });
  $("genOutline").addEventListener("input", updateGenCounts);
  $("genFormat").addEventListener("input", () => {
    state.formatEdited = true;
    updateGenCounts();
  });
  ["genOutput", "genStyle", "genLayout", "genWords"].forEach((id) => {
    $(id).addEventListener("change", () => {
      if (state.formatEdited) return;
      $("genFormat").value = formatText();
      updateGenCounts();
    });
  });
  document.querySelectorAll(".wb-gen-ai").forEach((button) => {
    button.addEventListener("click", () => toast("AI帮我优化暂未开放"));
  });

  $("historyToggle").addEventListener("click", () => setHistoryOpen(!state.historyOpen));

  $("historyList").addEventListener("click", (event) => {
    const del = event.target.closest("[data-delete]");
    if (del) {
      deleteReport(del);
      return;
    }
    const button = event.target.closest("[data-report]");
    if (button) goReport(button);
  });

  $("reportList").addEventListener("click", (event) => {
    const del = event.target.closest("[data-delete]");
    if (del) {
      deleteReport(del);
      return;
    }
    const button = event.target.closest("[data-report]");
    if (button) goReport(button);
  });

  document.querySelectorAll(".wb-tab").forEach((tab) => {
    tab.addEventListener("click", () => switchTab(tab.dataset.tab));
  });

  $("tplSearch").addEventListener("input", renderTemplates);

  window.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if (!$("genModal").hidden) {
      closeGenerate();
      return;
    }
    closeDrawer();
  });
}

async function init() {
  bindEvents();
  try {
    const template = await api("/api/template");
    state.cities = Array.isArray(template.cities) ? template.cities : [];
  } catch (err) {
    state.cities = [];
    toast(`报表服务不可用：${err.message}`);
  }
  loadFavorites();
  renderTemplates();
  renderFavorites();

  const params = new URLSearchParams(window.location.search);
  if (params.get("history") === "1") setHistoryOpen(true);
  else loadReports();
}

init();

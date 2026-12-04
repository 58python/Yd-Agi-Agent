const $ = (id) => document.getElementById(id);

const STATUS_TEXT = {
  queued: "排队中",
  running: "执行中",
  succeeded: "已完成",
  failed: "执行失败",
  unknown: "未知",
};

const STATUS_CLASS = {
  queued: "running",
  running: "running",
  succeeded: "ok",
  failed: "bad",
  unknown: "idle",
};

const CHART_LABELS = {
  hourly_pm25: "报告日 PM2.5 逐小时过程",
  pm_trend: "近 7 日 PM2.5 / PM10 趋势",
  six_params_ratio: "六参数占标率对比",
  station_pm25: "站点 PM2.5 排名",
};

const STEPS = [
  {
    key: "fetch",
    title: "数据取数",
    desc: (p) => (p.mcp_calls ? `已调用 ${p.mcp_calls} 次数据工具` : "等待拉取监测数据"),
  },
  {
    key: "stats",
    title: "统计汇总",
    desc: (p) => (p.has_stats ? "统计结果已生成" : "等待统计六参数与站点数据"),
  },
  {
    key: "chapters",
    title: "逐章撰写",
    desc: (p) => `已完成 ${p.chapters || 0} / ${p.chapters_total || 0} 章`,
  },
  {
    key: "assemble",
    title: "文档排版",
    desc: (p) => (p.has_pdf ? "PDF 与预览已就绪" : p.has_docx && p.has_preview ? "Word 与预览已就绪" : "等待组装交付文档"),
  },
];

const state = {
  mode: "report",
  id: null,
  sessionId: null,
  detail: null,
  timer: null,
  pollErrors: 0,
  built: false,
  panelOpen: false,
  tab: "preview",
  chapterOpen: false,
  panelSig: "",
  previewLoaded: false,
  autoOpened: false,
  chatLoaded: false,
  chatPending: false,
  chatAbort: null,
  cities: [],
  dateMin: "",
  dateMax: "",
  reportId: null,
  reportDetail: null,
  reportTimer: null,
  reportPollErrors: 0,
  live: null,
  liveTimer: null,
  liveErrors: 0,
  liveCollapsedOnce: false,
  liveStructSig: "",
  liveDoneSig: "",
  liveDraftSig: "",
  liveReveal: null,
  liveRaf: null,
  taskOpen: new Set(),
  taskSig: "",
  taskCollapsedOnce: false,
};

function toast(message, bad = false) {
  const el = $("toast");
  el.textContent = message;
  el.classList.toggle("bad", bad);
  el.classList.add("show");
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => el.classList.remove("show"), 3600);
}

function escapeHTML(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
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

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let data = null;
  try {
    data = await response.json();
  } catch (err) {
    data = null;
  }
  if (!response.ok) {
    const detail = data && (data.detail || data.message);
    throw new Error(detail || `请求失败（${response.status}）`);
  }
  return data;
}

function reportIdFromPath() {
  const match = window.location.pathname.match(/^\/chat\/([0-9A-Za-z_-]{4,64})$/);
  if (match) return match[1];
  const query = new URLSearchParams(window.location.search).get("report");
  return query && /^[0-9A-Za-z_-]{4,64}$/.test(query) ? query : null;
}

function generalSessionFromQuery() {
  const query = new URLSearchParams(window.location.search).get("c");
  return query && /^[0-9A-Za-z_-]{4,64}$/.test(query) ? query : null;
}

function fileUrl(path) {
  return `/files/${state.id}/${String(path).replace(/^\/+/, "")}`;
}

function doneFlags(detail) {
  const p = detail.progress || {};
  const total = p.chapters_total || 0;
  const done = [
    !!p.mcp_calls,
    !!p.has_stats,
    total > 0 && p.chapters >= total,
    !!p.has_docx && !!p.has_preview,
  ];
  if (detail.status === "succeeded") done.fill(true);
  return done;
}

function isBusy(status) {
  return status === "queued" || status === "running";
}

/* ---------------------------------------------------------------- new chat */

function localDate() {
  const now = new Date();
  return [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, "0"),
    String(now.getDate()).padStart(2, "0"),
  ].join("-");
}

function defaultReportDate() {
  const today = localDate();
  if (state.dateMax && today > state.dateMax) return state.dateMax;
  if (state.dateMin && today < state.dateMin) return state.dateMin;
  return today;
}

async function initNewChat() {
  $("statusPill").hidden = true;
  $("panelToggle").hidden = true;
  $("composer").hidden = true;
  $("reportTitle").textContent = "小合";
  $("reportMeta").textContent = "空气质量智能报表助手";
  document.title = "新建对话 · 小合";
  setPanel(false);
  $("panelExpand").hidden = true;
  $("threadInner").classList.add("landing-inner");

  $("threadInner").innerHTML = `
    <section class="landing">
      <h2 class="landing-hero">小合，随时开工 <span>⚡</span></h2>
      <p class="landing-sub">空气质量问答、监测数据解读、日报与周报生成，都可以直接说。</p>
      <form class="landing-box" id="landingForm" autocomplete="off">
        <textarea id="landingInput" rows="2" placeholder="问我任何问题，例如：长沙今天空气质量怎么样？"></textarea>
        <div class="landing-foot">
          <span class="landing-hint" id="landingHint">支持日常问答与报告生成</span>
          <button id="landingSend" class="landing-send" type="submit" aria-label="发送" disabled>
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="currentColor" d="M12 4a1 1 0 0 1 1 1v11.6l3.3-3.3a1 1 0 1 1 1.4 1.4l-5 5a1 1 0 0 1-1.4 0l-5-5a1 1 0 1 1 1.4-1.4L11 16.6V5a1 1 0 0 1 1-1Z"/></svg>
          </button>
        </div>
      </form>
      <div class="landing-chips" id="landingChips"></div>
      <p class="landing-tip">报告生成是小合的一项技能，说出城市和日期即可；也可以在「智能报告」里套用模板。</p>
    </section>`;

  try {
    const tpl = await api("/api/template");
    state.cities = Array.isArray(tpl.cities) ? tpl.cities : [];
    const [min, max] = tpl.date_range || [];
    state.dateMin = min || "";
    state.dateMax = max || "";
    $("landingChips").innerHTML =
      state.cities
        .map(
          (city) =>
            `<button class="landing-chip" type="button" data-landing-city="${escapeHTML(city)}"><span>▤</span>${escapeHTML(city)}空气质量日报</button>`
        )
        .join("") +
      state.cities
        .map(
          (city) =>
            `<button class="landing-chip" type="button" data-landing-weekly="${escapeHTML(city)}"><span>▤</span>${escapeHTML(city)}空气质量周报</button>`
        )
        .join("") +
      '<a class="landing-chip" href="/?history=1"><span>◷</span>历史报告</a>';
    $("landingInput").focus();
  } catch (err) {
    $("landingChips").innerHTML = '<span class="landing-tip">报表服务暂不可用</span>';
    toast(err.message, true);
  }

  $("landingForm").addEventListener("submit", (event) => {
    event.preventDefault();
    startLandingChat();
  });
  $("landingInput").addEventListener("input", () => {
    $("landingSend").disabled = !$("landingInput").value.trim();
  });
  $("landingInput").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      startLandingChat();
    }
  });
  $("landingChips").addEventListener("click", (event) => {
    const weekly = event.target.closest("[data-landing-weekly]");
    if (weekly) {
      startLandingWeekly(weekly.dataset.landingWeekly);
      return;
    }
    const chip = event.target.closest("[data-landing-city]");
    if (chip) startLandingChat(chip.dataset.landingCity);
  });
}

function enterGeneralShell() {
  state.mode = "general";
  state.built = false;
  state.reportId = null;
  state.reportDetail = null;
  state.id = null;
  state.detail = null;
  stopLinkedPolling();
  resetLive();
  $("threadInner").classList.remove("landing-inner");
  $("threadInner").innerHTML = "";
  $("statusPill").hidden = true;
  $("panelToggle").hidden = true;
  $("panelExpand").hidden = true;
  setPanel(false);
  $("reportTitle").textContent = "小合";
  $("reportMeta").textContent = "生态环境 AI 助手 · 日常问答与报告生成";
  document.title = "小合 · 生态环境 AI 助手";
  $("composer").hidden = false;
  $("chatInput").placeholder = "和小合聊聊，或让我生成一份空气质量报告";
  const tip = document.querySelector(".composer-tip");
  if (tip) tip.textContent = "小合可能会调用工具 · Enter 发送，Shift + Enter 换行";
}

function isoDate(date) {
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-");
}

function lastWeekRange() {
  const now = new Date();
  const end = new Date(now);
  end.setDate(now.getDate() - now.getDay());
  const start = new Date(end);
  start.setDate(end.getDate() - 6);
  return [isoDate(start), isoDate(end)];
}

function startLandingWeekly(city) {
  if (state.chatPending) return;
  const [start, end] = lastWeekRange();
  enterGeneralShell();
  sendChat(
    `请生成${city}${start} 至 ${end}的空气质量周报（report_type=weekly，` +
      `start_date=${start}，end_date=${end}）`
  );
}

function startLandingChat(cityOverride) {
  if (state.chatPending) return;
  const input = $("landingInput");
  const text = cityOverride
    ? `请生成${cityOverride}${defaultReportDate()}的空气质量日报`
    : (input ? input.value.trim() : "");
  if (!text) return;
  enterGeneralShell();
  sendChat(text);
}

const REPORT_START_RE = /已开始生成|完整报告页|开始生成报告/;

async function loadGeneralSession(sessionId) {
  state.mode = "general";
  state.sessionId = sessionId;
  enterGeneralShell();
  let messages = [];
  try {
    const data = await api(`/api/chat/${sessionId}`);
    messages = Array.isArray(data.messages) ? data.messages : [];
    let linkedReply = null;
    let shown = messages;
    if (data.report_id) {
      const starts = messages.filter(
        (item) => item.role === "assistant" && REPORT_START_RE.test(item.content || "")
      );
      linkedReply =
        starts[starts.length - 1] ||
        [...messages].reverse().find((item) => item.role === "assistant") ||
        null;
      shown = linkedReply
        ? messages.filter((item) => item !== linkedReply)
        : messages;
    }
    shown.forEach((item) => {
      appendChat(
        item.role === "user" ? "user" : "agent",
        item.content || "",
        { kind: item.kind }
      );
    });
    if (data.report_id) {
      mountReportCard(data.report_id, {
        reply: (linkedReply || {}).content || "",
      });
    }
  } catch (err) {
    toast(err.message, true);
    $("threadInner").innerHTML =
      `<div class="chat-loading">会话加载失败：${escapeHTML(err.message)}</div>`;
    return;
  }
  scrollThread();
  $("chatInput").focus();

  const pendingKey = `wb.pending.${sessionId}`;
  const raw = sessionStorage.getItem(pendingKey);
  if (raw && !messages.length) {
    sessionStorage.removeItem(pendingKey);
    try {
      const pending = JSON.parse(raw);
      if (pending && pending.prompt) {
        sendChat(pending.prompt, { kind: pending.kind });
      }
    } catch (err) {
      /* 忽略损坏的待发消息 */
    }
  }
}

/* ---------------------------------------------------------------- follow-up chat */

function scrollThread() {
  const thread = $("thread");
  thread.scrollTop = thread.scrollHeight;
}

function richText(text) {
  return escapeHTML(text)
    .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(
      /\/chat\/([0-9A-Za-z_-]{4,64})/g,
      '<a class="chat-link" href="/chat/$1">打开报告</a>'
    );
}

const REPORT_ID_RE = /reports[/\\]([0-9]{8}-[0-9]{6}-[0-9a-z]{4})/i;
const reportInfoCache = new Map();

function extractReportId(text) {
  const match = String(text || "").match(REPORT_ID_RE);
  return match ? match[1] : "";
}

function reportLinkInfo(id) {
  if (!id) return Promise.resolve(null);
  if (reportInfoCache.has(id)) return reportInfoCache.get(id);
  const task = api(`/api/reports/${id}`)
    .then((detail) => {
      const p = detail.progress || {};
      let info = null;
      if (p.has_docx) info = { href: `/api/reports/${id}/docx`, label: "下载 Word" };
      else if (p.has_pdf) info = { href: `/api/reports/${id}/pdf`, label: "下载 PDF" };
      if (!info) {
        reportInfoCache.delete(id);
        return null;
      }
      info.preview = p.has_preview ? `/files/${id}/preview.html` : "";
      return info;
    })
    .catch(() => {
      reportInfoCache.delete(id);
      return null;
    });
  reportInfoCache.set(id, task);
  return task;
}

function attachChatReportActions(card, text) {
  if (!card || card.querySelector(".chat-report-actions")) return;
  const id = extractReportId(text) ||
    (/报告已更新/.test(text) ? currentReportId() : "");
  if (!id) return;
  const holder = document.createElement("div");
  holder.className = "chat-report-actions";
  holder.innerHTML = '<span class="chat-action-tip">报告文件</span>';
  card.appendChild(holder);
  reportLinkInfo(id).then((info) => {
    const view = `<a class="chat-action ghost" href="/chat/${id}">查看报告</a>`;
    if (!info) {
      holder.innerHTML = view;
      return;
    }
    holder.innerHTML = `
      <a class="chat-action" href="${info.href}"><span>⤓</span>${info.label}</a>
      ${info.preview ? `<a class="chat-action ghost" href="${info.preview}" target="_blank" rel="noopener">在线预览</a>` : ""}
      ${view}`;
  });
}

function appendChat(role, text, options = {}) {
  const stick = nearBottom();
  const wrap = document.createElement("div");
  wrap.className = `msg ${role}`;
  if (role === "user") {
    wrap.innerHTML = options.kind === "report"
      ? `<div class="bubble"><p class="bubble-prompt">${escapeHTML(text)}</p></div>`
      : `<div class="bubble chat-bubble"><p>${escapeHTML(text)}</p></div>`;
  } else {
    const stateClass = options.pending ? " pending" : options.failed ? " failed" : "";
    const pendingText = state.mode === "report" ? "正在阅读报告" : "正在思考";
    wrap.innerHTML = `
      <div class="avatar">合</div>
      <div class="agent-card chat-card${stateClass}">
        ${options.pending ? `<div class="chat-steps" hidden>
          <button class="steps-head" type="button">
            <span class="steps-title">执行过程</span>
            <i class="steps-chev">⌃</i>
          </button>
          <div class="steps-body"></div>
        </div>` : ""}
        <p class="chat-text">${
          options.pending
            ? `${pendingText}<span class="typing"><i></i><i></i><i></i></span>`
            : richText(text)
        }</p>
      </div>`;
  }
  $("threadInner").appendChild(wrap);
  if (role === "agent" && options.pending) {
    const head = wrap.querySelector(".steps-head");
    if (head) {
      head.addEventListener("click", () => {
        const box = wrap.querySelector(".chat-steps");
        if (box) box.classList.toggle("collapsed");
      });
    }
  }
  if (role === "agent" && !options.pending && !options.failed && text) {
    attachChatReportActions(wrap.querySelector(".chat-card"), text);
  }
  if (stick) scrollThread();
  return wrap;
}

/* ---------------------------------------------------------- 执行过程流式 */
async function* readSSE(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let index;
    while ((index = buffer.indexOf("\n\n")) >= 0) {
      const chunk = buffer.slice(0, index);
      buffer = buffer.slice(index + 2);
      const line = chunk.split("\n").find((item) => item.startsWith("data:"));
      if (!line) continue;
      try {
        yield JSON.parse(line.slice(5).trim());
      } catch (err) {
        /* 忽略半包 */
      }
    }
  }
}

async function* streamChat(url, body, signal) {
  const response = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    try {
      const data = await response.json();
      if (data && data.detail) message = data.detail;
    } catch (err) {
      /* 忽略非 JSON 错误体 */
    }
    throw new Error(message);
  }
  if (!response.body) throw new Error("当前浏览器不支持流式响应");
  yield* readSSE(response);
}

function stepStats(card) {
  if (!card._stepsStats) {
    card._stepsStats = { read: 0, search: 0, command: 0, write: 0, mcp: 0 };
  }
  return card._stepsStats;
}

function stepsSummary(card) {
  const stats = stepStats(card);
  const parts = [];
  if (stats.read) parts.push(`已读取 ${stats.read} 个文件`);
  if (stats.search) parts.push(`搜索 ${stats.search} 次`);
  if (stats.command) parts.push(`执行 ${stats.command} 条命令`);
  if (stats.write) parts.push(`写入 ${stats.write} 个文件`);
  if (stats.mcp) parts.push(`调用数据 ${stats.mcp} 次`);
  return parts.length ? parts.join("，") : "执行过程";
}

function updateStepsHead(card) {
  const title = card ? card.querySelector(".steps-title") : null;
  if (title) title.textContent = stepsSummary(card);
}

function addChatStep(card, event) {
  const box = card ? card.querySelector(".chat-steps") : null;
  const body = box ? box.querySelector(".steps-body") : null;
  if (!box || !body) return;
  box.hidden = false;
  const stats = stepStats(card);
  const kind = event.kind || "other";
  if (kind === "read") stats.read += 1;
  else if (kind === "search") stats.search += 1;
  else if (kind === "command") stats.command += 1;
  else if (kind === "write") stats.write += 1;
  else if (kind === "mcp") stats.mcp += 1;
  updateStepsHead(card);

  const row = document.createElement("div");
  row.className = "chat-step running";
  if (event.id) row.dataset.stepId = event.id;
  row.innerHTML = `
    <span class="step-ico">${escapeHTML(event.icon || "·")}</span>
    <span class="step-name">${escapeHTML(event.label || event.name || "工具")}</span>
    <span class="step-target" title="${escapeHTML(event.summary || "")}">${escapeHTML(
      event.summary || ""
    )}</span>
    <span class="step-result">执行中</span>`;
  body.appendChild(row);
  scrollThread();
}

function finishChatStep(card, event) {
  const box = card ? card.querySelector(".chat-steps") : null;
  if (!box) return;
  const rows = box.querySelectorAll(".chat-step");
  for (let i = rows.length - 1; i >= 0; i -= 1) {
    const row = rows[i];
    if (event.id && row.dataset.stepId !== event.id) continue;
    row.classList.remove("running");
    row.classList.add(event.ok ? "done" : "failed");
    const result = row.querySelector(".step-result");
    if (result) {
      result.textContent = event.result || (event.ok ? "完成" : "失败");
    }
    break;
  }
  scrollThread();
}

function appendThought(card, delta) {
  const box = card ? card.querySelector(".chat-steps") : null;
  const body = box ? box.querySelector(".steps-body") : null;
  if (!box || !body || !delta) return;
  box.hidden = false;
  let thought = body.querySelector(".chat-thought");
  if (!thought) {
    thought = document.createElement("div");
    thought.className = "chat-thought open";
    thought.innerHTML = `
      <button class="thought-head" type="button">
        <span class="thought-title">思考</span>
        <i class="steps-chev">⌃</i>
      </button>
      <div class="thought-body"></div>`;
    thought.querySelector(".thought-head").addEventListener("click", () => {
      thought.classList.toggle("open");
    });
    body.prepend(thought);
  }
  const text = thought.querySelector(".thought-body");
  if (text) text.textContent = (text.textContent || "") + delta;
  if (box.classList.contains("collapsed")) box.classList.remove("collapsed");
  scrollThread();
}

function endThought(card) {
  const thought = card ? card.querySelector(".chat-thought.open") : null;
  if (thought) thought.classList.remove("open");
}

function streamChatText(card, text) {
  const body = card ? card.querySelector(".chat-text") : null;
  if (!body) return;
  body.innerHTML = `${richText(text)}<span class="stream-caret"></span>`;
  scrollThread();
}

function fillChatBubble(el, text, failed = false) {
  if (!el) return;
  const card = el.querySelector(".chat-card");
  if (card) {
    card.classList.remove("pending");
    card.classList.toggle("failed", failed);
  }
  const body = el.querySelector(".chat-text");
  if (body) body.innerHTML = failed ? escapeHTML(text) : richText(text);
  if (!failed) attachChatReportActions(card, text);
  scrollThread();
}

async function loadChat() {
  if (state.chatLoaded || !state.id) return;
  state.chatLoaded = true;
  try {
    const data = await api(`/api/reports/${state.id}/chat`);
    const messages = Array.isArray(data.messages) ? data.messages : [];
    messages.forEach((item) => {
      appendChat(item.role === "user" ? "user" : "agent", item.content || "");
    });
  } catch (err) {
    state.chatLoaded = false;
  }
}

function autosizeInput() {
  const input = $("chatInput");
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
}

function updateSendState() {
  const input = $("chatInput");
  const button = $("chatSend");
  const pending = state.chatPending;
  button.dataset.state = pending ? "stop" : "send";
  button.setAttribute("aria-label", pending ? "停止生成" : "发送");
  button.disabled = pending ? false : !input.value.trim();
}

function stopChat() {
  if (state.chatAbort) {
    state.chatAbort.abort();
    state.chatAbort = null;
  }
}

async function sendChat(messageOverride, options = {}) {
  if (state.chatPending) {
    stopChat();
    return;
  }
  const input = $("chatInput");
  const message = String(messageOverride ?? input.value).trim();
  if (!message) return;
  if (state.mode === "report") {
    if (!state.id) return;
    if (state.detail && isBusy(state.detail.status)) {
      toast("报告还在生成中，完成后再追问", true);
      return;
    }
  } else if (state.mode === "general") {
    if (state.reportDetail && isBusy(state.reportDetail.status)) {
      toast("报告还在生成中，完成后再追问", true);
      return;
    }
  } else {
    return;
  }

  state.chatPending = true;
  input.value = "";
  autosizeInput();
  updateSendState();
  appendChat("user", message, { kind: options.kind });
  let pending = appendChat("agent", "", { pending: true });
  let streamed = "";
  let raf = 0;
  state.chatAbort = new AbortController();
  scrollThread();

  try {
    const card = pending ? pending.querySelector(".chat-card") : null;
    const streaming = state.mode === "report";
    const url = streaming
      ? `/api/reports/${state.id}/chat/stream`
      : "/api/chat/stream";
    const body = streaming
      ? { message }
      : {
          session_id: state.sessionId || undefined,
          message,
          kind: options.kind || undefined,
        };

    let data = null;
    for await (const event of streamChat(url, body, state.chatAbort.signal)) {
      if (event.type === "tool") {
        addChatStep(card, event);
      } else if (event.type === "tool_result") {
        finishChatStep(card, event);
      } else if (event.type === "text") {
        streamed += event.delta || "";
        if (!raf) {
          raf = requestAnimationFrame(() => {
            raf = 0;
            streamChatText(card, streamed);
          });
        }
      } else if (event.type === "thinking") {
        appendThought(card, event.delta || "");
      } else if (event.type === "thinking_end") {
        endThought(card);
      } else if (event.type === "text_reset") {
        streamed = "";
        if (raf) {
          cancelAnimationFrame(raf);
          raf = 0;
        }
        streamChatText(card, "");
      } else if (event.type === "error") {
        throw new Error(event.message || "智能体执行失败");
      } else if (event.type === "done") {
        data = event.payload;
      }
    }
    if (raf) cancelAnimationFrame(raf);
    if (!data) throw new Error("智能体没有返回内容，请重试");

    if (state.mode !== "report") {
      if (data.session_id) {
        state.sessionId = data.session_id;
        history.replaceState(null, "", `/chat?c=${data.session_id}`);
        localStorage.setItem("chat.lastSession", data.session_id);
      }
      if (data.report_id && data.report_id !== state.reportId) {
        pending.remove();
        mountReportCard(data.report_id, { reply: data.reply || "" });
        pending = null;
      }
    }
    if (state.mode === "report" && data.report_id && data.report_id !== state.id) {
      toast("已生成新版本报告");
      window.location.replace(`/chat/${data.report_id}`);
      return;
    }
    if (pending) {
      fillChatBubble(pending, data.reply || "（智能体没有返回内容）");
    }
    if (data.updated) {
      toast("报告已更新");
      await refreshAfterEdit();
    }
  } catch (err) {
    if (raf) {
      cancelAnimationFrame(raf);
      raf = 0;
    }
    if (err && err.name === "AbortError") {
      if (pending) {
        fillChatBubble(
          pending,
          streamed ? `${streamed}\n\n（已停止生成）` : "已停止生成",
          true
        );
      }
      return;
    }
    if (pending) fillChatBubble(pending, err.message, true);
    toast(err.message, true);
  } finally {
    state.chatAbort = null;
    state.chatPending = false;
    updateSendState();
    input.focus();
  }
}

/* ---------------------------------------------------------------- thread */

function chapterTitles(detail) {
  const result = detail.result || {};
  if (Array.isArray(result.chapters) && result.chapters.length) {
    return result.chapters;
  }
  const outline = (detail.spec || {}).outline || [];
  return outline.map((item, index) => ({
    index: item.index || index + 1,
    title: item.title,
    words: null,
  }));
}

function agentCardHTML() {
  return `
    <div class="run-head">
      <span class="run-status" id="runStatus"><i></i><em id="runLabel">正在处理</em></span>
      <span class="run-elapsed" id="runElapsed"></span>
    </div>
    <div class="task-card" id="taskCard">
      <button class="task-head" id="taskToggle" type="button" aria-expanded="true">
        <span class="task-title"><span>✦</span>任务状态</span>
        <span class="task-count" id="taskCount">0 / 0 已完成</span>
        <i class="task-chev" aria-hidden="true">⌃</i>
      </button>
      <div class="task-body" id="taskBody">
        <ul class="thought-list" id="taskThoughts"></ul>
        <div class="chat-progress"><i id="agentProgress"></i></div>
        <div class="task-list" id="taskItems"></div>
      </div>
    </div>
    <div class="live-card" id="liveBlock" hidden>
      <button class="live-head" id="liveToggle" type="button" aria-expanded="true">
        <span class="live-title"><i class="live-dot"></i>生成内容</span>
        <span class="live-count" id="liveCount"></span>
        <i class="task-chev" aria-hidden="true">⌃</i>
      </button>
      <div class="live-body" id="liveBody">
        <article class="live-article doc-render" id="liveArticle"></article>
      </div>
    </div>
    <div class="error-box" id="agentError" hidden></div>
    <div class="artifacts" id="agentArtifacts"></div>`;
}

function buildThread(detail) {
  if (state.built) return;
  state.built = true;
  $("threadInner").classList.remove("landing-inner");
  const spec = detail.spec || {};
  const outline = (spec.outline || []).map((item) => item.title).filter(Boolean);
  const weekly = spec.report_type === "weekly";
  const custom = spec.report_type === "custom";
  const period = weekly && spec.start_date
    ? `统计周期：${spec.start_date} 至 ${spec.end_date || spec.date || ""}。`
    : spec.date
      ? `分析日期：${spec.date}。`
      : "";
  const prompt = [
    `报告名称：${detail.title || spec.title || (weekly ? "空气质量周报" : custom ? "分析报告" : "空气质量日报")}`,
    `报告类型：${weekly ? "周报" : custom ? "自由报告" : "日报"}。`,
    period,
    "请根据以下要求生成报告，并提供可下载的报告文件。",
    "",
    "大纲内容要求：",
    spec.framework_text ? plainOutline(spec.framework_text) : outline.join("；"),
    "",
    "报告格式要求：",
    spec.format_requirements || "语言专业、简洁。先结论，后分析。",
    `输出格式：${spec.export_format === "pdf" ? "PDF（.pdf）" : "Word（.docx）"}。`,
  ].join("\n");

  $("threadInner").innerHTML = `
    <div class="msg user">
      <div class="bubble">
        <p class="bubble-prompt">${escapeHTML(prompt)}</p>
      </div>
    </div>
    <article class="msg agent">
      <div class="avatar">合</div>
      <div class="agent-card">${agentCardHTML()}</div>
    </article>`;
}

function fallbackTasks(detail) {
  const done = doneFlags(detail);
  const busy = isBusy(detail.status);
  let activeIndex = done.findIndex((flag) => !flag);
  if (done.every(Boolean)) activeIndex = -1;
  return STEPS.map((step, index) => ({
    index: index + 1,
    title: step.title,
    state: done[index]
      ? "done"
      : busy && index === activeIndex
        ? "running"
        : "pending",
    facts: [{ label: "说明", value: step.desc(detail.progress || {}) }],
  }));
}

function fallbackThoughts(detail) {
  const p = detail.progress || {};
  const busy = isBusy(detail.status);
  if (!busy) {
    return detail.status === "succeeded"
      ? [{ text: "报告生成完成，产物已就绪", state: "done" }]
      : [];
  }
  const text = p.mcp_calls
    ? `正在处理：${detail.stage || "撰写报告"}`
    : "正在读取任务单与报告技能说明";
  return [{ text, state: "active" }];
}

function taskKey(task) {
  return `${task.index}:${task.title}`;
}

function formatElapsed(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  if (total < 60) return `${total} 秒`;
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  if (minutes < 60) return rest ? `${minutes} 分 ${rest} 秒` : `${minutes} 分`;
  return `${Math.floor(minutes / 60)} 小时 ${minutes % 60} 分`;
}

function renderRunHead(detail) {
  const statusEl = $("runStatus");
  if (!statusEl) return;
  const status = detail.status || "unknown";
  const busy = isBusy(status);
  statusEl.className = `run-status${
    busy ? " active" : status === "succeeded" ? " done" : status === "failed" ? " failed" : ""
  }`;
  const label = busy
    ? status === "queued"
      ? "排队中"
      : "正在处理"
    : status === "succeeded"
      ? "已完成"
      : status === "failed"
        ? "失败"
        : "等待中";
  const labelEl = $("runLabel");
  if (labelEl) labelEl.textContent = label;
  const elapsedEl = $("runElapsed");
  if (!elapsedEl) return;
  const seconds = busy
    ? (state.live && state.live.elapsed_s) || 0
    : detail.duration_s || (state.live && state.live.elapsed_s) || 0;
  elapsedEl.textContent = seconds ? `耗时 ${formatElapsed(seconds)}` : "";
}

function renderTaskPanel(detail) {
  const live = state.live || {};
  const busy = isBusy(detail.status);
  const thoughts =
    live.thoughts && live.thoughts.length
      ? live.thoughts
      : fallbackThoughts(detail);
  const tasks = live.tasks && live.tasks.length ? live.tasks : fallbackTasks(detail);
  const doneCount = tasks.filter((task) => task.state === "done").length;

  const countEl = $("taskCount");
  if (countEl) countEl.textContent = `${doneCount} / ${tasks.length} 已完成`;

  if (!busy && detail.status === "succeeded" && !state.taskCollapsedOnce) {
    $("taskCard").classList.add("collapsed");
    $("taskToggle").setAttribute("aria-expanded", "false");
    state.taskCollapsedOnce = true;
  }

  const sig = JSON.stringify({
    thoughts,
    tasks: tasks.map((task) => [task.index, task.title, task.state]),
  });
  if (sig === state.taskSig) return;
  state.taskSig = sig;

  const thoughtsEl = $("taskThoughts");
  if (thoughtsEl) {
    thoughtsEl.innerHTML = thoughts
      .map(
        (item) =>
          `<li class="${item.state === "active" ? "active" : "done"}"><i></i>${escapeHTML(item.text)}</li>`
      )
      .join("");
    thoughtsEl.hidden = !thoughts.length;
  }

  const itemsEl = $("taskItems");
  if (!itemsEl) return;
  itemsEl.innerHTML = tasks
    .map((task) => {
      const key = taskKey(task);
      const open = state.taskOpen.has(key);
      const chip =
        task.state === "done"
          ? "已完成"
          : task.state === "running"
            ? "正在执行"
            : task.state === "failed"
              ? "失败"
              : "等待";
      const facts = (task.facts || [])
        .map(
          (fact) =>
            `<div><span>${escapeHTML(fact.label)}</span><b>${escapeHTML(fact.value)}</b></div>`
        )
        .join("");
      const body =
        task.state === "running"
          ? '<p class="task-running-tip">正在执行中，完成后这里会显示返回条数与耗时。</p>'
          : `<div class="task-kv">${facts}</div>`;
      return `
        <div class="task-item ${task.state}${open ? " open" : ""}" data-task-key="${escapeHTML(key)}">
          <button class="task-item-head" type="button" aria-expanded="${open}">
            <span class="task-item-title"><i>✦</i>${task.index}. ${escapeHTML(task.title)}</span>
            <span class="task-chip ${task.state}">${chip}</span>
            <i class="task-chev" aria-hidden="true">⌃</i>
          </button>
          <div class="task-item-body"${open ? "" : " hidden"}>${body}</div>
        </div>`;
    })
    .join("");
}

function artifactHTML(detail) {
  const p = detail.progress || {};
  const id = currentReportId();
  if (!id) return "";
  const items = [];
  if (p.has_docx) {
    items.push({
      href: `/api/reports/${id}/docx`,
      icon: "⤓",
      label: "下载 Word",
      primary: true,
    });
  }
  if (p.has_pdf) {
    items.push({
      href: `/api/reports/${id}/pdf`,
      icon: "⤓",
      label: "下载 PDF",
      primary: true,
    });
  }
  if (p.has_preview) {
    items.push({
      href: `/files/${id}/preview.html`,
      icon: "◫",
      label: "在线预览",
      primary: false,
      blank: true,
    });
  }
  if (!items.length) {
    return `<span class="artifacts-empty">${
      isBusy(detail.status) ? "生成完成后可下载 Word / PDF" : "暂无可下载产物"
    }</span>`;
  }
  return items
    .map(
      (item) =>
        `<a class="artifact-btn${item.primary ? " primary" : ""}" href="${item.href}"${
          item.blank ? ' target="_blank" rel="noopener"' : ""
        }><span>${item.icon}</span>${item.label}</a>`
    )
    .join("");
}

/* ------------------------------------------------------- live content */

function currentReportId() {
  return state.mode === "report" ? state.id : state.reportId;
}

function stopLivePolling() {
  if (state.liveTimer) {
    clearTimeout(state.liveTimer);
    state.liveTimer = null;
  }
}

function cancelLiveReveal() {
  if (state.liveRaf) {
    cancelAnimationFrame(state.liveRaf);
    state.liveRaf = null;
  }
}

function resetLive() {
  stopLivePolling();
  cancelLiveReveal();
  state.live = null;
  state.liveErrors = 0;
  state.liveCollapsedOnce = false;
  state.liveStructSig = "";
  state.liveDoneSig = "";
  state.liveDraftSig = "";
  state.liveReveal = null;
  state.taskOpen = new Set();
  state.taskSig = "";
  state.taskCollapsedOnce = false;
}

async function pollLive() {
  const id = currentReportId();
  state.liveTimer = null;
  if (!id) return;
  try {
    const data = await api(`/api/reports/${id}/live`);
    if (currentReportId() !== id) return;
    state.liveErrors = 0;
    state.live = data;
    renderLive();
    if (state.detail) {
      renderRunHead(state.detail);
      renderTaskPanel(state.detail);
    }
    if (data.active) {
      state.liveTimer = setTimeout(pollLive, data.draft ? 350 : 900);
    }
  } catch (err) {
    if (currentReportId() !== id) return;
    state.liveErrors += 1;
    if (state.liveErrors <= 3) state.liveTimer = setTimeout(pollLive, 2200);
  }
}

function ensureLivePolling(detail) {
  if (!currentReportId()) return;
  if (!state.live) {
    pollLive();
  } else if (isBusy(detail.status) && !state.liveTimer && !state.live.active) {
    pollLive();
  } else if (!isBusy(detail.status) && state.live.active) {
    pollLive();
  }
}

function revealText(container, key, stick, scroller) {
  cancelLiveReveal();
  const nodes = [];
  const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
  let node = walker.nextNode();
  let total = 0;
  let text = "";
  while (node) {
    const full = node.nodeValue || "";
    nodes.push({ node, full, start: total });
    total += full.length;
    text += full;
    node = walker.nextNode();
  }
  if (!total) return;
  let reveal = 0;
  const prev = state.liveReveal;
  if (prev && prev.key === key && prev.count > 0) {
    const before = text.slice(0, Math.min(prev.count, total));
    if (before === prev.text.slice(0, before.length)) {
      reveal = Math.min(prev.count, total);
    }
  }
  state.liveReveal = { key, count: reveal, text };
  const apply = (count) => {
    for (const item of nodes) {
      const length = Math.max(
        0,
        Math.min(item.full.length, count - item.start)
      );
      if ((item.node.nodeValue || "").length !== length) {
        item.node.nodeValue = item.full.slice(0, length);
      }
    }
    state.liveReveal.count = count;
    if (stick) scroller.scrollTop = scroller.scrollHeight;
  };
  apply(reveal);
  if (reveal >= total) return;
  const duration = Math.min(1800, Math.max(320, (total - reveal) * 8));
  const startedAt = performance.now();
  const step = (now) => {
    const progress = Math.min(1, (now - startedAt) / duration);
    apply(reveal + Math.floor((total - reveal) * progress));
    if (progress < 1) {
      state.liveRaf = requestAnimationFrame(step);
    } else {
      state.liveRaf = null;
    }
  };
  state.liveRaf = requestAnimationFrame(step);
}

function renderLive() {
  const block = $("liveBlock");
  if (!block) return;
  const detail = state.detail || {};
  const live = state.live || {};
  const chapters = live.chapters || [];
  const draft = live.draft || null;
  const busy = isBusy(detail.status);
  if (!chapters.length && !draft && !busy) {
    block.hidden = true;
    return;
  }
  block.hidden = false;
  block.classList.toggle("is-active", busy);

  const count = $("liveCount");
  if (count) {
    if (!chapters.length && !draft) {
      count.textContent = busy ? "等待首章输出…" : "";
    } else if (busy) {
      const bits = [];
      if (chapters.length) bits.push(`已写 ${chapters.length} 章`);
      if (draft) bits.push(`第 ${draft.index} 章生成中`);
      else if (live.stage) bits.push(live.stage);
      count.textContent = bits.join(" · ") || "撰写中";
    } else {
      count.textContent = `共 ${chapters.length} 章`;
    }
  }

  if (!busy && chapters.length && !state.liveCollapsedOnce) {
    block.classList.add("collapsed");
    $("liveToggle").setAttribute("aria-expanded", "false");
    state.liveCollapsedOnce = true;
  }

  const article = $("liveArticle");
  if (!article) return;
  const sections = liveSections(chapters, draft);
  if (!sections.length) {
    state.liveStructSig = "";
    state.liveDoneSig = "";
    state.liveDraftSig = "";
    article.innerHTML =
      '<p class="live-wait">智能体正在取数与规划章节，首章完成后会在这里实时显示…<span class="typing"><i></i><i></i><i></i></span></p>';
    return;
  }

  const structSig = sections
    .map((item) => `${item.index}${item.draft ? "*" : ""}`)
    .join(",");
  const doneSig = sections
    .filter((item) => !item.draft)
    .map((item) => `${item.index}:${item.updatedMs}:${item.html.length}`)
    .join("|");
  const draftSig = draft
    ? `${Number(draft.index)}:${(draft.html || "").length}`
    : "";
  const stick =
    article.scrollHeight - article.scrollTop - article.clientHeight < 80;

  if (structSig !== state.liveStructSig || doneSig !== state.liveDoneSig) {
    state.liveStructSig = structSig;
    state.liveDoneSig = doneSig;
    state.liveDraftSig = draftSig;
    article.innerHTML = sections.map(liveSectionHTML).join("");
    streamLiveSection(article, stick);
    return;
  }

  if (draftSig === state.liveDraftSig) return;
  state.liveDraftSig = draftSig;
  const body = article.querySelector(
    ".live-section.is-streaming .live-stream-body"
  );
  if (!body || !draft) return;
  body.innerHTML =
    safeChapterHTML(draft.html) || '<p class="live-wait">该章节正在生成…</p>';
  streamLiveSection(article, stick);
}

function liveSections(chapters, draft) {
  const sections = chapters
    .map((item) => ({
      index: Number(item.index),
      title: item.title || `第 ${item.index} 章`,
      html: item.html || "",
      updatedMs: item.updated_ms || 0,
      draft: false,
    }))
    .filter((item) => Number.isFinite(item.index))
    .sort((a, b) => a.index - b.index);
  if (!draft) return sections;
  const index = Number(draft.index);
  if (!Number.isFinite(index)) return sections;
  const exist = sections.find((item) => item.index === index);
  if (exist) {
    exist.html = draft.html || exist.html;
    exist.updatedMs = draft.updated_ms || exist.updatedMs;
    exist.draft = true;
    return sections;
  }
  sections.push({
    index,
    title: draft.title || `第 ${index} 章`,
    html: draft.html || "",
    updatedMs: draft.updated_ms || 0,
    draft: true,
  });
  sections.sort((a, b) => a.index - b.index);
  return sections;
}

function liveSectionHTML(item) {
  const body =
    safeChapterHTML(item.html) || '<p class="live-wait">该章节正在生成…</p>';
  return `<section class="live-section${item.draft ? " is-streaming" : ""}" data-live-section="${item.index}">` +
    `<h3 class="live-chapter-title">${escapeHTML(item.title)}</h3>` +
    `<div class="live-stream-body">${body}</div>` +
    `</section>`;
}

function streamLiveSection(article, stick) {
  const body = article.querySelector(
    ".live-section.is-streaming .live-stream-body"
  );
  const holder = body ? body.closest(".live-section") : null;
  if (!body || !holder) {
    cancelLiveReveal();
    state.liveReveal = null;
    if (stick) article.scrollTop = article.scrollHeight;
    return;
  }
  revealText(body, `第${holder.dataset.liveSection}章`, stick, article);
}

function setStatusPill(status) {
  const el = $("statusPill");
  el.className = `status-pill ${STATUS_CLASS[status] || "idle"}`;
  el.textContent = STATUS_TEXT[status] || status;
}

function renderAgent(detail) {
  const status = detail.status || "unknown";
  const p = detail.progress || {};
  setStatusPill(status);

  const percent = status === "succeeded" ? 100 : p.percent || 0;
  $("agentProgress").style.width = `${percent}%`;

  renderRunHead(detail);
  renderTaskPanel(detail);
  renderLive();
  ensureLivePolling(detail);

  const error = $("agentError");
  if (detail.error) {
    error.textContent = detail.error;
    error.hidden = false;
  } else {
    error.hidden = true;
    error.textContent = "";
  }

  $("agentArtifacts").innerHTML = artifactHTML(detail);
}

/* ------------------------------------------------- linked report in chat */

function linkedReportHTML() {
  return `
    <article class="msg agent" id="linkedReport">
      <div class="avatar">合</div>
      <div class="agent-card">
        ${agentCardHTML()}
        <a class="report-open" href="/chat/${escapeHTML(state.reportId)}">查看完整报告 →</a>
      </div>
    </article>`;
}

function isReportNotice(text) {
  /* 「报告已生成 + 文件路径清单」这类纯回执：卡片和下载按钮已经覆盖，不再重复展示 */
  const value = String(text || "").trim();
  if (!value) return true;
  if (!/报告已(开始)?生成|后台正在处理|报告生成中/.test(value)) return false;
  return value.split(/\n+/).filter((line) => line.trim()).length <= 8;
}

function mountReportCard(reportId, options = {}) {
  if (!reportId || state.reportId === reportId) return;
  const reply = String(options.reply || "").trim();
  state.reportId = reportId;
  state.id = reportId;
  state.detail = null;
  state.reportDetail = null;
  state.panelSig = "";
  state.previewLoaded = false;
  state.autoOpened = false;
  state.reportPollErrors = 0;
  resetLive();
  const holder = document.createElement("div");
  holder.innerHTML = linkedReportHTML();
  const report = holder.firstElementChild;
  if (reply && !isReportNotice(reply)) {
    /* 结论文字并入报告卡，避免「回答气泡 + 报告卡」两个框 */
    const card = report.querySelector(".agent-card");
    if (card) {
      const body = document.createElement("p");
      body.className = "chat-text report-reply";
      body.innerHTML = richText(reply);
      card.insertBefore(body, card.firstChild);
    }
  }
  $("threadInner").appendChild(report);
  $("panelToggle").hidden = false;
  setPanel(false);
  $("panelExpand").hidden = true;
  updatePlaceholder({ status: "queued", progress: {} });
  updatePanelDownload(null);
  scrollThread();
  pollLinkedReport();
}

function stopLinkedPolling() {
  if (state.reportTimer) {
    clearTimeout(state.reportTimer);
    state.reportTimer = null;
  }
}

async function refreshAfterEdit() {
  const id = state.reportId || state.id;
  if (!id) return;
  state.panelSig = "";
  state.previewLoaded = false;
  resetLive();
  if (state.mode === "report") {
    await poll();
  } else {
    try {
      const detail = await api(`/api/reports/${id}`);
      if (state.reportId !== id) return;
      state.reportDetail = detail;
      state.detail = detail;
      renderLinkedReport(detail);
    } catch (err) {
      toast(err.message, true);
    }
  }
  if ($("contentPanel").getAttribute("aria-hidden") !== "false") return;
  const frame = $("previewFrame");
  if (frame && state.tab === "preview") {
    frame.src = `/files/${id}/preview.html?t=${Date.now()}`;
    state.previewLoaded = true;
  }
}

function renderLinkedReport(detail) {
  if (!$("linkedReport")) return;
  renderAgent(detail);
  updatePanel(detail);
  autoOpenOnComplete(detail);
}

async function pollLinkedReport() {
  const id = state.reportId;
  if (!id) return;
  try {
    const detail = await api(`/api/reports/${id}`);
    if (state.reportId !== id) return;
    state.reportPollErrors = 0;
    state.reportDetail = detail;
    state.detail = detail;
    renderLinkedReport(detail);
    if (isBusy(detail.status)) {
      state.reportTimer = setTimeout(pollLinkedReport, 1200);
    } else {
      stopLinkedPolling();
      if (detail.status === "failed") toast(detail.error || "报告生成失败", true);
      else if (detail.status === "succeeded") toast("报告已生成，可查看产物");
    }
  } catch (err) {
    if (state.reportId !== id) return;
    state.reportPollErrors += 1;
    if (state.reportPollErrors > 5) {
      stopLinkedPolling();
      toast(`报告进度加载失败：${err.message}`, true);
      return;
    }
    state.reportTimer = setTimeout(pollLinkedReport, 2500);
  }
}

/* ---------------------------------------------------------------- panel */

function panelHasContent(detail) {
  const p = detail.progress || {};
  return !!(p.has_preview || p.has_docx || (detail.result && detail.result.chapters));
}

function updatePlaceholder(detail) {
  const box = $("panelPlaceholder");
  if (panelHasContent(detail)) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const text = detail.status === "failed"
    ? "报告未生成成功，暂无产物可预览。"
    : "报告生成中，完成后可在这里查看报告文档、章节和图表。";
  box.innerHTML = `<span>◫</span><p>${text}</p>`;
}

function safeChapterHTML(html) {
  return String(html || "")
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/<iframe[\s\S]*?<\/iframe>/gi, "")
    .replace(/\son\w+\s*=\s*"[^"]*"/gi, "")
    .replace(/\son\w+\s*=\s*'[^']*'/gi, "")
    .replace(/javascript:/gi, "")
    .replace(/(<img[^>]+src=["'])(?!https?:|\/|data:)/gi, `$1/files/${state.id}/`);
}

function renderChapterList(detail) {
  const list = $("chapterList");
  const chapters = chapterTitles(detail);
  if (!chapters.length) {
    list.innerHTML = '<div class="content-placeholder"><p>章节尚未开始撰写。</p></div>';
    return;
  }
  list.innerHTML = chapters
    .map(
      (item) => `
      <button class="chapter-item" type="button" data-index="${item.index}">
        <b>${escapeHTML(item.title || `第 ${item.index} 章`)}</b>
        <span>${item.words ? `${item.words} 字` : "撰写中"}</span>
      </button>`
    )
    .join("");
}

function openChapter(index) {
  const detail = state.detail;
  if (!detail) return;
  const result = detail.result || {};
  const chapters = result.chapters || [];
  const chapter = chapters.find((item) => Number(item.index) === Number(index));
  const outlineChapter = chapter || (detail.spec.outline || []).find(
    (item) => Number(item.index) === Number(index)
  );
  if (!chapter) {
    toast("该章节还在撰写中，请稍候", true);
    return;
  }
  const article = $("chapterArticle");
  article.innerHTML = `
    <button class="chapter-back" type="button" id="chapterBack">← 返回章节列表</button>
    <h2>${escapeHTML(chapter.title || outlineChapter?.title || "")}</h2>
    ${safeChapterHTML(chapter.html) || "<p>该章节暂无预览内容。</p>"}`;
  article.hidden = false;
  $("chapterList").hidden = true;
  state.chapterOpen = true;
  article.scrollTop = 0;
  $("chapterBack").addEventListener("click", closeChapter);
}

function closeChapter() {
  $("chapterArticle").hidden = true;
  $("chapterList").hidden = false;
  state.chapterOpen = false;
}

function chartLabel(path) {
  const name = String(path).split("/").pop().replace(/\.png$/i, "");
  return CHART_LABELS[name] || name;
}

function renderCharts(detail) {
  const gallery = $("chartGallery");
  const charts = (detail.result || {}).charts || [];
  if (!charts.length) {
    gallery.innerHTML = '<div class="content-placeholder"><p>图表尚未生成。</p></div>';
    return;
  }
  gallery.innerHTML = charts
    .map(
      (path) => `
      <a class="chart-card" href="${fileUrl(path)}" target="_blank" rel="noopener">
        <img src="${fileUrl(path)}" alt="${escapeHTML(chartLabel(path))}" loading="lazy">
        <span>${escapeHTML(chartLabel(path))}</span>
      </a>`
    )
    .join("");
}

function ensurePreview(detail) {
  if (!detail.progress?.has_preview || state.previewLoaded) return;
  const frame = $("previewFrame");
  frame.src = `/files/${state.id}/preview.html?t=${Date.now()}`;
  state.previewLoaded = true;
}

function switchTab(tab) {
  if (!["preview", "chapters", "charts"].includes(tab)) return;
  state.tab = tab;
  document.querySelectorAll(".content-tab").forEach((el) => {
    el.classList.toggle("active", el.dataset.tab === tab);
  });
  const ready = state.detail ? panelHasContent(state.detail) : false;
  document.querySelectorAll(".content-pane").forEach((pane) => {
    pane.hidden = !ready || pane.dataset.pane !== tab;
  });
  updatePlaceholder(state.detail || {});
  if (tab === "chapters" && !state.chapterOpen) closeChapter();
  if (tab === "preview" && state.detail) ensurePreview(state.detail);
  setPanel(true);
}

function setPanel(open, tab) {
  state.panelOpen = open;
  const main = $("chatMain");
  main.classList.toggle("panel-closed", !open);
  $("contentPanel").setAttribute("aria-hidden", open ? "false" : "true");
  $("panelExpand").hidden = open;
  $("panelToggle").textContent = open ? "收起内容" : "内容面板";
  if (open && tab) switchTab(tab);
}

function updatePanelDownload(detail) {
  const el = $("panelDownload");
  if (!el) return;
  const p = (detail && detail.progress) || {};
  const id = currentReportId();
  let href = "";
  let label = "";
  if (id && p.has_docx) {
    href = `/api/reports/${id}/docx`;
    label = "下载 Word";
  } else if (id && p.has_pdf) {
    href = `/api/reports/${id}/pdf`;
    label = "下载 PDF";
  }
  if (!href) {
    el.hidden = true;
    el.removeAttribute("href");
    return;
  }
  el.href = href;
  el.hidden = false;
  el.title = label;
  const text = el.querySelector("em");
  if (text) text.textContent = label;
}

function updatePanel(detail) {
  updatePlaceholder(detail);
  updatePanelDownload(detail);
  const result = detail.result || {};
  const sig = [
    detail.status,
    detail.progress?.chapters,
    detail.progress?.charts,
    detail.progress?.has_docx,
    detail.progress?.has_preview,
    (result.chapters || []).length,
    (result.charts || []).length,
  ].join("|");
  if (sig !== state.panelSig) {
    state.panelSig = sig;
    if (!state.chapterOpen) {
      renderChapterList(detail);
      $("chapterArticle").hidden = true;
      $("chapterList").hidden = false;
    }
    renderCharts(detail);
  }
}

function autoOpenOnComplete(detail) {
  if (detail.status !== "succeeded" || state.autoOpened) return;
  if (!detail.progress?.has_preview) return;
  if (!window.matchMedia("(min-width: 1081px)").matches) return;
  state.autoOpened = true;
  setPanel(true, "preview");
}

/* ---------------------------------------------------------------- polling */

function stopPolling() {
  if (state.timer) {
    clearTimeout(state.timer);
    state.timer = null;
  }
}

function nearBottom() {
  const thread = $("thread");
  return thread.scrollHeight - thread.scrollTop - thread.clientHeight < 120;
}

function renderHeader(detail) {
  const spec = detail.spec || {};
  const title = detail.title || spec.title || "报告任务";
  $("reportTitle").textContent = `生成${title}`;
  document.title = `${title} · 小合`;
  const bits = [];
  if (spec.city) bits.push(spec.city);
  if (spec.report_type === "weekly" && spec.start_date) {
    bits.push(`${spec.start_date} ~ ${spec.end_date || spec.date || ""}`);
  } else if (spec.date) {
    bits.push(spec.date);
  }
  if (spec.word_limit) bits.push(`正文上限 ${spec.word_limit} 字`);
  bits.push(`任务 ${detail.id}`);
  $("reportMeta").textContent = bits.join(" · ");
}

function applyDetail(detail) {
  const first = !state.detail;
  const stick = first || nearBottom();
  state.detail = detail;
  renderHeader(detail);
  buildThread(detail);
  $("composer").hidden = false;
  if (!state.chatLoaded) loadChat();
  renderAgent(detail);
  updatePanel(detail);
  autoOpenOnComplete(detail);
  if (stick) {
    const thread = $("thread");
    thread.scrollTop = thread.scrollHeight;
  }
}

async function poll() {
  const id = state.id;
  try {
    const detail = await api(`/api/reports/${id}`);
    if (state.id !== id) return;
    state.pollErrors = 0;
    applyDetail(detail);
    if (isBusy(detail.status)) {
      state.timer = setTimeout(poll, 1200);
    } else {
      stopPolling();
      if (detail.status === "failed") toast(detail.error || "报告生成失败", true);
      else if (detail.status === "succeeded") toast("报告已生成，可查看产物");
    }
  } catch (err) {
    if (state.id !== id) return;
    state.pollErrors += 1;
    if (state.pollErrors <= 5) {
      toast(err.message, true);
      state.timer = setTimeout(poll, 2500);
      return;
    }
    stopPolling();
    const inner = $("threadInner");
    if (!state.built) {
      inner.innerHTML = `<div class="chat-loading">加载报告失败：${escapeHTML(err.message)}</div>`;
    }
  }
}

function bindEvents() {
  $("threadInner").addEventListener("click", (event) => {
    if (event.target.closest("#taskToggle")) {
      const card = $("taskCard");
      if (!card) return;
      const collapsed = card.classList.toggle("collapsed");
      $("taskToggle").setAttribute("aria-expanded", String(!collapsed));
      return;
    }
    if (event.target.closest("#liveToggle")) {
      const card = $("liveBlock");
      if (!card) return;
      const collapsed = card.classList.toggle("collapsed");
      $("liveToggle").setAttribute("aria-expanded", String(!collapsed));
      return;
    }
    const itemHead = event.target.closest(".task-item-head");
    if (itemHead) {
      const item = itemHead.closest(".task-item");
      const body = item.querySelector(".task-item-body");
      const open = !item.classList.contains("open");
      item.classList.toggle("open", open);
      itemHead.setAttribute("aria-expanded", String(open));
      if (body) body.hidden = !open;
      const key = item.dataset.taskKey || "";
      if (open) state.taskOpen.add(key);
      else state.taskOpen.delete(key);
      return;
    }
    const button = event.target.closest("[data-open]");
    if (!button || button.disabled) return;
    if (button.dataset.open === "chapters") closeChapter();
    switchTab(button.dataset.open);
  });

  $("chapterList").addEventListener("click", (event) => {
    const item = event.target.closest(".chapter-item");
    if (!item) return;
    openChapter(item.dataset.index);
  });

  document.querySelectorAll(".content-tab").forEach((tab) => {
    tab.addEventListener("click", () => switchTab(tab.dataset.tab));
  });

  $("panelToggle").addEventListener("click", () => {
    if (state.panelOpen) {
      setPanel(false);
    } else {
      setPanel(true, state.tab);
    }
  });
  $("panelCollapse").addEventListener("click", () => setPanel(false));
  $("panelExpand").addEventListener("click", () => setPanel(true, state.tab));

  $("composer").addEventListener("submit", (event) => {
    event.preventDefault();
    sendChat();
  });
  $("chatInput").addEventListener("input", () => {
    autosizeInput();
    updateSendState();
  });
  $("chatInput").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      sendChat();
    }
  });
}

function initPanel() {
  const wide = window.matchMedia("(min-width: 1081px)").matches;
  setPanel(wide, "preview");
  $("panelExpand").hidden = wide;
}

async function init() {
  bindEvents();
  initPanel();
  state.id = reportIdFromPath();
  if (state.id) {
    state.mode = "report";
    localStorage.setItem("report.lastId", state.id);
    await poll();
    return;
  }
  const sessionId = generalSessionFromQuery();
  if (sessionId) {
    await loadGeneralSession(sessionId);
    return;
  }
  await initNewChat();
}

init();

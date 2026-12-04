const $ = (id) => document.getElementById(id);

const STATUS_TEXT = {
  queued: "排队中",
  running: "生成中",
  succeeded: "已完成",
  failed: "生成失败",
  unknown: "未生成",
};

function toast(message, bad = false) {
  const el = $("toast");
  el.textContent = message;
  el.classList.toggle("bad", bad);
  el.classList.add("show");
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => el.classList.remove("show"), 3600);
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

function localISO(date) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function defaultDate(range) {
  const today = localISO(new Date());
  if (range && range.length === 2 && today >= range[0] && today <= range[1]) {
    return today;
  }
  return range ? range[1] : today;
}

function cityKey(city) {
  return `report.template.${city}`;
}

function loadCustom(city) {
  try {
    return JSON.parse(localStorage.getItem(cityKey(city)) || "null");
  } catch (err) {
    return null;
  }
}

function saveCustom(city, data) {
  localStorage.setItem(cityKey(city), JSON.stringify(data));
}

function replaceTitle(framework, city) {
  const lines = framework.split("\n");
  const index = lines.findIndex((line) => line.trim().startsWith("# "));
  if (index >= 0) {
    lines[index] = `# ${city}空气质量日报`;
  }
  return lines.join("\n");
}

function applyTemplate(data, city) {
  const saved = loadCustom(city);
  $("framework").value = saved?.framework || data.framework_text;
  $("formatRequirements").value =
    saved?.format || data.format_requirements;
  $("wordLimit").value = saved?.wordLimit || data.word_limit;
  renderOutline();
}

function fillCities(cities) {
  const select = $("city");
  select.innerHTML = "";
  cities.forEach((city) => {
    const option = document.createElement("option");
    option.value = city;
    option.textContent = city;
    select.appendChild(option);
  });
  select.value = cities.includes("长沙市") ? "长沙市" : cities[0];
}

function renderOutline() {
  const box = $("outlinePreview");
  const text = $("framework").value || "";
  const lines = text.split("\n");
  const chapters = [];
  for (const raw of lines) {
    const line = raw.trim();
    const heading = line.match(/^(#{1,6})\s+(.+)$/);
    if (heading) {
      const title = heading[2].trim();
      const level = heading[1].length;
      if (level >= 2 || /^[一二三四五六七八九十百]+、/.test(title)) {
        chapters.push(title);
      }
      continue;
    }
    if (
      /^[一二三四五六七八九十百]+、/.test(line) ||
      (/^\d+[.、]\s*\S+/.test(line) && line.length <= 40)
    ) {
      chapters.push(line);
    }
  }
  const unique = chapters.filter((item, index) => chapters.indexOf(item) === index);
  box.innerHTML = "";
  if (!unique.length) {
    const span = document.createElement("span");
    span.textContent = "未识别到章节，将按整篇框架生成";
    box.appendChild(span);
    return;
  }
  unique.forEach((title) => {
    const span = document.createElement("span");
    span.textContent = title;
    box.appendChild(span);
  });
}

function updateCutoff() {
  const date = $("date").value || "--";
  $("cutoff").textContent = `${date} 16:00`;
}

function setDate(value) {
  const input = $("date");
  input.value = value;
  updateCutoff();
}

async function checkHealth() {
  const el = $("health");
  try {
    const health = await api("/api/health");
    if (!health.model.ok) {
      el.className = "health bad";
      el.textContent = "环境未就绪";
      el.title = health.model.error;
      el.onclick = () => toast(health.model.error, true);
    } else if (!health.mcp.ok) {
      el.className = "health ok";
      el.textContent = "日报接口模式";
      el.title = `MCP 未接入（日报生成不受影响）\n${health.model.name}`;
      el.onclick = null;
    } else {
      el.className = "health ok";
      el.textContent = "数据源与模型已就绪";
      el.title = `${health.mcp.url} · ${health.model.name}`;
      el.onclick = null;
    }
  } catch (err) {
    el.className = "health bad";
    el.textContent = "服务不可达";
    el.title = err.message;
  }
}

function openChat(id) {
  window.location.href = `/chat/${encodeURIComponent(id)}`;
}

async function generate() {
  const city = $("city").value;
  const date = $("date").value;
  const framework = $("framework").value.trim();
  if (!city || !date || !framework) {
    $("formError").textContent = "请填写完整的报告对象、日期和报告框架";
    return;
  }
  const wordLimit = parseInt($("wordLimit").value, 10);
  if (!Number.isFinite(wordLimit) || wordLimit < 300 || wordLimit > 8000) {
    $("formError").textContent = "正文篇幅需在 300 ~ 8000 字之间";
    return;
  }
  $("formError").textContent = "";
  $("generateBtn").disabled = true;
  $("generateBtn").textContent = "提交中…";

  try {
    const data = await api("/api/reports", {
      method: "POST",
      body: JSON.stringify({
        title: `${city}空气质量日报`,
        city,
        date,
        framework_text: framework,
        format_requirements: $("formatRequirements").value.trim(),
        word_limit: wordLimit,
        export_format: $("exportFormat").value,
      }),
    });
    localStorage.setItem("report.lastId", data.id);
    openChat(data.id);
  } catch (err) {
    $("formError").textContent = err.message;
    $("generateBtn").disabled = false;
    $("generateBtn").textContent = "✦ 生成报告";
    toast(err.message, true);
  }
}

async function openHistory() {
  $("historyDrawer").classList.add("open");
  $("historyDrawer").setAttribute("aria-hidden", "false");
  $("drawerMask").classList.add("show");
  await loadHistory();
}

function closeHistory() {
  $("historyDrawer").classList.remove("open");
  $("historyDrawer").setAttribute("aria-hidden", "true");
  $("drawerMask").classList.remove("show");
}

async function loadHistory() {
  const list = $("historyList");
  list.innerHTML = '<div class="history-empty">加载中…</div>';
  try {
    const data = await api("/api/reports");
    if (!data.reports.length) {
      list.innerHTML = '<div class="history-empty">还没有历史报告</div>';
      return;
    }
    list.innerHTML = "";
    data.reports.forEach((item) => {
      const div = document.createElement("div");
      div.className = "history-item";
      const status = STATUS_TEXT[item.status] || item.status;
      div.innerHTML = `
        <h3>${escapeHTML(item.title || item.id)}</h3>
        <p>
          <span>${escapeHTML(item.city)} · ${escapeHTML(item.date)}</span>
          <span class="tag">${escapeHTML(status)}</span>
          <span>${item.word_count ? item.word_count + " 字" : ""}</span>
          <span>${escapeHTML(item.created_at || "")}</span>
        </p>`;
      div.addEventListener("click", () => {
        closeHistory();
        openChat(item.id);
      });
      list.appendChild(div);
    });
  } catch (err) {
    list.innerHTML = `<div class="history-empty">${escapeHTML(err.message)}</div>`;
  }
}

function escapeHTML(text) {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function bindEvents() {
  $("generateBtn").addEventListener("click", generate);
  $("historyBtn").addEventListener("click", openHistory);
  $("closeHistory").addEventListener("click", closeHistory);
  $("drawerMask").addEventListener("click", closeHistory);

  $("date").addEventListener("change", () => {
    updateCutoff();
    document.querySelectorAll(".chip").forEach((chip) => {
      chip.classList.remove("active");
    });
  });

  document.querySelectorAll(".chip[data-day]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const offset = parseInt(chip.dataset.day, 10);
      const date = new Date();
      date.setDate(date.getDate() + offset);
      setDate(localISO(date));
      document.querySelectorAll(".chip").forEach((item) => {
        item.classList.toggle("active", item === chip);
      });
    });
  });

  $("city").addEventListener("change", async () => {
    const city = $("city").value;
    try {
      const data = await api(`/api/template?city=${encodeURIComponent(city)}`);
      applyTemplate(data, city);
      $("framework").value = replaceTitle($("framework").value, city);
      renderOutline();
    } catch (err) {
      toast(err.message, true);
    }
  });

  $("framework").addEventListener("input", renderOutline);

  $("editFramework").addEventListener("click", () => {
    const wrap = $("frameworkWrap");
    const expanded = wrap.classList.toggle("expanded");
    $("editFramework").textContent = expanded ? "收起编辑" : "整篇编辑";
    if (expanded) $("framework").focus();
  });

  $("saveTemplate").addEventListener("click", () => {
    const city = $("city").value;
    saveCustom(city, {
      framework: $("framework").value,
      format: $("formatRequirements").value,
      wordLimit: $("wordLimit").value,
    });
    toast(`已保存 ${city} 的报告模板`);
  });

  $("resetTemplate").addEventListener("click", async () => {
    const city = $("city").value;
    localStorage.removeItem(cityKey(city));
    try {
      const data = await api(`/api/template?city=${encodeURIComponent(city)}`);
      applyTemplate(data, city);
      toast("已恢复默认模板");
    } catch (err) {
      toast(err.message, true);
    }
  });
}

async function init() {
  bindEvents();
  try {
    let template = await api("/api/template");
    fillCities(template.cities);
    const wanted = new URLSearchParams(window.location.search).get("city");
    if (wanted && template.cities.includes(wanted)) {
      $("city").value = wanted;
      template = await api(`/api/template?city=${encodeURIComponent(wanted)}`);
    }
    const dateInput = $("date");
    dateInput.min = template.date_range[0];
    dateInput.max = template.date_range[1];
    setDate(localStorage.getItem("report.date") || defaultDate(template.date_range));
    dateInput.addEventListener("change", () => {
      localStorage.setItem("report.date", dateInput.value);
    });
    applyTemplate(template, $("city").value);
  } catch (err) {
    toast(`加载模板失败：${err.message}`, true);
  }
  checkHealth();
}

init();

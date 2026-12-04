"use strict";
const $ = (id) => document.getElementById(id);
const fmt = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });
const clock = (ts) =>
  new Date(ts * 1000).toLocaleTimeString("ru-RU", {
    hour: "2-digit",
    minute: "2-digit",
  });
const percent = (n) => (n == null ? "—" : fmt.format(n) + "%");
const statuses = {
  ready: ["Готов", "good"],
  cooldown: ["Пауза", "warn"],
  exhausted: ["Квота исчерпана", "warn"],
  validation_required: ["Нужна проверка", "warn"],
  auth_error: ["Нужен вход", "bad"],
};
const titles = {
  overview: "Обзор пула",
  accounts: "Аккаунты",
  settings: "Настройки",
};
let state,
  view,
  polling,
  loading = false,
  saving = false,
  dirty = false;

const loginMessages = {
  added: "Аккаунт добавлен. Пул запрашивает квоты.",
  updated: "Вход обновлён для существующего аккаунта.",
  cancelled: "Вы отменили вход в Google.",
  failed: "Не удалось завершить вход. Попробуйте снова.",
  expired: "Ссылка для входа устарела. Начните вход заново.",
};
let loginStarting = false;
function loginMessage(text) {
  $("loginStatus").textContent = text;
  $("loginStatus").hidden = false;
}
$("addAccount").onclick = async () => {
  if (loginStarting) return;
  loginStarting = true;
  $("addAccount").disabled = true;
  loginMessage("Открываем страницу входа Google…");
  try {
    const response = await fetch("/api/accounts/login", { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    location.assign(result.url);
  } catch (e) {
    loginStarting = false;
    $("addAccount").disabled = !state?.editable;
    loginMessage(e.message || "Не удалось начать вход.");
  }
};
window.addEventListener("pageshow", () => {
  if (loginStarting) {
    loginStarting = false;
    $("loginStatus").hidden = true;
    refresh();
  }
});

function navigate() {
  const [name, result] = location.hash.slice(1).split("/");
  if (
    name === "accounts" &&
    Object.prototype.hasOwnProperty.call(loginMessages, result)
  ) {
    loginMessage(loginMessages[result]);
    history.replaceState(null, "", "#accounts");
  }
  view = Object.prototype.hasOwnProperty.call(titles, name) ? name : "overview";
  $("title").textContent = titles[view];
  document.title = "AGY Pool · " + titles[view];
  $("overview").hidden = view !== "overview";
  $("settings").hidden = view !== "settings";
  $("accountSection").hidden = view === "settings";
  $("filterWrap").hidden = view !== "accounts";
  document.querySelectorAll("nav a").forEach((a) => {
    if (a.hash === "#" + view) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  if (state) render();
}

function quotaCell(value, tag = "") {
  const cell = document.createElement("td");
  cell.textContent = percent(value) + tag;
  return cell;
}

function table() {
  if (!state) return;
  const visible = state.accounts.filter(
    (a) =>
      view !== "accounts" ||
      $("filter").value === "all" ||
      (a.status === "ready") === ($("filter").value === "ready"),
  );
  $("rowsCount").textContent = fmt.format(visible.length);
  const rows = visible.map((a) => {
    const row = document.createElement("tr");
    row.insertCell().textContent = a.label + (a.active ? " · CLI" : "");
    const status = document.createElement("span");
    const [label, tone] = statuses[a.status];
    status.className = "status " + tone;
    status.textContent = label;
    row.insertCell().append(status);
    row.insertCell().textContent = fmt.format(a.count);
    row.append(
      quotaCell(
        a.short ?? a.legacy,
        a.free ? " Free" : a.legacy != null ? " общ." : "",
      ),
    );
    row.append(quotaCell(a.free ? null : a.week));
    const time = row.insertCell();
    time.textContent = a.updated
      ? new Date(a.updated * 1000).toLocaleString("ru-RU", {
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
        })
      : "—";
    return row;
  });
  $("rows").replaceChildren(...rows);
  $("empty").hidden = !!rows.length;
  $("empty").textContent = state.accounts.length
    ? "Нет аккаунтов с таким статусом."
    : state.editable
      ? "Добавьте первый Google-аккаунт для работы с пулом."
      : "Для добавления аккаунта запустите комплект Docker или установите agy-pool.";
}

function draw() {
  if (!state || view !== "overview") return;
  const minutes = Number($("period").value);
  const step = minutes === 240 ? 300 : minutes === 60 ? 120 : 30;
  const bins = Array((minutes * 60) / step).fill(0);
  const start = state.now - minutes * 60;
  for (const ts of state.events) {
    if (ts > start && ts <= state.now)
      bins[Math.min(bins.length - 1, Math.floor((ts - start) / step))]++;
  }
  const total = bins.reduce((a, b) => a + b, 0);
  const peak = Math.max(...bins);
  const label =
    fmt.format(total) +
    " за период · интервал " +
    (step < 60 ? step + " с" : step / 60 + " мин");
  $("activity").textContent = label;
  const canvas = $("graph");
  canvas.setAttribute("aria-label", label + ". Максимум за интервал: " + peak);
  const w = canvas.clientWidth,
    h = canvas.clientHeight,
    dpr = window.devicePixelRatio || 1;
  if (!w || !h) return;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  const left = 31,
    right = w - 19,
    bottom = h - 23,
    top = 9;
  const ymax = Math.max(3, Math.ceil(peak / 3) * 3);
  ctx.font = "11px ui-monospace, Menlo, monospace";
  ctx.fillStyle = "#b9aaba";
  ctx.strokeStyle = "#413743";
  ctx.lineWidth = 1;
  ctx.textAlign = "right";
  for (let i = 0; i <= 3; i++) {
    const y = bottom - ((bottom - top) * i) / 3;
    ctx.fillText(String((ymax * i) / 3), left - 7, y + 3);
    ctx.beginPath();
    ctx.moveTo(left, y);
    ctx.lineTo(right, y);
    ctx.stroke();
  }
  ctx.textAlign = "center";
  for (let i = 0; i <= 4; i++) {
    const x = left + ((right - left) * i) / 4;
    ctx.fillText(clock(start + (minutes * 60 * i) / 4), x, h - 4);
  }
  const points = bins.map((n, i) => [
    left + ((right - left) * (i + 0.5)) / bins.length,
    bottom - ((bottom - top) * n) / ymax,
  ]);
  ctx.beginPath();
  points.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
  ctx.strokeStyle = "#ffb389";
  ctx.lineWidth = 2.4;
  ctx.lineJoin = "round";
  ctx.stroke();
  ctx.lineTo(points[points.length - 1][0], bottom);
  ctx.lineTo(points[0][0], bottom);
  ctx.closePath();
  const fill = ctx.createLinearGradient(0, top, 0, bottom);
  fill.addColorStop(0, "#ffb3893d");
  fill.addColorStop(1, "#ffb38905");
  ctx.fillStyle = fill;
  ctx.fill();
}

function controls() {
  $("strategy").disabled = !state?.editable || saving;
  $("save").disabled = !state?.editable || !dirty || saving;
}

function render() {
  const { accounts, gateway, strategy, editable } = state;
  $("addAccount").disabled = !editable || loginStarting;
  $("health").textContent = gateway.online ? "Шлюз онлайн" : "Шлюз офлайн";
  $("health").className = gateway.online ? "online" : "offline";
  $("total").textContent = fmt.format(
    accounts.reduce((s, a) => s + a.count, 0),
  );
  $("inflight").textContent =
    gateway.inFlight == null ? "—" : fmt.format(gateway.inFlight);
  $("accountTotal").textContent = fmt.format(accounts.length);
  const ready = accounts.filter((a) => a.status === "ready").length;
  $("ready").textContent =
    "Готовы: " + ready + " · С ограничениями: " + (accounts.length - ready);
  for (const key of ["short", "week"]) {
    const values = accounts
      .filter((a) => !a.free && a[key] != null)
      .map((a) => a[key]);
    const avg = values.length
      ? values.reduce((x, y) => x + y, 0) / values.length
      : null;
    $(key).value = avg ?? 0;
    $(key + "Text").textContent = percent(avg);
  }
  if (!dirty && !saving) $("strategy").value = strategy || "";
  $("strategyHint").textContent = editable
    ? "Применяется к новым запросам пула."
    : "Для записи установите agy-pool в PATH и перезапустите панель.";
  controls();
  table();
  draw();
  $("stamp").textContent =
    "Снимок на " + new Date(state.now * 1000).toLocaleTimeString("ru-RU");
}

async function refresh() {
  if (loading) return;
  loading = true;
  $("refresh").disabled = true;
  try {
    const response = await fetch("/api/state");
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    state = data;
    render();
    $("error").hidden = true;
  } catch (e) {
    $("error").textContent =
      (e.message || "Ошибка чтения.") +
      (state ? " Показан предыдущий снимок." : "");
    $("error").hidden = false;
    $("health").textContent = "Нет данных";
    $("health").className = "offline";
  } finally {
    loading = false;
    $("refresh").disabled = false;
  }
}

function schedule() {
  clearInterval(polling);
  const seconds = Number($("interval").value);
  if (seconds > 0)
    polling = setInterval(() => {
      if (!document.hidden) refresh();
    }, seconds * 1000);
}
$("save").onclick = async () => {
  const strategy = $("strategy").value;
  saving = true;
  controls();
  try {
    const response = await fetch("/api/strategy", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ strategy }),
    });
    if (!response.ok) throw new Error((await response.json()).error);
    dirty = false;
    state.strategy = strategy;
    $("saved").textContent = "Стратегия сохранена в agy-pool.";
    await refresh();
  } catch (e) {
    $("saved").textContent = e.message || "Не удалось сохранить.";
  } finally {
    saving = false;
    controls();
  }
};
$("strategy").onchange = () => {
  dirty = $("strategy").value !== state?.strategy;
  $("saved").textContent = "";
  controls();
};
$("filter").onchange = table;
$("period").onchange = draw;
$("refresh").onclick = refresh;
let interval = "5";
try {
  interval = localStorage.getItem("agy-poll") || interval;
} catch {}
$("interval").value = ["0", "5", "15", "30"].includes(interval)
  ? interval
  : "5";
$("interval").onchange = () => {
  try {
    localStorage.setItem("agy-poll", $("interval").value);
  } catch {}
  schedule();
};
window.addEventListener("hashchange", navigate);
new ResizeObserver(draw).observe($("graph").parentElement);
navigate();
refresh();
schedule();

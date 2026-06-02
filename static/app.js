"use strict";

const elements = {
  clock: document.getElementById("clock"),
  camera: document.getElementById("camera"),
  cameraEmpty: document.getElementById("cameraEmpty"),
  startCamera: document.getElementById("startCamera"),
  stopCamera: document.getElementById("stopCamera"),
  cameraSource: document.getElementById("cameraSource"),
  refreshSources: document.getElementById("refreshSources"),
  peopleCount: document.getElementById("peopleCount"),
  scoreThreshold: document.getElementById("scoreThreshold"),
  scoreValue: document.getElementById("scoreValue"),
  visionStatus: document.getElementById("visionStatus"),
  refreshCo2: document.getElementById("refreshCo2"),
  co2Value: document.getElementById("co2Value"),
  co2Band: document.getElementById("co2Band"),
  temperatureValue: document.getElementById("temperatureValue"),
  humidityValue: document.getElementById("humidityValue"),
  co2Updated: document.getElementById("co2Updated"),
  sensorValue: document.getElementById("sensorValue"),
  sensorList: document.getElementById("sensorList"),
  co2Status: document.getElementById("co2Status"),
  co2History: document.getElementById("co2History"),
  congestionLevel: document.getElementById("congestionLevel"),
  congestionScore: document.getElementById("congestionScore"),
  congestionBasis: document.getElementById("congestionBasis"),
  congestionScale: document.getElementById("congestionScale"),
};

const state = {
  cameraActive: false,
  visionTimer: null,
  visionPolling: false,
  visionInFlight: false,
  co2History: [],
  peopleCount: 0,
  latestCo2: null,
};

const CONGESTION_LEVELS = [
  { key: "clear", label: "すいてる", min: 0, className: "clear" },
  { key: "calm", label: "ゆったり", min: 20, className: "calm" },
  { key: "lively", label: "にぎやか", min: 40, className: "lively" },
  { key: "crowded", label: "混雑", min: 60, className: "crowded" },
  { key: "packed", label: "超満員", min: 80, className: "packed" },
];

function formatClock() {
  const now = new Date();
  elements.clock.textContent = now.toLocaleTimeString("ja-JP", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function formatDateTime(value) {
  if (!value) {
    return "--";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return String(value);
  }
  return date.toLocaleTimeString("ja-JP", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}


async function fetchJsonWithTimeout(url, timeoutMs) {
  const options = { cache: "no-store" };
  let timer = null;
  if ("AbortController" in window) {
    const controller = new AbortController();
    options.signal = controller.signal;
    timer = window.setTimeout(() => controller.abort(), timeoutMs);
  }
  try {
    const response = await fetch(url, options);
    return response.json();
  } finally {
    if (timer !== null) {
      window.clearTimeout(timer);
    }
  }
}

function scheduleVisionPoll(delayMs) {
  if (!state.visionPolling) {
    return;
  }
  if (state.visionTimer) {
    window.clearTimeout(state.visionTimer);
  }
  state.visionTimer = window.setTimeout(refreshVision, delayMs);
}

function setVisionStatus(message) {
  elements.visionStatus.textContent = message;
}

function setCameraButtons(active) {
  elements.startCamera.disabled = active;
  elements.stopCamera.disabled = !active;
}

function startVisionPolling() {
  stopVisionPolling();
  state.visionPolling = true;
  refreshVision();
}

function stopVisionPolling() {
  state.visionPolling = false;
  if (state.visionTimer) {
    window.clearTimeout(state.visionTimer);
    state.visionTimer = null;
  }
}

async function refreshVision() {
  if (state.visionInFlight) {
    scheduleVisionPoll(250);
    return;
  }
  state.visionInFlight = true;
  try {
    const data = await fetchJsonWithTimeout("/api/vision", 2500);
    const count = Number(data.count) || 0;
    state.peopleCount = count;
    elements.peopleCount.textContent = String(count);
    updateCongestionView();
    if (state.cameraActive || data.active) {
      const updated = data.updated_at ? ` / ${formatDateTime(data.updated_at)}` : "";
      setVisionStatus(data.ok ? `Jetson Nano カメラ稼働中${updated}` : data.message || "Jetson Nano カメラ待機中");
    }
  } catch (error) {
    if (state.cameraActive) {
      const message = error.name === "AbortError" ? "人数取得タイムアウト" : `人数取得エラー: ${error.message}`;
      setVisionStatus(message);
    }
  } finally {
    state.visionInFlight = false;
    scheduleVisionPoll(1000);
  }
}

async function loadCameraSourceList() {
  try {
    const [sourcesData, visionData] = await Promise.all([
      fetchJsonWithTimeout("/api/camera/sources", 5000),
      fetchJsonWithTimeout("/api/vision", 2500),
    ]);
    const currentSource = visionData && visionData.source ? String(visionData.source) : "";
    const select = elements.cameraSource;
    select.innerHTML = "";
    const sources = sourcesData && Array.isArray(sourcesData.sources) ? sourcesData.sources : [];
    if (!sources.length) {
      sources.push({ value: "0", label: "カメラ 0" });
    }
    sources.forEach((src) => {
      const opt = document.createElement("option");
      opt.value = src.value;
      opt.textContent = src.label;
      if (src.value === currentSource) {
        opt.selected = true;
      }
      select.appendChild(opt);
    });
  } catch (_error) {
    if (!elements.cameraSource.options.length) {
      const opt = document.createElement("option");
      opt.value = "0";
      opt.textContent = "カメラ 0";
      elements.cameraSource.appendChild(opt);
    }
  }
}

async function switchCameraSource(source) {
  const wasActive = state.cameraActive;
  if (wasActive) {
    await stopCamera();
  }
  try {
    await fetch("/api/camera/source", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source }),
    });
  } catch (_error) {
    // ignore; next camera start will use the updated source
  }
  if (wasActive) {
    startCamera();
  }
}

async function startCamera() {
  const threshold = Number(elements.scoreThreshold.value).toFixed(2);
  state.cameraActive = true;
  setCameraButtons(true);
  elements.cameraEmpty.classList.add("hidden");
  elements.camera.src = `/camera.mjpg?threshold=${encodeURIComponent(threshold)}&ts=${Date.now()}`;
  setVisionStatus("Jetson Nano のカメラを起動中");
  startVisionPolling();
}

async function stopCamera() {
  state.cameraActive = false;
  stopVisionPolling();
  elements.camera.removeAttribute("src");
  elements.cameraEmpty.classList.remove("hidden");
  setCameraButtons(false);
  state.peopleCount = 0;
  elements.peopleCount.textContent = "0";
  updateCongestionView();
  setVisionStatus("Jetson Nano カメラ停止中");
  try {
    await fetch("/api/camera/stop", { cache: "no-store" });
  } catch (_error) {
    // The stream may already be closed; the visible stopped state is still correct.
  }
}

function co2Band(ppm) {
  if (typeof ppm !== "number") {
    return { label: "未取得", className: "unknown" };
  }
  if (ppm < 800) {
    return { label: "良好", className: "good" };
  }
  if (ppm < 1000) {
    return { label: "注意", className: "watch" };
  }
  if (ppm < 1500) {
    return { label: "換気推奨", className: "watch" };
  }
  return { label: "要換気", className: "bad" };
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function scaleClamped(value, min, max) {
  if (!Number.isFinite(value) || max <= min) {
    return 0;
  }
  return clamp((value - min) / (max - min), 0, 1);
}

function percentile(values, ratio) {
  const clean = values.filter(Number.isFinite).sort((a, b) => a - b);
  if (clean.length === 0) {
    return null;
  }
  const index = (clean.length - 1) * ratio;
  const lower = Math.floor(index);
  const upper = Math.ceil(index);
  if (lower === upper) {
    return clean[lower];
  }
  return clean[lower] + (clean[upper] - clean[lower]) * (index - lower);
}

function co2Values() {
  return state.co2History.map((item) => Number(item.value)).filter(Number.isFinite);
}

function recentCo2Trend(values) {
  if (values.length < 3) {
    return null;
  }
  const compareIndex = Math.max(0, values.length - 6);
  return values[values.length - 1] - values[compareIndex];
}

function congestionLevelForScore(score) {
  return CONGESTION_LEVELS.reduce((selected, level) => (score >= level.min ? level : selected), CONGESTION_LEVELS[0]);
}

function renderCongestionScale(activeKey) {
  elements.congestionScale.innerHTML = "";
  CONGESTION_LEVELS.forEach((level) => {
    const step = document.createElement("div");
    const active = level.key === activeKey;
    step.className = `congestion-step anime-level-font ${level.className}${active ? " active" : ""}`;
    step.textContent = level.label;
    step.setAttribute("aria-current", active ? "true" : "false");
    elements.congestionScale.appendChild(step);
  });
}

function updateCongestionView() {
  const ppm = state.latestCo2;
  if (typeof ppm !== "number") {
    elements.congestionLevel.textContent = "判定中";
    elements.congestionLevel.className = "congestion-level anime-level-font unknown";
    elements.congestionScore.textContent = "--";
    elements.congestionScore.className = "congestion-score unknown";
    elements.congestionBasis.textContent = "人数・CO2 履歴を待機中";
    renderCongestionScale(null);
    return;
  }

  const count = Math.max(0, Number(state.peopleCount) || 0);
  const values = co2Values();
  const baseline = values.length >= 4 ? percentile(values, 0.2) : null;
  const trend = recentCo2Trend(values);

  const co2Score = scaleClamped(ppm, 600, 1500) * 48;
  const baselineScore = baseline === null ? 0 : scaleClamped(ppm - baseline, 60, 520) * 24;
  const trendScore = trend === null ? 0 : scaleClamped(trend, 20, 180) * 12;
  const peopleScore = count <= 0 ? 0 : Math.min(32, 10 + count * 7);
  const score = Math.round(clamp(co2Score + baselineScore + trendScore + peopleScore, 0, 100));
  const level = congestionLevelForScore(score);

  const baselineText = baseline === null ? "履歴基準 --" : `履歴基準 ${Math.round(baseline)} ppm`;
  const trendText = trend === null ? "直近変化 --" : `直近変化 ${trend >= 0 ? "+" : ""}${Math.round(trend)} ppm`;

  elements.congestionLevel.textContent = level.label;
  elements.congestionLevel.className = `congestion-level anime-level-font ${level.className}`;
  elements.congestionScore.textContent = `${score}/100`;
  elements.congestionScore.className = `congestion-score ${level.className}`;
  elements.congestionBasis.textContent = `人数 ${count}人 / CO2 ${Math.round(ppm)} ppm / ${baselineText} / ${trendText}`;
  renderCongestionScale(level.key);
}

function drawHistory() {
  const canvas = elements.co2History;
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 720;
  const height = canvas.clientHeight || 160;
  if (canvas.width !== Math.floor(width * dpr) || canvas.height !== Math.floor(height * dpr)) {
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#fbfcfd";
  ctx.fillRect(0, 0, width, height);

  const padding = { top: 14, right: 14, bottom: 24, left: 42 };
  const values = state.co2History.map((item) => item.value);
  const min = Math.min(400, ...values);
  const max = Math.max(1600, ...values);
  const span = max - min || 1;
  const plotWidth = width - padding.left - padding.right;
  const plotHeight = height - padding.top - padding.bottom;

  ctx.strokeStyle = "#d9e2e6";
  ctx.lineWidth = 1;
  [800, 1000, 1500].forEach((lineValue) => {
    const y = padding.top + plotHeight - ((lineValue - min) / span) * plotHeight;
    ctx.beginPath();
    ctx.moveTo(padding.left, y);
    ctx.lineTo(width - padding.right, y);
    ctx.stroke();
  });

  ctx.fillStyle = "#667780";
  ctx.font = "12px system-ui, sans-serif";
  ctx.textAlign = "right";
  [800, 1000, 1500].forEach((lineValue) => {
    const y = padding.top + plotHeight - ((lineValue - min) / span) * plotHeight;
    ctx.fillText(String(lineValue), padding.left - 8, y - 7);
  });

  if (values.length < 2) {
    ctx.textAlign = "center";
    ctx.fillText("CO2 履歴", width / 2, height / 2);
    return;
  }

  ctx.strokeStyle = "#0d7f7a";
  ctx.lineWidth = 3;
  ctx.beginPath();
  state.co2History.forEach((item, index) => {
    const x = padding.left + (index / Math.max(1, state.co2History.length - 1)) * plotWidth;
    const y = padding.top + plotHeight - ((item.value - min) / span) * plotHeight;
    if (index === 0) {
      ctx.moveTo(x, y);
    } else {
      ctx.lineTo(x, y);
    }
  });
  ctx.stroke();

  const last = state.co2History[state.co2History.length - 1];
  const x = padding.left + plotWidth;
  const y = padding.top + plotHeight - ((last.value - min) / span) * plotHeight;
  ctx.fillStyle = "#0d7f7a";
  ctx.beginPath();
  ctx.arc(x, y, 5, 0, Math.PI * 2);
  ctx.fill();
}

function sameSensor(a, b) {
  if (!a || !b) {
    return false;
  }
  return (a.number && a.number === b.number) || (a.name === b.name && a.timestamp === b.timestamp);
}

function renderSensorList(sensors, selected) {
  const list = elements.sensorList;
  list.innerHTML = "";
  if (!Array.isArray(sensors) || sensors.length === 0) {
    const empty = document.createElement("div");
    empty.className = "sensor-empty";
    empty.textContent = "センサー一覧なし";
    list.appendChild(empty);
    return;
  }

  sensors
    .slice()
    .sort((a, b) => (b.co2 || -1) - (a.co2 || -1))
    .forEach((sensor) => {
      const row = document.createElement("div");
      row.className = `sensor-row${sameSensor(sensor, selected) ? " selected" : ""}`;

      const main = document.createElement("div");
      main.className = "sensor-main";

      const name = document.createElement("span");
      name.className = "sensor-name";
      name.textContent = sensor.name || sensor.number || "Airoco sensor";

      const meta = document.createElement("span");
      meta.className = "sensor-meta";
      const parts = [];
      if (sensor.temperature != null) {
        parts.push(`${sensor.temperature} ℃`);
      }
      if (sensor.humidity != null) {
        parts.push(`${sensor.humidity} %`);
      }
      if (sensor.timestamp) {
        parts.push(formatDateTime(sensor.timestamp));
      }
      meta.textContent = parts.join(" / ") || "--";

      const co2 = document.createElement("div");
      co2.className = "sensor-co2";
      co2.textContent = sensor.co2 == null ? "-- ppm" : `${Math.round(sensor.co2)} ppm`;

      main.appendChild(name);
      main.appendChild(meta);
      row.appendChild(main);
      row.appendChild(co2);
      list.appendChild(row);
    });
}

function updateCo2View(data) {
  const ppm = typeof data.co2 === "number" ? data.co2 : null;
  state.latestCo2 = ppm;
  if (ppm === null) {
    elements.co2Value.textContent = "--";
  } else {
    elements.co2Value.textContent = String(Math.round(ppm));
    state.co2History.push({ value: ppm, at: new Date() });
    if (state.co2History.length > 36) {
      state.co2History.shift();
    }
  }

  const band = co2Band(ppm);
  elements.co2Band.textContent = band.label;
  elements.co2Band.className = `co2-band ${band.className}`;
  elements.temperatureValue.textContent = data.temperature == null ? "--" : `${data.temperature} ℃`;
  elements.humidityValue.textContent = data.humidity == null ? "--" : `${data.humidity} %`;
  elements.co2Updated.textContent = formatDateTime(data.fetched_at || data.measured_at);
  elements.sensorValue.textContent = data.sensor && data.sensor.name ? data.sensor.name : "代表値";
  renderSensorList(data.sensors || [], data.sensor);

  if (data.ok) {
    const mode = data.demo ? "デモ値" : "Airoco";
    elements.co2Status.textContent = `${mode}: ${formatDateTime(data.measured_at || data.fetched_at)}`;
  } else {
    elements.co2Status.textContent = data.message || "CO2 を取得できません";
  }
  updateCongestionView();
  drawHistory();
}

async function refreshCo2() {
  elements.refreshCo2.disabled = true;
  elements.co2Status.textContent = "Airoco へ接続中";
  try {
    const response = await fetch("/api/co2", { cache: "no-store" });
    const data = await response.json();
    updateCo2View(data);
  } catch (error) {
    elements.co2Status.textContent = `CO2 取得エラー: ${error.message}`;
  } finally {
    elements.refreshCo2.disabled = false;
  }
}

function bindEvents() {
  elements.startCamera.addEventListener("click", startCamera);
  elements.stopCamera.addEventListener("click", stopCamera);
  elements.cameraSource.addEventListener("change", () => {
    const source = elements.cameraSource.value;
    if (source) {
      switchCameraSource(source);
    }
  });
  elements.refreshSources.addEventListener("click", loadCameraSourceList);
  elements.refreshCo2.addEventListener("click", refreshCo2);
  elements.scoreThreshold.addEventListener("input", () => {
    elements.scoreValue.textContent = Number(elements.scoreThreshold.value).toFixed(2);
  });
  elements.scoreThreshold.addEventListener("change", () => {
    if (state.cameraActive) {
      startCamera();
    }
  });
  elements.camera.addEventListener("error", () => {
    if (state.cameraActive) {
      setVisionStatus("Jetson Nano のカメラ映像を取得できません");
      refreshVision();
    }
  });
  window.addEventListener("resize", drawHistory);
}

async function boot() {
  bindEvents();
  formatClock();
  window.setInterval(formatClock, 1000);
  setVisionStatus("Jetson Nano のカメラ配信を開始できます");
  renderCongestionScale(null);
  updateCongestionView();
  loadCameraSourceList();
  refreshVision();
  refreshCo2();
  window.setInterval(refreshCo2, 30000);
  drawHistory();
}

boot();


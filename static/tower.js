"use strict";

const elements = {
  clock: document.getElementById("clock"),
  camera: document.getElementById("camera"),
  cameraEmpty: document.getElementById("cameraEmpty"),
  startCamera: document.getElementById("startCamera"),
  stopCamera: document.getElementById("stopCamera"),
  dropPiece: document.getElementById("dropPiece"),
  resetGame: document.getElementById("resetGame"),
  peopleCount: document.getElementById("peopleCount"),
  scoreThreshold: document.getElementById("scoreThreshold"),
  scoreValue: document.getElementById("scoreValue"),
  visionStatus: document.getElementById("visionStatus"),
  canvas: document.getElementById("towerCanvas"),
  gameStatus: document.getElementById("gameStatus"),
  redScore: document.getElementById("redScore"),
  blueScore: document.getElementById("blueScore"),
  redScorePanel: document.getElementById("redScorePanel"),
  blueScorePanel: document.getElementById("blueScorePanel"),
  towerHeight: document.getElementById("towerHeight"),
  stabilityValue: document.getElementById("stabilityValue"),
  turnBadge: document.getElementById("turnBadge"),
};

const matter = window.Matter;
const ctx = elements.canvas.getContext("2d");
const teams = {
  red: {
    label: "赤チーム",
    color: "#d9423a",
    dark: "#a62420",
    soft: "rgba(217, 66, 58, 0.18)",
  },
  blue: {
    label: "青チーム",
    color: "#1b75bc",
    dark: "#124c86",
    soft: "rgba(27, 117, 188, 0.18)",
  },
};

const state = {
  cameraActive: false,
  visionTimer: null,
  visionPolling: false,
  visionInFlight: false,
  animationFrame: null,
  capturing: false,
  lastFrameTime: 0,
  lastVision: {
    count: 0,
    boxes: [],
    frameWidth: 640,
    frameHeight: 480,
  },
  pieces: [],
  activeTeam: "red",
  dropX: 0.5,
  sweep: 0,
  falls: 0,
  engine: null,
  platform: null,
};

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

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

function board() {
  const width = elements.canvas.width;
  const height = elements.canvas.height;
  return {
    x: 54,
    y: 34,
    width: width - 108,
    height: height - 88,
    platformY: height - 56,
    platformWidth: 382,
    platformHeight: 28,
  };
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
  elements.dropPiece.disabled = !active || state.capturing || !matter;
  elements.dropPiece.textContent = state.capturing ? "切り取り中" : "切り取って落とす";
}

function largestBox(boxes) {
  if (!Array.isArray(boxes) || boxes.length === 0) {
    return null;
  }
  return boxes.reduce((best, box) => {
    const area = (box.width || 0) * (box.height || 0);
    const bestArea = (best.width || 0) * (best.height || 0);
    return area > bestArea ? box : best;
  }, boxes[0]);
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
    const count = Number(data.count || 0);
    state.lastVision = {
      count,
      boxes: Array.isArray(data.boxes) ? data.boxes : [],
      frameWidth: Number(data.frame_width || data.width || 640),
      frameHeight: Number(data.frame_height || data.height || 480),
    };
    elements.peopleCount.textContent = String(count);

    const box = largestBox(state.lastVision.boxes);
    if (box && state.lastVision.frameWidth > 0) {
      state.dropX = clamp(Number(box.center_x || 0) / state.lastVision.frameWidth, 0.08, 0.92);
    }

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
    scheduleVisionPoll(500);
  }
}

function startCamera() {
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
  elements.peopleCount.textContent = "0";
  setVisionStatus("Jetson Nano カメラ停止中");
  try {
    await fetch("/api/camera/stop", { cache: "no-store" });
  } catch (_error) {
    // The stream may already be closed; the visible stopped state is still correct.
  }
}

function switchTeam() {
  state.activeTeam = state.activeTeam === "red" ? "blue" : "red";
}

function updateScoreboard() {
  let red = 0;
  let blue = 0;
  state.pieces.forEach((piece) => {
    if (piece.team === "red") {
      red += 1;
    } else {
      blue += 1;
    }
  });
  elements.redScore.textContent = String(red);
  elements.blueScore.textContent = String(blue);
  elements.towerHeight.textContent = String(state.pieces.length);
  elements.stabilityValue.textContent = String(state.falls);
  elements.turnBadge.textContent = teams[state.activeTeam].label;
  elements.redScorePanel.classList.toggle("active", state.activeTeam === "red");
  elements.blueScorePanel.classList.toggle("active", state.activeTeam === "blue");
  elements.turnBadge.classList.toggle("blue", state.activeTeam === "blue");
}

function setupPhysics() {
  if (!matter) {
    elements.gameStatus.textContent = "Matter.js を読み込めません";
    return;
  }

  const b = board();
  state.engine = matter.Engine.create();
  state.engine.gravity.y = 1.05;
  state.platform = matter.Bodies.rectangle(
    elements.canvas.width / 2,
    b.platformY + (b.platformHeight / 2),
    b.platformWidth,
    b.platformHeight,
    {
      isStatic: true,
      friction: 1,
      restitution: 0.02,
      label: "platform",
    },
  );
  matter.Composite.add(state.engine.world, state.platform);
}

function resetPhysics() {
  state.pieces.forEach((piece) => {
    if (piece.url) {
      URL.revokeObjectURL(piece.url);
    }
  });
  state.pieces = [];
  state.engine = null;
  state.platform = null;
  setupPhysics();
}

function personSize(image) {
  const aspect = image.naturalWidth > 0 && image.naturalHeight > 0 ? image.naturalWidth / image.naturalHeight : 0.48;
  let height = 154;
  let width = height * aspect;
  if (width > 190) {
    height = height * (190 / width);
    width = 190;
  }
  if (width < 58) {
    width = 58;
  }
  return {
    width: Math.round(width),
    height: Math.round(clamp(height, 108, 174)),
  };
}

function loadImageFromBlob(blob) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob);
    const image = new Image();
    image.onload = () => resolve({ image, url });
    image.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("人物画像を読み込めません"));
    };
    image.src = url;
  });
}

function currentDropX() {
  const b = board();
  return b.x + (state.dropX * b.width);
}

function addPersonPiece(image, url) {
  if (!matter || !state.engine) {
    URL.revokeObjectURL(url);
    return;
  }

  const b = board();
  const size = personSize(image);
  const team = state.activeTeam;
  const x = clamp(currentDropX(), b.x + (size.width / 2), b.x + b.width - (size.width / 2));
  const y = b.y + 44;
  const body = matter.Bodies.rectangle(x, y, size.width, size.height, {
    angle: (Math.random() - 0.5) * 0.28,
    friction: 0.92,
    frictionStatic: 1,
    frictionAir: 0.012,
    restitution: 0.08,
    density: 0.0015,
    label: "person",
  });

  matter.Body.setAngularVelocity(body, (Math.random() - 0.5) * 0.06);
  matter.Composite.add(state.engine.world, body);
  state.pieces.push({
    body,
    image,
    url,
    team,
    width: size.width,
    height: size.height,
  });

  switchTeam();
  updateScoreboard();
  elements.gameStatus.textContent = `${teams[state.activeTeam].label}の番`;
}

async function captureAndDrop() {
  if (!state.cameraActive || state.capturing) {
    return;
  }
  state.capturing = true;
  setCameraButtons(state.cameraActive);
  elements.gameStatus.textContent = "切り取り中";

  try {
    const threshold = Number(elements.scoreThreshold.value).toFixed(2);
    const response = await fetch(`/person-cutout.png?threshold=${encodeURIComponent(threshold)}&ts=${Date.now()}`, { cache: "no-store" });
    if (!response.ok) {
      let message = "人物を切り取れません";
      try {
        const data = await response.json();
        message = data.message || message;
      } catch (_error) {
        // Keep the generic message when the server did not return JSON.
      }
      elements.gameStatus.textContent = message;
      return;
    }

    const blob = await response.blob();
    const loaded = await loadImageFromBlob(blob);
    addPersonPiece(loaded.image, loaded.url);
  } catch (error) {
    elements.gameStatus.textContent = `切り取りエラー: ${error.message}`;
  } finally {
    state.capturing = false;
    setCameraButtons(state.cameraActive);
  }
}

function resetGame() {
  resetPhysics();
  state.activeTeam = "red";
  state.falls = 0;
  updateScoreboard();
  elements.gameStatus.textContent = "赤チームの番";
  setCameraButtons(state.cameraActive);
}

function removeFallenPieces() {
  if (!matter || !state.engine) {
    return;
  }

  const kept = [];
  state.pieces.forEach((piece) => {
    const pos = piece.body.position;
    const fallen = pos.y > elements.canvas.height + 190 || pos.x < -220 || pos.x > elements.canvas.width + 220;
    if (fallen) {
      matter.Composite.remove(state.engine.world, piece.body);
      if (piece.url) {
        URL.revokeObjectURL(piece.url);
      }
      state.falls += 1;
      elements.gameStatus.textContent = `${teams[piece.team].label}の人間が落下`;
    } else {
      kept.push(piece);
    }
  });
  if (kept.length !== state.pieces.length) {
    state.pieces = kept;
    updateScoreboard();
  }
}

function updateDropPosition() {
  if (!largestBox(state.lastVision.boxes)) {
    state.sweep += 0.018;
    state.dropX = 0.5 + Math.sin(state.sweep) * 0.38;
  }
}

function drawBackground() {
  const b = board();
  ctx.clearRect(0, 0, elements.canvas.width, elements.canvas.height);
  ctx.fillStyle = "#fbfcfd";
  ctx.fillRect(0, 0, elements.canvas.width, elements.canvas.height);

  ctx.strokeStyle = "#d9e2e6";
  ctx.lineWidth = 1;
  for (let y = b.platformY; y >= b.y; y -= 70) {
    ctx.beginPath();
    ctx.moveTo(b.x, y);
    ctx.lineTo(b.x + b.width, y);
    ctx.stroke();
  }

  const platformX = (elements.canvas.width - b.platformWidth) / 2;
  ctx.fillStyle = "#263238";
  ctx.fillRect(platformX, b.platformY, b.platformWidth, b.platformHeight);
  ctx.fillStyle = "#ffcb45";
  ctx.fillRect(platformX, b.platformY, b.platformWidth, 5);
}

function drawDropGuide() {
  const b = board();
  const x = clamp(currentDropX(), b.x, b.x + b.width);
  const team = teams[state.activeTeam];
  ctx.save();
  ctx.strokeStyle = team.color;
  ctx.fillStyle = team.color;
  ctx.lineWidth = 3;
  ctx.globalAlpha = state.cameraActive ? 0.88 : 0.38;
  ctx.beginPath();
  ctx.moveTo(x, b.y + 4);
  ctx.lineTo(x, b.platformY - 8);
  ctx.setLineDash([8, 10]);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.beginPath();
  ctx.moveTo(x, b.y + 4);
  ctx.lineTo(x - 13, b.y + 26);
  ctx.lineTo(x + 13, b.y + 26);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}

function drawPiece(piece) {
  const team = teams[piece.team];
  const pos = piece.body.position;
  ctx.save();
  ctx.translate(pos.x, pos.y);
  ctx.rotate(piece.body.angle);
  ctx.shadowColor = "rgba(21, 32, 38, 0.24)";
  ctx.shadowBlur = 12;
  ctx.shadowOffsetY = 6;
  ctx.fillStyle = team.soft;
  ctx.fillRect((-piece.width / 2) - 4, (-piece.height / 2) - 4, piece.width + 8, piece.height + 8);
  ctx.drawImage(piece.image, -piece.width / 2, -piece.height / 2, piece.width, piece.height);
  ctx.shadowColor = "transparent";
  ctx.lineWidth = 3;
  ctx.strokeStyle = team.dark;
  ctx.strokeRect(-piece.width / 2, -piece.height / 2, piece.width, piece.height);
  ctx.restore();
}

function drawScene() {
  drawBackground();
  state.pieces.forEach(drawPiece);
  drawDropGuide();
}

function animate(timestamp) {
  if (matter && state.engine) {
    const delta = state.lastFrameTime ? clamp(timestamp - state.lastFrameTime, 8, 34) : 16.7;
    matter.Engine.update(state.engine, delta);
    removeFallenPieces();
  }
  state.lastFrameTime = timestamp;
  updateDropPosition();
  drawScene();
  state.animationFrame = window.requestAnimationFrame(animate);
}

function bindEvents() {
  elements.startCamera.addEventListener("click", startCamera);
  elements.stopCamera.addEventListener("click", stopCamera);
  elements.dropPiece.addEventListener("click", captureAndDrop);
  elements.resetGame.addEventListener("click", resetGame);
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
  window.addEventListener("keydown", (event) => {
    if (event.code === "Space" && !event.repeat) {
      event.preventDefault();
      captureAndDrop();
    }
  });
}

function boot() {
  bindEvents();
  formatClock();
  window.setInterval(formatClock, 1000);
  setupPhysics();
  updateScoreboard();
  setCameraButtons(false);
  setVisionStatus("Jetson Nano のカメラ配信を開始できます");
  refreshVision();
  animate(0);
}

boot();

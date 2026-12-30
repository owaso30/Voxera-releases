import { getCurrentWindow, invoke, listen } from "./platform_api";
import { S } from "./strings";

const BAR_W = 278;
const BAR_H = 54;
const METER_COUNT = 18;

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text !== undefined) e.textContent = text;
  return e;
}

const root = document.getElementById("float-root")!;
root.innerHTML = "";
const stack = el("div", "float-stack");
Object.assign(stack.style, {
  display: "flex",
  flexDirection: "column",
  alignItems: "stretch",
  gap: "4px",
  width: `${BAR_W}px`,
});
const bar = el("div", "float-bar");
bar.style.setProperty("-webkit-app-region", "drag");
Object.assign(bar.style, {
  width: `${BAR_W}px`,
  height: `${BAR_H}px`,
  borderRadius: "24px",
  display: "flex",
  alignItems: "center",
  padding: "0 16px",
  gap: "10px",
  boxSizing: "border-box",
  cursor: "grab",
  background: "linear-gradient(145deg, rgba(20,24,34,0.92), rgba(12,16,24,0.92))",
  border: "1px solid rgba(96,165,250,0.35)",
  boxShadow: "0 8px 32px rgba(0,0,0,0.35)",
});

const dot = el("div", "float-dot");
Object.assign(dot.style, {
  width: "10px",
  height: "10px",
  borderRadius: "5px",
  background: "#666",
  flexShrink: "0",
});

const textWrap = el("div", "float-text-wrap");
Object.assign(textWrap.style, {
  flex: "1",
  minWidth: "0",
  display: "flex",
  flexDirection: "column",
  justifyContent: "center",
  gap: "1px",
  overflow: "hidden",
});

const textLine = el("div", "float-text-line");
Object.assign(textLine.style, {
  color: "#f6f8ff",
  fontSize: "13px",
  fontWeight: "600",
  fontFamily: '"Segoe UI", Meiryo, sans-serif',
  overflow: "hidden",
  textOverflow: "ellipsis",
  whiteSpace: "nowrap",
  lineHeight: "1.15",
});

textWrap.append(textLine);

const meter = el("canvas");
meter.width = 86;
meter.height = 20;
meter.style.display = "none";
const mctx = meter.getContext("2d")!;

bar.append(dot, textWrap, meter);

stack.append(bar);
root.append(stack);

let phase: "hidden" | "idle" | "recording" | "processing" | "ready" | "warning" = "hidden";
let hideTimer: number | undefined;
let procDots = 0;
let procTimer: number | undefined;
let level = 0;
let targetLevel = 0;
let animId: number | undefined;
let selectionCapInterval: number | undefined;

function stopSelectionCountdown() {
  if (selectionCapInterval !== undefined) {
    clearInterval(selectionCapInterval);
    selectionCapInterval = undefined;
  }
  textLine.style.whiteSpace = "nowrap";
  textLine.style.lineHeight = "1.15";
  textLine.style.fontSize = "13px";
  textLine.title = "";
}

function stopHideTimer() {
  if (hideTimer !== undefined) {
    clearTimeout(hideTimer);
    hideTimer = undefined;
  }
}

function stopProcAnim() {
  if (procTimer !== undefined) {
    clearInterval(procTimer);
    procTimer = undefined;
  }
}

function stopMeterAnim() {
  if (animId !== undefined) {
    cancelAnimationFrame(animId);
    animId = undefined;
  }
}

function drawMeter() {
  const w = meter.width;
  const h = meter.height;
  mctx.clearRect(0, 0, w, h);
  const bw = 3;
  const gap = 1;
  const n = METER_COUNT;
  const total = n * bw + (n - 1) * gap;
  const startX = (w - total) / 2;
  const active = Math.round(level * n);
  for (let i = 0; i < n; i++) {
    const x = startX + i * (bw + gap);
    const t = i / (n - 1 || 1);
    let col = `rgba(74,222,128,0.85)`;
    if (t > 0.45) col = `rgba(56,189,248,0.85)`;
    if (t > 0.78) col = `rgba(167,139,250,0.85)`;
    mctx.fillStyle = i < active ? col : "rgba(255,255,255,0.08)";
    const bh = 4 + (i / (n - 1 || 1)) * (h - 8);
    const y = h - bh;
    mctx.fillRect(x, y, bw, bh);
  }
  if (phase === "recording") {
    animId = requestAnimationFrame(tickMeter);
  }
}

function tickMeter() {
  if (targetLevel > level) level = level * 0.7 + targetLevel * 0.3;
  else level = level * 0.82 + targetLevel * 0.18;
  drawMeter();
}

function setDot(color: string, border?: string) {
  dot.style.background = color;
  dot.style.border = border || "none";
}

function showBar() {
  stopHideTimer();
  invoke("show_float_window").catch(() => {
    void getCurrentWindow().show();
  });
}

function hideBar() {
  stopProcAnim();
  stopMeterAnim();
  stopSelectionCountdown();
  meter.style.display = "none";
  getCurrentWindow().hide().catch(() => {});
  phase = "hidden";
}

function scheduleHide(ms: number) {
  stopHideTimer();
  hideTimer = window.setTimeout(() => {
    if (phase === "idle" || phase === "ready" || phase === "warning") hideBar();
  }, ms);
}

function startSelectionCountdown(capSec: number) {
  stopSelectionCountdown();
  if (!Number.isFinite(capSec) || capSec <= 0) return;
  textLine.style.fontSize = "11px";
  textLine.style.whiteSpace = "pre-line";
  textLine.style.lineHeight = "1.2";
  const deadline = performance.now() + capSec * 1000;
  const tick = () => {
    const secLeft = Math.max(
      0,
      Math.ceil((deadline - performance.now()) / 1000),
    );
    if (secLeft <= 0) {
      textLine.textContent = `${S.listening}\n${S.floatSelectionTruncated}`;
      if (selectionCapInterval !== undefined) {
        clearInterval(selectionCapInterval);
        selectionCapInterval = undefined;
      }
      return;
    }
    const mm = Math.floor(secLeft / 60);
    const ss = secLeft % 60;
    textLine.textContent = `${S.listening}\n${mm}:${String(ss).padStart(2, "0")}`;
  };
  tick();
  selectionCapInterval = window.setInterval(tick, 250);
}

void listen<Record<string, unknown>>("voxera-engine", (ev) => {
  const p = ev.payload;
  if (p.event === "float_state") {
    const fs = p as {
      phase: string;
      message?: string;
      hotkey_label?: string;
      selection_instruction_cap_sec?: number;
      selectionInstructionCapSec?: number;
    };
    stopProcAnim();
    stopMeterAnim();
    if (fs.phase === "recording") {
      phase = "recording";
      setDot("#34d399", "1px solid #6ee7b7");
      const capRaw = fs.selection_instruction_cap_sec;
      const capNum = Number(capRaw);
      if (Number.isFinite(capNum) && capNum > 0) {
        startSelectionCountdown(capNum);
      } else {
        stopSelectionCountdown();
        textLine.textContent = S.listening;
      }
      meter.style.display = "block";
      level = 0;
      targetLevel = 0;
      drawMeter();
      showBar();
    } else if (fs.phase === "idle") {
      stopSelectionCountdown();
      phase = "idle";
      setDot("#666");
      const hk = fs.hotkey_label || "";
      textLine.textContent = hk ? S.ready.replace("{hotkey}", hk) : "準備完了";
      meter.style.display = "none";
      showBar();
      scheduleHide(1500);
    } else if (fs.phase === "processing") {
      stopSelectionCountdown();
      phase = "processing";
      setDot("#ff9800");
      procDots = 0;
      textLine.textContent = S.processing;
      meter.style.display = "none";
      procTimer = window.setInterval(() => {
        procDots = (procDots % 3) + 1;
        textLine.textContent = S.processing + ".".repeat(procDots);
      }, 400);
      showBar();
    } else if (fs.phase === "ready") {
      stopSelectionCountdown();
      phase = "ready";
      stopProcAnim();
      setDot("#4CAF50");
      textLine.textContent = "✓";
      meter.style.display = "none";
      showBar();
      scheduleHide(1500);
    } else if (fs.phase === "warning") {
      stopSelectionCountdown();
      phase = "warning";
      stopProcAnim();
      setDot("#ff9800", "1px solid #ffb74d");
      const warnMsg = fs.message || "!";
      textLine.textContent = warnMsg;
      textLine.title = warnMsg;
      meter.style.display = "none";
      showBar();
      scheduleHide(3500);
    }
  } else if (p.event === "audio_level") {
    const v = Number((p as { value?: number }).value ?? 0);
    targetLevel = Math.max(0, Math.min(1, v));
    if (phase === "recording" && animId === undefined) {
      animId = requestAnimationFrame(tickMeter);
    }
  }
}).catch(() => {});

Object.assign(document.documentElement.style, {
  background: "transparent",
  overflow: "hidden",
  height: "100%",
});
Object.assign(document.body.style, {
  margin: "0",
  background: "transparent",
  overflow: "hidden",
  height: "100%",
});
Object.assign(root.style, {
  overflow: "hidden",
  height: "100%",
  boxSizing: "border-box",
});

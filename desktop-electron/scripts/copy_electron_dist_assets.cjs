/**
 * Vite+tsc 後の desktop-electron/dist に、トレイ／通知用の同梱アイコンを置く。
 * electron-builder の files だけだと環境によって欠ける場合の退避（main.js と同階層で解決）。
 */
const fs = require("node:fs");
const path = require("node:path");

const deRoot = path.join(__dirname, "..");
const target = path.join(deRoot, "dist");

if (!fs.existsSync(target) || !fs.statSync(target).isDirectory()) {
  console.error("copy_electron_dist_assets: desktop-electron/dist/ がありません。先にルートで `npm run build`。");
  process.exit(1);
}

const land = path.join(deRoot, "..", "landing", "assets");
const traySrc = path.join(land, "app_icon_tray.png");
const icoSrc = path.join(land, "app_icon.ico");
if (!fs.existsSync(traySrc)) {
  console.error("copy_electron_dist_assets: missing", traySrc);
  process.exit(1);
}
fs.copyFileSync(traySrc, path.join(target, "voxera-tray-bundled.png"));
if (fs.existsSync(icoSrc)) {
  fs.copyFileSync(icoSrc, path.join(target, "voxera-bundled.ico"));
}
const n32 = path.join(land, "voxera_notify.png");
const n64 = path.join(land, "voxera_notify@2x.png");
if (!fs.existsSync(n32)) {
  console.error("copy_electron_dist_assets: missing", n32);
  process.exit(1);
}
fs.copyFileSync(n32, path.join(target, "voxera_notify.png"));
if (fs.existsSync(n64)) {
  fs.copyFileSync(n64, path.join(target, "voxera_notify@2x.png"));
}

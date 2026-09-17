/**
 * electron-builder が `release/win-unpacked`（directories.output 一致）を掃除する前に、
 * 同梱物（app.asar 等）を掴むプロセスを落とし、可能なら output ごと捨てる。
 */
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

/** `electron-builder.yml` の `directories.output` と一致させる */
const ELECTRON_OUT_DIR = "release";

if (process.platform !== "win32") {
  process.exit(0);
}

function run(cmd, args) {
  try {
    return spawnSync(cmd, args, { stdio: "ignore" });
  } catch {
    return { status: 1 };
  }
}

function sleepPings(n) {
  run("cmd.exe", ["/c", `ping 127.0.0.1 -n ${n} >nul`], { stdio: "ignore" });
}

function rmdirQ(p) {
  run("cmd.exe", ["/c", "rmdir", "/s", "/q", p], { stdio: "ignore" });
  try {
    if (fs.existsSync(p)) {
      fs.rmSync(p, { recursive: true, force: true });
    }
  } catch {
    /* リトライ */
  }
}

const winUnpacked = path.resolve(
  __dirname,
  "..",
  ELECTRON_OUT_DIR,
  "win-unpacked",
);
const outputParent = path.resolve(__dirname, "..", ELECTRON_OUT_DIR);
const q = () => winUnpacked.replace(/'/g, "''");

function cimByExecutablePath() {
  const base = q();
  const ps =
    "$base = '" +
    base +
    "'; Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | " +
    "Where-Object { $_.ExecutablePath -and ( $_.ExecutablePath -like ($base + '*') ) } | " +
    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }";
  run("powershell.exe", [
    "-NoProfile",
    "-NonInteractive",
    "-ExecutionPolicy",
    "Bypass",
    "-Command",
    ps,
  ]);
}

/** CommandLine に win-unpacked 絶対パスが出る常駐用（$PID 除外: 自コマンド行を掴まない） */
function cimByCommandLine() {
  const d = q();
  const ps =
    "$d = [regex]::escape('" +
    d +
    "'); " +
    "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | " +
    "Where-Object { $_.CommandLine -and ($_.CommandLine -match $d) -and " +
    "($_.ProcessId -ne $PID) } | " +
    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }";
  run("powershell.exe", [
    "-NoProfile",
    "-NonInteractive",
    "-ExecutionPolicy",
    "Bypass",
    "-Command",
    ps,
  ]);
}

function nukeOrRename() {
  if (!fs.existsSync(winUnpacked)) {
    return true;
  }
  for (let i = 0; i < 5; i++) {
    rmdirQ(winUnpacked);
    if (!fs.existsSync(winUnpacked)) {
      return true;
    }
    sleepPings(2);
  }
  if (!fs.existsSync(outputParent)) {
    fs.mkdirSync(outputParent, { recursive: true });
  }
  const bak = path.join(outputParent, `win-unpacked.bak-${Date.now()}`);
  try {
    fs.renameSync(winUnpacked, bak);
    console.log(
      `[pack-guard] ロック残のため退避: ${path.basename(
        bak,
      )}（あとで手動削除可）`,
    );
    return true;
  } catch (e) {
    console.error(
      `[pack-guard] ${ELECTRON_OUT_DIR}\\win-unpacked を削除/退避できません。` +
        "Voxera を終了し、エクスプローラーでそのフォルダを閉じてから再実行してください。",
    );
    if (e && e.message) {
      console.error(e.message);
    }
    return false;
  }
}

// 1) 速攻
run("taskkill", ["/F", "/IM", "Voxera.exe", "/T"]);
run("taskkill", ["/F", "/IM", "voxera-engine.exe", "/T"]);
sleepPings(2);

if (fs.existsSync(winUnpacked)) {
  cimByExecutablePath();
  sleepPings(2);
  if (!nukeOrRename()) {
    cimByCommandLine();
    sleepPings(2);
    if (!nukeOrRename()) {
      process.exit(1);
    }
  }
}

process.exit(0);

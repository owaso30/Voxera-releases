import { app } from "electron";
import { execFileSync } from "node:child_process";
import path from "node:path";
import { existsSync, unlinkSync, writeFileSync } from "node:fs";

const STARTUP_HIDDEN_ARG = "--start-hidden";
/** Run キー登録済み判定（v1 と分離：旧実装では Electron API のみでこのファイルが無い場合がある） */
// 既存ユーザーにも初期化を再適用するため、マーカー世代を更新する。
const STARTUP_RUN_MARKER = "startup-run-voxera-v2.flag";
const LEGACY_STARTUP_MARKER = "startup-default-v1.flag";
const WIN_RUN_KEY = "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run";
const WIN_STARTUP_APPROVED_RUN_KEY =
  "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\StartupApproved\\Run";
const WIN_RUN_VALUE_VOXERA = "Voxera";
const WIN_RUN_VALUE_ELECTRON = "Electron";

export function isStartupLaunch(): boolean {
  if (process.argv.includes(STARTUP_HIDDEN_ARG)) return true;
  try {
    return !!app.getLoginItemSettings().wasOpenedAtLogin;
  } catch {
    return false;
  }
}

export function ensureStartupEnabledByDefaultWindows(): void {
  if (process.platform !== "win32" || !app.isPackaged) return;
  // 毎回：Run の "Electron" 残骸のみ削除（Voxera 行は触らない）
  cleanupLegacyElectronStartupEntry();

  const userData = app.getPath("userData");
  const marker = path.join(userData, STARTUP_RUN_MARKER);
  if (!existsSync(marker)) {
    // 初回は Run キー登録 + StartupApproved の Voxera を消して既定 ON に戻す
    registerWindowsStartupRunKey();
    enableVoxeraStartupApprovedState();
    try {
      writeFileSync(marker, `${new Date().toISOString()}\n`, "utf8");
    } catch {
      /* ignore */
    }
  }
  try {
    const legacy = path.join(userData, LEGACY_STARTUP_MARKER);
    if (existsSync(legacy)) {
      unlinkSync(legacy);
    }
  } catch {
    /* ignore */
  }
}

function startupCommand(): string {
  // reg.exe に渡すコマンドライン（起動時はウィンドウを出さず常駐）
  return `"${process.execPath}" ${STARTUP_HIDDEN_ARG}`;
}

function registerWindowsStartupRunKey(): void {
  if (process.platform !== "win32" || !app.isPackaged) return;
  try {
    execFileSync(
      "reg.exe",
      ["add", WIN_RUN_KEY, "/v", WIN_RUN_VALUE_VOXERA, "/t", "REG_SZ", "/d", startupCommand(), "/f"],
      { windowsHide: true, stdio: "ignore" },
    );
  } catch (e) {
    console.warn("failed to add startup run key", e);
  }
}

function cleanupLegacyElectronStartupEntry(): void {
  if (process.platform !== "win32") return;
  try {
    execFileSync("reg.exe", ["delete", WIN_RUN_KEY, "/v", WIN_RUN_VALUE_ELECTRON, "/f"], {
      windowsHide: true,
      stdio: "ignore",
    });
  } catch {
    /* ignore if missing */
  }
  try {
    execFileSync(
      "reg.exe",
      ["delete", WIN_STARTUP_APPROVED_RUN_KEY, "/v", WIN_RUN_VALUE_ELECTRON, "/f"],
      {
        windowsHide: true,
        stdio: "ignore",
      },
    );
  } catch {
    /* ignore if missing */
  }
}

function enableVoxeraStartupApprovedState(): void {
  if (process.platform !== "win32") return;
  try {
    // Windows StartupApproved: 02... は有効状態
    execFileSync(
      "reg.exe",
      [
        "add",
        WIN_STARTUP_APPROVED_RUN_KEY,
        "/v",
        WIN_RUN_VALUE_VOXERA,
        "/t",
        "REG_BINARY",
        "/d",
        "020000000000000000000000",
        "/f",
      ],
      {
        windowsHide: true,
        stdio: "ignore",
      },
    );
  } catch {
    /* ignore */
  }
}

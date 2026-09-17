import {
  app,
  BrowserWindow,
  dialog,
  ipcMain,
  Menu,
  Notification,
  screen,
  shell,
  Tray,
  nativeImage,
} from "electron";
import type { IpcMainInvokeEvent } from "electron";
import { execFileSync, spawn } from "node:child_process";
import path from "node:path";
import { pathToFileURL } from "node:url";
import {
  appendFileSync,
  createWriteStream,
  existsSync,
  mkdirSync,
  promises as fsp,
  readFileSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { Readable, Transform } from "node:stream";
import { pipeline } from "node:stream/promises";
import { EngineIpc } from "./engine_ipc";

type JsonMap = Record<string, unknown>;

const MAIN_LABEL = "main";
const FLOAT_LABEL = "float";
const MAIN_TITLE = "Voxera";
const FLOAT_TITLE = "Voxera (bar)";
const APP_BUNDLE_ID = "com.voxera.desktop";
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

/** `src/float_main.ts` の寸法と揃える */
const FLOAT_W = 278;
const FLOAT_H = 54;
const FLOAT_BOTTOM_MARGIN = 20;

function getFloatWindowPosition(): { x: number; y: number } {
  const { workArea } = screen.getPrimaryDisplay();
  const x = Math.round(workArea.x + (workArea.width - FLOAT_W) / 2);
  const y = Math.round(
    workArea.y + workArea.height - FLOAT_H - FLOAT_BOTTOM_MARGIN,
  );
  return { x, y };
}

let mainWindow: BrowserWindow | null = null;
let floatWindow: BrowserWindow | null = null;
let tray: Tray | null = null;
const listeners = new Map<string, Set<number>>();
let subId = 1;
let quitting = false;

// 未パッジ: リポジトリルート。パッジ: 同梱根（`app.asar`）— `resources\dist\...` では Vite 出力が解決されない
function getBundleRoot(): string {
  if (app.isPackaged) {
    return app.getAppPath();
  }
  return path.resolve(__dirname, "..", "..");
}

const resourceDir = process.resourcesPath;

function resolveUiAppVersion(): string {
  const candidates = uniquePathCandidates([
    path.join(getBundleRoot(), "package.json"),
    path.join(__dirname, "..", "package.json"),
    path.join(process.cwd(), "package.json"),
    path.join(resourceDir, "app", "package.json"),
  ]);
  for (const p of candidates) {
    try {
      if (!existsSync(p)) continue;
      const raw = readFileSync(p, "utf8");
      const j = JSON.parse(raw) as { version?: unknown };
      const v = typeof j.version === "string" ? j.version.trim() : "";
      if (v) return v;
    } catch {
      /* ignore and try next */
    }
  }
  return app.getVersion();
}

function writeStartupErrorLog(title: string, body: string): string {
  const dir = app.getPath("userData");
  if (!existsSync(dir)) {
    mkdirSync(dir, { recursive: true });
  }
  const logPath = path.join(dir, "voxera-startup-error.log");
  const time = new Date().toISOString();
  const text = `\n==== ${time} — ${title} ====\n${body}\n`;
  try {
    appendFileSync(logPath, text, "utf8");
  } catch {
    /* ログも書けない場合は諦め */
  }
  return logPath;
}

function isStartupLaunch(): boolean {
  if (process.argv.includes(STARTUP_HIDDEN_ARG)) return true;
  try {
    return !!app.getLoginItemSettings().wasOpenedAtLogin;
  } catch {
    return false;
  }
}

function ensureStartupEnabledByDefaultWindows(): void {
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

function clearVoxeraStartupApprovedState(): void {
  if (process.platform !== "win32") return;
  try {
    execFileSync(
      "reg.exe",
      ["delete", WIN_STARTUP_APPROVED_RUN_KEY, "/v", WIN_RUN_VALUE_VOXERA, "/f"],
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

/** `app\landing\assets\` と `resources\` 直下（extraResources 同梱）の両方を探す */
function iconAssetBases(): string[] {
  const b = getBundleRoot();
  return uniquePathCandidates([
    path.join(b, "landing", "assets"),
    path.join(__dirname, "..", "landing", "assets"),
    resourceDir,
  ]);
}

/** 同梱 dist のアイコン。Store 等で landing が欠けても main.js と同階層で解決する。 */
function resolveDistBundledWindowIconPath(): string | undefined {
  const ico = path.join(__dirname, "voxera-bundled.ico");
  if (process.platform === "win32" && existsSync(ico)) return ico;
  const png = path.join(__dirname, "voxera-tray-bundled.png");
  if (existsSync(png)) return png;
  return undefined;
}

/** タイトルバー／タスクバー用。 */
function resolveWindowIconPath(): string | undefined {
  const ico = "app_icon.ico";
  const png = "app_icon.png";
  const preferIco = process.platform === "win32";
  const order = preferIco ? [ico, png] as const : [png, ico] as const;
  for (const name of order) {
    for (const base of iconAssetBases()) {
      const p = path.join(base, name);
      if (existsSync(p)) return p;
    }
  }
  return resolveDistBundledWindowIconPath();
}

let sendEvent = (channel: string, payload: unknown) => {
  for (const win of [mainWindow, floatWindow]) {
    if (!win || win.isDestroyed()) continue;
    win.webContents.send("__voxera_event__", { channel, payload });
  }
};

const UPDATE_EVENT_CHANNEL = "voxera-update-status";

/**
 * GitHub Release 本文（Markdown）をネイティブダイアログ向けに簡易整形する。
 * `dialog.showMessageBox` はプレーンテキストしか描画しないため、装飾記号が生のまま残ると読みにくい。
 * 完全な MD パーサは過剰なので、よく使う構文だけを削除/置換する。
 */
function stripMarkdownForDialog(src: string): string {
  if (!src) return "";
  let s = src.replace(/\r\n?/g, "\n");
  // フェンスド/インデント コードブロックは中身だけ残す
  s = s.replace(/```[^\n]*\n([\s\S]*?)```/g, "$1");
  // タイトルにバッジ画像 ![alt](url) が紛れている場合は除去
  s = s.replace(/!\[[^\]]*\]\([^)]*\)/g, "");
  // [text](url) → text
  s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, "$1");
  // 水平線（---, ***, ___）の行を削除
  s = s.replace(/^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/gm, "");
  // 見出しマーカー # 〜 ######
  s = s.replace(/^\s{0,3}#{1,6}\s+/gm, "");
  // 引用 > を剥がす
  s = s.replace(/^\s{0,3}>\s?/gm, "");
  // リスト先頭 - / * / + を中黒に
  s = s.replace(/^\s{0,3}[-*+]\s+/gm, "• ");
  // 番号付きリストはそのまま「1. 」を残す（読みやすいため）
  // 太字 **x** / __x__
  s = s.replace(/\*\*([^*\n]+)\*\*/g, "$1");
  s = s.replace(/__([^_\n]+)__/g, "$1");
  // 斜体 *x* / _x_  （**との二重マッチを避けるため後段で実施）
  s = s.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1$2");
  s = s.replace(/(^|[^_])_([^_\n]+)_(?!_)/g, "$1$2");
  // インラインコード `x`
  s = s.replace(/`([^`\n]+)`/g, "$1");
  // 連続空行を 1 つに圧縮
  s = s.replace(/\n{3,}/g, "\n\n");
  return s.trim();
}

/** ネイティブダイアログで更新の同意を取る（Voxera のサイレント更新フロー）。 */
async function confirmUpdateDialog(version: string, notes: string): Promise<boolean> {
  const safeVersion = (version || "").trim();
  const trimmedNotes = stripMarkdownForDialog(notes || "");
  const detail = trimmedNotes
    ? trimmedNotes.length > 600
      ? trimmedNotes.slice(0, 600) + "…"
      : trimmedNotes
    : "After downloading, Voxera will close, apply the update, and restart automatically.";
  const opts: Electron.MessageBoxOptions = {
    type: "info",
    title: "Voxera update",
    message: safeVersion
      ? `Voxera v${safeVersion} is available`
      : "A new version of Voxera is available",
    detail,
    buttons: ["Install and restart", "Later"],
    defaultId: 0,
    cancelId: 1,
    noLink: true,
  };
  const result = mainWindow && !mainWindow.isDestroyed()
    ? await dialog.showMessageBox(mainWindow, opts)
    : await dialog.showMessageBox(opts);
  return result.response === 0;
}

/** 1 ファイルを HTTPS でストリーミング・ダウンロードし、進捗をイベントで通知する。
 *  進捗計測は Transform ストリームで行う。`'data'` イベントを購読する方式だと、
 *  flowing mode に入ったタイミングで `pipeline` の pipe 接続前にチャンクが流れ始め、
 *  ファイル先頭が欠落して Authenticode の HashMismatch を起こす（重要）。
 *  進捗イベントは UI 反映を考慮して 16 ms 程度に間引く。 */
async function downloadFileWithProgress(
  url: string,
  dest: string,
  onProgress: (written: number, total: number) => void,
): Promise<void> {
  const res = await fetch(url, { redirect: "follow" });
  if (!res.ok || !res.body) {
    throw new Error(`HTTP ${res.status}`);
  }
  const total = Number(res.headers.get("content-length") ?? "0");
  let written = 0;
  let lastEmit = 0;
  const fileStream = createWriteStream(dest);
  // `Readable.fromWeb` は WebReadableStream → Node Readable へ変換。Electron 33 (Node 20+) で利用可能。
  const nodeStream = Readable.fromWeb(res.body as never);
  const meter = new Transform({
    transform(chunk: Buffer, _enc, cb) {
      written += chunk.length;
      const now = Date.now();
      if (written === total || now - lastEmit >= 16) {
        lastEmit = now;
        try {
          onProgress(written, total);
        } catch {
          /* ignore UI callback errors */
        }
      }
      cb(null, chunk);
    },
  });
  await pipeline(nodeStream, meter, fileStream);
  // 完了通知（途中で間引かれていた場合の最終反映）
  try {
    onProgress(written, total);
  } catch {
    /* ignore */
  }
}

/** Get-AuthenticodeSignature で簡易検証。Status='Valid' 以外は失敗扱い。 */
function verifyAuthenticodeWindows(filePath: string): void {
  if (process.platform !== "win32") return;
  const escaped = filePath.replace(/'/g, "''");
  const out = execFileSync(
    "powershell.exe",
    [
      "-NoProfile",
      "-NonInteractive",
      "-Command",
      `(Get-AuthenticodeSignature -FilePath '${escaped}').Status`,
    ],
    { windowsHide: true, encoding: "utf8" },
  );
  const status = out.trim();
  if (status !== "Valid") {
    throw new Error(`Authenticode status: ${status || "Unknown"}`);
  }
}

/** ダウンロード → 署名検証 → サイレントインストーラ起動 → 自プロセス終了。
 *  Inno Setup の RestartApplications=yes により、インストール完了後に Voxera が自動再起動する。 */
async function installUpdateWindows(url: string, version: string): Promise<void> {
  if (process.platform !== "win32") {
    throw new Error("Update install is only supported on Windows");
  }
  if (!url || !url.startsWith("https://")) {
    throw new Error("Invalid update URL scheme");
  }
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    throw new Error("Invalid update URL");
  }
  // 任意の EXE 取得を防ぐため GitHub / S3 リダイレクト先のみ許可
  const okHost =
    parsed.hostname === "github.com" ||
    parsed.hostname.endsWith(".github.com") ||
    parsed.hostname.endsWith(".githubusercontent.com");
  if (!okHost) {
    throw new Error(`Update URL host not allowed: ${parsed.hostname}`);
  }
  if (!parsed.pathname.toLowerCase().endsWith(".exe")) {
    throw new Error("Update URL must point to a .exe asset");
  }

  const safeVer = (version || "update").replace(/[^a-zA-Z0-9._-]/g, "");
  const dest = path.join(tmpdir(), `Voxera-Setup-${safeVer}.exe`);

  sendEvent(UPDATE_EVENT_CHANNEL, { phase: "downloading", written: 0, total: 0 });
  let expectedSize = 0;
  try {
    let lastTotal = 0;
    await downloadFileWithProgress(url, dest, (written, total) => {
      lastTotal = total;
      sendEvent(UPDATE_EVENT_CHANNEL, { phase: "downloading", written, total });
    });
    expectedSize = lastTotal;
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    sendEvent(UPDATE_EVENT_CHANNEL, { phase: "error", error: msg });
    throw new Error(`Download failed: ${msg}`);
  }

  // 期待サイズが分かっている場合、ファイル末尾までストリーム書き込みが完了しているかを確認。
  // HashMismatch を未然に検出するため。
  try {
    const st = await fsp.stat(dest);
    if (expectedSize > 0 && st.size !== expectedSize) {
      throw new Error(
        `Downloaded file size mismatch: got ${st.size}, expected ${expectedSize}`,
      );
    }
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    try {
      await fsp.unlink(dest);
    } catch {
      /* ignore */
    }
    sendEvent(UPDATE_EVENT_CHANNEL, { phase: "error", error: msg });
    throw new Error(`Download failed: ${msg}`);
  }

  sendEvent(UPDATE_EVENT_CHANNEL, { phase: "verifying" });
  try {
    verifyAuthenticodeWindows(dest);
  } catch (e) {
    try {
      await fsp.unlink(dest);
    } catch {
      /* ignore */
    }
    const msg = e instanceof Error ? e.message : String(e);
    sendEvent(UPDATE_EVENT_CHANNEL, { phase: "error", error: msg });
    throw new Error(`Signature verification failed: ${msg}`);
  }

  sendEvent(UPDATE_EVENT_CHANNEL, { phase: "launching" });

  // /VERYSILENT      : 進捗ダイアログも出さず完全に裏で実行（/SILENT だと進捗ダイアログが出る）
  // /SUPPRESSMSGBOXES: 確認系ダイアログを自動的に Yes 扱い
  // /CLOSEAPPLICATIONS / /RESTARTAPPLICATIONS: 万一 Voxera が残っていれば Restart Manager で閉じる保険
  // /NORESTART       : Windows 自体の再起動を抑止
  // 注: 自動再起動は Voxera.iss の `[Run]` 内 `skipifnotsilent` エントリが担う。
  //     我々は spawn 後すぐ app.quit() するため、RestartApplications=yes だけでは不十分。
  const installerArgs = [
    "/VERYSILENT",
    "/SUPPRESSMSGBOXES",
    "/CLOSEAPPLICATIONS",
    "/RESTARTAPPLICATIONS",
    "/NORESTART",
  ];
  const child = spawn(dest, installerArgs, {
    detached: true,
    stdio: "ignore",
    windowsHide: false,
  });
  child.unref();

  // インストーラが完全にレジスタするまで少し待ってから自プロセスを落とす
  await new Promise((resolve) => setTimeout(resolve, 600));
  app.quit();
}

const engine = new EngineIpc(
  getBundleRoot(),
  resourceDir,
  (payload) => {
    if (payload.event === "notify_data_changed") {
      sendEvent("voxera-data-changed", { file: payload.file });
      return;
    }
    if (payload.event === "tray_notification") {
      const title = typeof payload.title === "string" ? payload.title : "Voxera";
      const body = typeof payload.body === "string" ? payload.body : "";
      const navigateRoute =
        typeof payload.navigate_route === "string" && payload.navigate_route.trim()
          ? payload.navigate_route.trim()
          : "settings_updates";
      const note = new Notification({ title, body });
      note.on("click", () => {
        void (async () => {
          await ensureMainWindow();
          bringMain(navigateRoute);
        })();
      });
      note.show();
      return;
    }
    sendEvent("voxera-engine", payload);
  },
  { isPackaged: app.isPackaged },
);

function uniquePathCandidates(paths: string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const p of paths) {
    const n = path.normalize(p);
    if (seen.has(n)) continue;
    seen.add(n);
    out.push(n);
  }
  return out;
}

/**
 * 同梱 HTML。`asar: false` では getAppPath()＝`resources\app\` 相当で `app\dist\index.html` が実体。
 * 旧 asar 配布向けに asar 系パスも列挙。
 */
function packagedHtmlPathCandidates(basename: string): string[] {
  const r = process.resourcesPath;
  const c: string[] = [
    path.join(app.getAppPath(), "dist", basename),
    path.join(__dirname, basename),
    path.join(r, "app", "dist", basename),
    path.join(r, "app.asar.unpacked", "dist", basename),
    path.join(r, "app.asar", "dist", basename),
  ];
  return uniquePathCandidates(c);
}

/** 同梱は `loadFile`（`file://` + asar URL は -6 しやすい） */
async function loadRenderer(
  win: BrowserWindow,
  page: "index" | "float",
): Promise<void> {
  const devServer = process.env.VOXERA_ELECTRON_DEV_SERVER;
  if (devServer) {
    const name = page === "float" ? "float.html" : "index.html";
    await win.loadURL(`${devServer.replace(/\/$/, "")}/${name}`);
    return;
  }
  if (!app.isPackaged) {
    const name = page === "float" ? "float.html" : "index.html";
    await win.loadFile(path.join(__dirname, name));
    return;
  }
  const name = page === "float" ? "float.html" : "index.html";
  const candidates = packagedHtmlPathCandidates(name);
  let last: unknown;
  for (const p of candidates) {
    try {
      await win.loadFile(p);
      return;
    } catch (e) {
      last = e;
    }
  }
  for (const p of candidates) {
    try {
      await win.loadURL(pathToFileURL(p).href);
      return;
    } catch (e) {
      last = e;
    }
  }
  const errMsg = last instanceof Error ? last.message : String(last);
  const exists = candidates
    .map((p) => `${existsSync(p) ? "OK" : "—"} ${p}`)
    .join("\n");
  throw new Error(
    `loadFile / loadURL 失敗 (${name}): ${errMsg}\n試行 (exists): \n${exists}`,
  );
}

async function createMainWindow(): Promise<BrowserWindow> {
  if (mainWindow && !mainWindow.isDestroyed()) return mainWindow;
  const iconPath = resolveWindowIconPath();
  const win = new BrowserWindow({
    title: MAIN_TITLE,
    width: 720,
    height: 720,
    minWidth: 560,
    minHeight: 520,
    show: false,
    ...(iconPath
      ? { icon: nativeImage.createFromPath(iconPath) }
      : {}),
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  mainWindow = win;
  win.on("close", (e: { preventDefault: () => void }) => {
    if (!quitting) {
      e.preventDefault();
      win.hide();
    }
  });
  win.on("closed", () => {
    mainWindow = null;
  });
  await loadRenderer(win, "index");
  return win;
}

async function createFloatWindow(): Promise<BrowserWindow> {
  if (floatWindow && !floatWindow.isDestroyed()) return floatWindow;
  const pos = getFloatWindowPosition();
  const iconPath = resolveWindowIconPath();
  const win = new BrowserWindow({
    title: FLOAT_TITLE,
    x: pos.x,
    y: pos.y,
    width: FLOAT_W,
    height: FLOAT_H,
    frame: false,
    transparent: true,
    alwaysOnTop: true,
    skipTaskbar: true,
    resizable: false,
    focusable: false,
    show: false,
    ...(iconPath
      ? { icon: nativeImage.createFromPath(iconPath) }
      : {}),
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  floatWindow = win;
  win.on("closed", () => {
    floatWindow = null;
  });
  await loadRenderer(win, "float");
  return win;
}

/**
 * フローティングバーを最前面（常に上表示）にしつつ、キーボードフォーカスは前アプリのままにする。
 * `showInactive` だけだと他 AOT ウィンドウ等の下に隠れることがあるため `moveTop` も併用する。
 */
function showFloatWithoutFocus() {
  if (!floatWindow || floatWindow.isDestroyed()) return;
  floatWindow.setAlwaysOnTop(true);
  floatWindow.showInactive();
  floatWindow.moveTop();
}

function bringMain(route?: string) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (route) {
    mainWindow.webContents
      .executeJavaScript(`window.location.hash = '#${route.replace(/'/g, "")}'`)
      .catch(() => undefined);
  }
  if (!mainWindow.isVisible()) mainWindow.show();
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.focus();
}

const trayAssetBases = (): readonly string[] => iconAssetBases();
/**
 * Windows トレイ: `scripts/generate_icon.py` が出す 32/64 (voxera_notify + @2x) を最優先。
 * 汎用 `app_icon.ico` だけ先にすると、埋め込み小サイズの方が先に採用され帯解像度でぼけやすい（APPX 等で顕在化しがち）。
 * 超大型 1 枚 PNG だけ（旧 voxera-tray-bundled 相当）も避ける。
 */
const TRAY_NAMES_WIN = [
  "voxera_notify.png",
  "app_icon_tray.png",
  "app_icon.ico",
  "app_icon.png",
] as const;
const TRAY_NAMES_DEFAULT = [
  "voxera_notify.png",
  "app_icon_tray.png",
  "app_icon.png",
  "app_icon.ico",
] as const;

function resolveTrayIconPath(): string | undefined {
  const names = process.platform === "win32" ? TRAY_NAMES_WIN : TRAY_NAMES_DEFAULT;
  for (const name of names) {
    for (const base of trayAssetBases()) {
      const p = path.join(base, name);
      if (existsSync(p)) return p;
    }
  }
  // build 後の dist 同階: 32px 通知用 → 大判 tray PNG フォールバック
  const distNotify = path.join(__dirname, "voxera_notify.png");
  if (existsSync(distNotify)) return distNotify;
  const distBundled = path.join(__dirname, "voxera-tray-bundled.png");
  if (existsSync(distBundled)) return distBundled;
  return undefined;
}

async function createTray() {
  const iconPath = resolveTrayIconPath() ?? resolveWindowIconPath();
  if (!iconPath) {
    throw new Error(
      "Voxera: no tray or window icon (expected landing/extraResources or dist voxera-notify from copy_electron_dist_assets)",
    );
  }
  const img = nativeImage.createFromPath(iconPath);
  if (img.isEmpty()) {
    throw new Error(`Voxera: tray icon failed to load: ${iconPath}`);
  }
  tray = new Tray(img);
  const menu = Menu.buildFromTemplate([
    { label: "Show / Hide bar", click: () => toggleFloat() },
    { label: "Settings", click: () => void showSettings() },
    { type: "separator" },
    { label: "Quit", click: () => app.quit() },
  ]);
  tray.setToolTip("Voxera");
  tray.setContextMenu(menu);
  tray.on("double-click", () => toggleFloat());
}

function toggleFloat() {
  if (!floatWindow || floatWindow.isDestroyed()) return;
  if (floatWindow.isVisible()) floatWindow.hide();
  else showFloatWithoutFocus();
}

async function showSettings() {
  await ensureMainWindow();
  bringMain("settings");
}

async function ensureMainWindow() {
  if (mainWindow && !mainWindow.isDestroyed()) return;
  await createMainWindow();
}

app.whenReady().then(async () => {
  if (process.platform === "win32") {
    app.setAppUserModelId(APP_BUNDLE_ID);
  }
  ensureStartupEnabledByDefaultWindows();
  const startupLaunch = isStartupLaunch();
  // 設定ウィンドウ直下の「File / Edit / View…」帯（Windows・Linux）を出さない
  if (process.platform === "win32" || process.platform === "linux") {
    Menu.setApplicationMenu(null);
  }
  try {
    try {
      await engine.start();
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      console.error("engine: failed to start:", msg);
      if (!app.isPackaged) {
        void dialog.showErrorBox(
          "Voxera — engine",
          `エンジンを起動できませんでした。\n\n${msg}\n\nリポジトリ直下で venv を作成し pip するか、target/release/voxera-engine をビルドしてください。`,
        );
      } else {
        void dialog.showErrorBox("Voxera — engine", `Could not start the engine process.\n\n${msg}`);
      }
    }
    await createMainWindow();
    await createFloatWindow();
    await createTray();
    if (!startupLaunch) {
      await showSettings();
    }
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    const st = e instanceof Error && e.stack ? e.stack : "";
    console.error("voxera: whenReady failed", msg, st);
    const logPath = writeStartupErrorLog(
      "whenReady",
      `${msg}\n\n${st || "(no stack)"}\n\nresourcesPath: ${process.resourcesPath}\nexecPath: ${process.execPath}\n__dirname: ${__dirname}\ngetAppPath: ${app.getAppPath()}`,
    );
    void dialog.showErrorBox(
      "Voxera",
      "起動中に失敗しました。\n\n" +
        "（ダイアログは長文を省略するため）全文は次のファイルに追記保存しました。メモ帳で開いてください。\n\n" +
        logPath +
        "\n\n--- 抜粋 ---\n" +
        (msg.length > 800 ? msg.slice(0, 800) + "…" : msg),
    );
    app.quit();
  }
});

if (app.isPackaged) {
  process.on("unhandledRejection", (reason) => {
    const t = reason instanceof Error ? reason.message : String(reason);
    console.error("unhandledRejection", t);
  });
}

app.on("activate", async () => {
  await showSettings();
});

app.on("window-all-closed", () => {
  // tray resident
});
app.on("before-quit", () => {
  quitting = true;
});

app.on("will-quit", () => {
  if (tray) {
    try {
      tray.removeAllListeners();
      tray.destroy();
    } catch {
      /* ignore */
    }
    tray = null;
  }
  engine.stop();
});

ipcMain.handle(
  "__voxera_bridge__:invoke",
  async (_evt: IpcMainInvokeEvent, cmd: string, args?: JsonMap) => {
    switch (cmd) {
      case "data_read": {
        const r = await engine.request("data_export", 60_000, {
          kind: args?.file as string,
        });
        if (r.ok === false) throw new Error(String(r.error ?? "engine error"));
        return r.data;
      }
      case "data_write": {
        const r = await engine.request("data_import", 30_000, {
          kind: args?.file as string,
          data: (args?.value ?? null) as never,
        });
        if (r.ok === false) throw new Error(String(r.error ?? "engine error"));
        sendEvent("voxera-data-changed", { file: args?.file });
        return null;
      }
      case "engine_ipc": {
        const timeoutMs = Number(args?.timeoutMs ?? 30_000);
        const payload =
          args?.payload && typeof args.payload === "object"
            ? (args.payload as Record<string, unknown>)
            : {};
        return engine.request(String(args?.cmd ?? ""), timeoutMs, payload as never);
      }
      case "account_logout": {
        await engine.request("logout_account", 10_000);
        sendEvent("voxera-data-changed", { file: "account" });
        return null;
      }
      case "open_external_url":
        await shell.openExternal(String(args?.url ?? ""));
        return null;
      case "update_confirm_dialog":
        return await confirmUpdateDialog(
          String(args?.version ?? ""),
          String(args?.notes ?? ""),
        );
      case "update_install":
        await installUpdateWindows(
          String(args?.url ?? ""),
          String(args?.version ?? ""),
        );
        return null;
      case "app_version":
        return resolveUiAppVersion();
      case "show_main_window":
        await ensureMainWindow();
        bringMain();
        return null;
      case "show_float_window":
        showFloatWithoutFocus();
        return null;
      case "navigate_main":
        await ensureMainWindow();
        bringMain(String(args?.route ?? "settings"));
        return null;
      case "restart_settings_window": {
        try {
          await engine.request("account_refresh", 20_000);
        } catch {
          /* webhook 反映前でも UI は再読込する */
        }
        sendEvent("voxera-data-changed", { file: "account" });
        const win = mainWindow;
        if (win && !win.isDestroyed()) {
          win.hide();
          const loadDone = new Promise<void>((resolve) => {
            win.webContents.once("did-finish-load", () => resolve());
          });
          await win.webContents.reload();
          await loadDone;
          bringMain("settings");
        } else {
          await ensureMainWindow();
          bringMain("settings");
        }
        return null;
      }
      default:
        throw new Error(`unknown invoke command: ${cmd}`);
    }
  },
);

ipcMain.handle(
  "__voxera_bridge__:listen",
  (evt: IpcMainInvokeEvent, channel: string) => {
    const id = subId++;
    const wcId = evt.sender.id;
    const key = `${wcId}:${channel}`;
    const set = listeners.get(key) ?? new Set<number>();
    set.add(id);
    listeners.set(key, set);
    return id;
  },
);

ipcMain.handle(
  "__voxera_bridge__:unlisten",
  (evt: IpcMainInvokeEvent, channel: string, id: number) => {
    const key = `${evt.sender.id}:${channel}`;
    const set = listeners.get(key);
    if (!set) return;
    set.delete(id);
    if (set.size === 0) listeners.delete(key);
  },
);

ipcMain.handle(
  "__voxera_bridge__:window",
  async (evt: IpcMainInvokeEvent, action: string) => {
    const win = BrowserWindow.fromWebContents(evt.sender);
    if (!win) return null;
    if (action === "show") {
      if (floatWindow && win === floatWindow) showFloatWithoutFocus();
      else win.show();
    } else if (action === "hide") win.hide();
    else if (action === "focus") win.focus();
    return null;
  },
);

function scopedSendEvent(channel: string, payload: unknown) {
  for (const win of [mainWindow, floatWindow]) {
    if (!win || win.isDestroyed()) continue;
    const key = `${win.webContents.id}:${channel}`;
    if (!listeners.has(key)) continue;
    win.webContents.send("__voxera_event__", { channel, payload });
  }
}

sendEvent = scopedSendEvent;

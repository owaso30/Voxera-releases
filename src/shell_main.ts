import { getCurrentWindow, invoke, listen } from "./platform_api";
import {
  formatHotkeyDisplay,
  isModifierOnlyBinding,
  parseHotkeyFromKeyboardEvent,
  soloBindingFromModifierCode,
} from "./hotkey_capture";
import { S } from "./strings";

/** General の UI 言語 & Multilingual hub の出力言語（同じ ISO 639-1 集合） */
const UI_LANGUAGE_CODES = [
  "ja",
  "en",
  "zh",
  "ko",
  "de",
  "fr",
  "es",
  "pt",
  "ru",
] as const;
type UiLanguageCode = (typeof UI_LANGUAGE_CODES)[number];

/** Display in UI: "JA — Japanese" (value stays ISO 639-1 code) */
const UI_LANGUAGE_NAME: Record<string, string> = {
  en: "English",
  ja: "Japanese",
  zh: "Chinese",
  ko: "Korean",
  de: "German",
  fr: "French",
  es: "Spanish",
  pt: "Portuguese",
  ru: "Russian",
};

function formatUILanguageLabel(code: string): string {
  const u = code.toLowerCase();
  const name = UI_LANGUAGE_NAME[u] ?? u.toUpperCase();
  return `${u.toUpperCase()} — ${name}`;
}

function isUiLanguageCode(s: string): s is UiLanguageCode {
  return (UI_LANGUAGE_CODES as readonly string[]).includes(s);
}

function fillLanguageSelect(sel: HTMLSelectElement) {
  for (const code of UI_LANGUAGE_CODES) {
    const opt = el(
      "option",
      undefined,
      formatUILanguageLabel(code),
    ) as HTMLOptionElement;
    opt.value = code;
    sel.append(opt);
  }
}

const MULTILINGUAL_REGISTER_KEYS = [
  ["neutral", "settingsRegisterNeutral"],
  ["casual", "settingsRegisterCasual"],
  ["academic", "settingsRegisterAcademic"],
  ["bullets", "settingsRegisterBullets"],
] as const;

type MultilingualRegisterId = (typeof MULTILINGUAL_REGISTER_KEYS)[number][0];

const LEGACY_MULTILINGUAL_REGISTER: Partial<Record<string, MultilingualRegisterId>> = {
  formal_email: "neutral",
  brief_slack: "casual",
};

const ROUTE_SETTINGS_GENERAL = "settings_general";
const ROUTE_SETTINGS_MULTILINGUAL = "settings_multilingual";
const ROUTE_SETTINGS_SPECIAL = "settings_special_commands";
const ROUTE_SETTINGS_CUSTOM = "settings_custom_instructions";
const ROUTE_SETTINGS_UPDATES = "settings_updates";

/**
 * 未サインイン時にサイドメニューを無効化するルート。
 * もともと Dictionary / History のみ；それに加え General・Updates 以外の設定系を同じ扱いにする。
 * （＝未サインインで開けるのは General・Updates のみ。）
 */
const SHELL_NAV_REQUIRES_SIGNIN: readonly string[] = [
  ROUTE_SETTINGS_MULTILINGUAL,
  ROUTE_SETTINGS_SPECIAL,
  ROUTE_SETTINGS_CUSTOM,
  "dictionary",
  "history",
];

const SHELL_KNOWN_ROUTES = new Set<string>([
  ROUTE_SETTINGS_GENERAL,
  ROUTE_SETTINGS_MULTILINGUAL,
  ROUTE_SETTINGS_SPECIAL,
  ROUTE_SETTINGS_CUSTOM,
  "dictionary",
  "history",
  ROUTE_SETTINGS_UPDATES,
]);

type Settings = Record<string, unknown>;

/** usage_stats を先読みする # ハッシュ（一般設定・ハブ等） */
const ROUTES_WITH_USAGE_PREFETCH = new Set<string>([
  ROUTE_SETTINGS_GENERAL,
  ROUTE_SETTINGS_MULTILINGUAL,
  ROUTE_SETTINGS_SPECIAL,
  ROUTE_SETTINGS_CUSTOM,
  ROUTE_SETTINGS_UPDATES,
]);

function shouldPrefetchUsageStats(route: string): boolean {
  return ROUTES_WITH_USAGE_PREFETCH.has(route);
}

/** ホットキー取り込み中の window リスナ（画面遷移時に確実に外す） */
let hotkeyCaptureListener: ((e: KeyboardEvent) => void) | null = null;
let hotkeyKeyupListener: ((e: KeyboardEvent) => void) | null = null;

function detachHotkeyCaptureListener() {
  if (hotkeyCaptureListener) {
    window.removeEventListener("keydown", hotkeyCaptureListener, true);
    hotkeyCaptureListener = null;
  }
  if (hotkeyKeyupListener) {
    window.removeEventListener("keyup", hotkeyKeyupListener, true);
    hotkeyKeyupListener = null;
  }
}

let settingsCache: Settings = {};
let dictWords: string[] = [];
/** 任意: 誤転写→正表記（エンジン側で使用。UI 未実装時は {} のまま保持） */
let dictPhraseReplacements: Record<string, string> = {};
/** 辞書同期用（recognition_words と揃える） */
let dictActiveWords: string[] = [];
/** session + user present (same rule as account UI “signed in”) */
let accountSignedIn = false;
/** loadAll で取得した account（タブ切替時の同期 UI 反映用） */
let accountCache: {
  session_token?: string;
  user?: Record<string, unknown>;
} | null = null;
let historyEntries: unknown[] = [];
let instructionsDoc: { global?: { title?: string; instruction?: string }[] } =
  {};

/** 設定画面の転写クォータ表示用（loadAll でプリフェッチして遅延を防ぐ） */
type UsageStatsPayload = {
  plan?: string;
  unlimited?: boolean;
  words_used?: number;
  words_limit?: number;
  chars_used?: number;
  chars_limit?: number;
  period_start?: string | null;
  period_end?: string | null;
};

let usageStatsCache: UsageStatsPayload | null = null;

function formatUsagePeriodDate(iso: string): string {
  const p = iso.split("-");
  if (p.length !== 3) return iso;
  const y = Number(p[0]);
  const m = Number(p[1]);
  const d = Number(p[2]);
  if (!y || !m || !d) return iso;
  return new Date(y, m - 1, d).toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

/** `YYYY-MM-DD` の翌日（ローカル暦、クォータ区切りの次期開始＝リセット日） */
function addOneDayToIsoDate(iso: string): string {
  const p = iso.split("-");
  if (p.length !== 3) return iso;
  const y = Number(p[0]);
  const m = Number(p[1]);
  const d = Number(p[2]);
  if (!y || !m || !d) return iso;
  const dt = new Date(y, m - 1, d);
  dt.setDate(dt.getDate() + 1);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(
    dt.getDate(),
  ).padStart(2, "0")}`;
}

function applyUsageDisplay(bucket: HTMLElement, s: UsageStatsPayload | null) {
  bucket.replaceChildren();
  if (!s) return;
  const ps = s.period_start;
  const pe = s.period_end;
  const isFree = (s.plan || "").toLowerCase() === "free";
  const periodLine =
    isFree && pe
      ? S.settingsUsageFreeReset.replace(
          "{date}",
          formatUsagePeriodDate(addOneDayToIsoDate(pe)),
        )
      : ps && pe
        ? S.settingsUsagePeriod
            .replace("{start}", formatUsagePeriodDate(ps))
            .replace("{end}", formatUsagePeriodDate(pe))
        : "";
  const usageIcon = el("span", "acc-usage-icon");
  usageIcon.innerHTML =
    '<svg class="acc-usage-icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" overflow="visible" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8.5V12h3.5" /></svg>';
  if (s.unlimited) {
    const row = el("div", "acc-usage-row acc-usage-row--main");
    const col = el("div", "acc-usage-text");
    const label = el("span", "acc-usage-label", S.settingsUsageTitle + " · ");
    const val = el("span", "acc-usage-value acc-usage-value--unlimited", S.settingsUsageUnlimited);
    col.append(label, val);
    row.append(usageIcon, col);
    bucket.append(row);
  } else {
    const used = s.words_used ?? s.chars_used ?? 0;
    const lim = s.words_limit ?? s.chars_limit ?? 1500;
    const main = S.settingsUsageFree
      .replace("{used}", String(used))
      .replace("{limit}", String(lim));
    const row = el("div", "acc-usage-row acc-usage-row--main");
    const col = el("div", "acc-usage-text");
    const label = el("span", "acc-usage-label", S.settingsUsageTitle + " · ");
    const val = el("span", "acc-usage-value", main);
    col.append(label, val);
    row.append(usageIcon, col);
    bucket.append(row);
  }
  if (periodLine) {
    const perIcon = el("span", "acc-usage-icon acc-usage-icon--sm");
    perIcon.innerHTML =
      '<svg class="acc-usage-icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" overflow="visible" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="5" width="16" height="16" rx="2" /><path d="M4 10.5h16M9.5 3.5v4M14.5 3.5v4" /></svg>';
    const periodRow = el("div", "acc-usage-row acc-usage-row--period");
    const pt = el("span", "acc-usage-period-text", periodLine);
    periodRow.append(perIcon, pt);
    bucket.append(periodRow);
  }
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  cls?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** OAuth プロバイダ別の公式に近いロゴ（左寄せ・ラベル右） */
const OAUTH_PROVIDER_SVG: Record<
  "google" | "microsoft",
  string
> = {
  google: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/><path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/><path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/><path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/></svg>`,
  microsoft: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 21 21" width="18" height="18" aria-hidden="true"><rect x="1" y="1" width="9" height="9" fill="#f25022"/><rect x="1" y="11" width="9" height="9" fill="#00a4ef"/><rect x="11" y="1" width="9" height="9" fill="#7fba00"/><rect x="11" y="11" width="9" height="9" fill="#ffb900"/></svg>`,
};

function oauthSignInButton(
  provider: keyof typeof OAUTH_PROVIDER_SVG,
  label: string,
): HTMLButtonElement {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = `btn oauth-btn oauth-${provider}`;
  const iconWrap = document.createElement("span");
  iconWrap.className = "oauth-icon";
  iconWrap.innerHTML = OAUTH_PROVIDER_SVG[provider];
  const lab = document.createElement("span");
  lab.className = "oauth-label";
  lab.textContent = label;
  btn.append(iconWrap, lab);
  return btn;
}

async function readData(
  file:
    | "settings"
    | "dictionary"
    | "history"
    | "custom_instructions"
    | "account",
): Promise<unknown> {
  return invoke("data_read", { file });
}

async function writeData(
  file:
    | "settings"
    | "dictionary"
    | "history"
    | "custom_instructions"
    | "account",
  value: unknown,
): Promise<void> {
  return invoke("data_write", { file, value });
}

async function engineCmd(
  cmd: string,
  timeoutMs?: number,
  payload?: Record<string, unknown> | null,
): Promise<unknown> {
  const r = (await invoke("engine_ipc", {
    cmd,
    timeoutMs,
    payload: payload === undefined ? null : payload,
  })) as {
    ok?: boolean;
    data?: unknown;
    error?: string;
  };
  if (r && r.ok === false) {
    throw new Error(r.error || "engine error");
  }
  return r?.data ?? r;
}

let accountSessionSyncPromise: Promise<boolean> | null = null;
let accountSessionSyncFinishedAt = 0;
/** Upgrade 後、ブラウザからアプリに戻ったら Settings を開き直す */
let checkoutReturnPending = false;
let checkoutBlurredSinceOpen = false;

/** ログイン中のみ /auth/session を再取得（短時間の重複呼び出しを抑止） */
async function syncAccountSession(): Promise<boolean> {
  const raw = (await readData("account")) as { session_token?: string } | null;
  if (!raw?.session_token?.trim()) return false;

  const now = Date.now();
  if (accountSessionSyncPromise) {
    return accountSessionSyncPromise;
  }
  if (now - accountSessionSyncFinishedAt < 2500) {
    return true;
  }

  accountSessionSyncPromise = (async () => {
    try {
      await engineCmd("account_refresh", 15_000);
      accountSessionSyncFinishedAt = Date.now();
      return true;
    } catch {
      return false;
    } finally {
      accountSessionSyncPromise = null;
    }
  })();
  return accountSessionSyncPromise;
}

function routeFromHash(): string {
  const h = window.location.hash.replace(/^#/, "");
  if (!h || h === "settings") return ROUTE_SETTINGS_GENERAL;
  if (SHELL_KNOWN_ROUTES.has(h)) return h;
  return ROUTE_SETTINGS_GENERAL;
}

function buildLayout() {
  document.body.innerHTML = "";
  document.body.className = "shell-body";
  const root = el("div", "shell-root");
  const aside = el("aside", "shell-aside");
  const nav = el("nav", "shell-nav");
  const main = el("main", "shell-main");
  const content = el("div", "shell-content");
  const boot = document.createElement("div");
  boot.id = "voxera-boot-loading";
  boot.setAttribute(
    "style",
    "box-sizing:border-box;padding:1.5rem 1.25rem;color:#1a1a1a;background:#e2e4e8;font:14px/1.45 system-ui,sans-serif;border-radius:8px;max-width:32rem",
  );
  boot.innerHTML = `<strong>${S.settingsBootLoading}</strong><br />${S.settingsBootLoadingLead}`;
  content.append(boot);
  main.append(content);
  root.append(aside, main);
  document.body.append(root);

  function navBtn(key: string, label: string) {
    const b = el("button", "nav-btn", label);
    b.dataset.route = key;
    b.addEventListener("click", () => {
      window.location.hash = key;
      render();
    });
    return b;
  }

  nav.append(
    navBtn(ROUTE_SETTINGS_GENERAL, S.navGeneral),
    navBtn(ROUTE_SETTINGS_MULTILINGUAL, S.settingsMultilingualHub),
    navBtn(ROUTE_SETTINGS_SPECIAL, S.settingsSpecialCommands),
    navBtn(ROUTE_SETTINGS_CUSTOM, S.settingsInstructions),
    navBtn("dictionary", S.navDictionary),
    navBtn("history", S.navHistory),
    navBtn(ROUTE_SETTINGS_UPDATES, S.navUpdates),
  );
  aside.append(nav);
  return content;
}

let contentRoot: HTMLElement;

async function loadAll(route: string) {
  const s = (await readData("settings")) as Settings | null;
  const acct = (await readData("account")) as {
    user?: { plan_type?: string };
    session_token?: string;
  } | null;
  const sessionTok = (acct?.session_token || "").trim();
  const u = acct?.user;
  const signedIn =
    !!sessionTok && u != null && typeof u === "object";

  let usageForCache: UsageStatsPayload | "skip" | null = "skip";
  if (signedIn && shouldPrefetchUsageStats(route)) {
    try {
      usageForCache = (await engineCmd("usage_stats", 12_000)) as UsageStatsPayload;
    } catch {
      usageForCache = "skip";
    }
  } else if (!sessionTok) {
    usageForCache = null;
  } else {
    usageForCache = "skip";
  }

  const d = (await readData("dictionary")) as {
    recognition_words?: string[];
    free_active_words?: string[];
    phrase_replacements?: Record<string, string>;
  } | null;
  const h = (await readData("history")) as unknown[] | null;
  const ins = (await readData("custom_instructions")) as typeof instructionsDoc;

  settingsCache =
    s && typeof s === "object" && !Array.isArray(s) ? { ...s } : {};
  accountSignedIn = signedIn;
  accountCache =
    acct && typeof acct === "object"
      ? {
          session_token: acct.session_token,
          user: acct.user ? { ...(acct.user as Record<string, unknown>) } : undefined,
        }
      : null;
  if (usageForCache === null) {
    usageStatsCache = null;
  } else if (usageForCache !== "skip") {
    usageStatsCache = usageForCache;
  }

  dictWords = Array.isArray(d?.recognition_words)
    ? [...d!.recognition_words!]
    : [];
  dictActiveWords = Array.isArray(d?.free_active_words)
    ? [...d!.free_active_words!]
    : [];
  dictPhraseReplacements =
    d?.phrase_replacements &&
    typeof d.phrase_replacements === "object" &&
    d.phrase_replacements !== null
      ? { ...d.phrase_replacements }
      : {};
  dictActiveWords = [...dictWords];
  historyEntries = Array.isArray(h) ? h : [];
  instructionsDoc =
    ins && typeof ins === "object" ? ins : { global: [] };
  if (!Array.isArray(instructionsDoc.global)) instructionsDoc.global = [];
}

function mergeSettingsPatch(patch: Partial<Settings>) {
  settingsCache = { ...settingsCache, ...patch };
}

async function saveSettings() {
  await writeData("settings", settingsCache);
}

async function saveDictionary() {
  const active = [...dictWords];
  await writeData("dictionary", {
    recognition_words: dictWords,
    free_active_words: active,
    phrase_replacements: dictPhraseReplacements,
  });
}

async function saveInstructions() {
  await writeData("custom_instructions", instructionsDoc);
}

async function saveHistoryData(entries: unknown[]) {
  historyEntries = entries;
  await writeData("history", entries);
}

function renderSettingsGeneral(container: HTMLElement) {
  detachHotkeyCaptureListener();
  container.innerHTML = "";
  const wrap = el("div", "panel spc-panel panel--settings-subpage history-panel");
  wrap.append(
    el("h1", "panel-title", S.navGeneral),
    el("p", "settings-panel-lead", S.settingsGeneralPanelLead),
  );

  const accSigned = el("div", "acc-signed");
  const accIdRow = el("div", "acc-identity");
  const accIdAvatar = el("div", "spc-card__icon");
  accIdAvatar.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" /><circle cx="12" cy="7" r="4" /></svg>';
  const accIdMain = el("div", "acc-identity-main");
  const accEmailRow = el("div", "acc-email-row");
  const accProBadge = el("span", "acc-pro-badge", S.accountProBadge);
  const accFreeBadge = el("span", "acc-free-badge", S.accountFreeBadge);
  const accEmail = el("div", "acc-email", "");
  accEmailRow.append(accProBadge, accFreeBadge, accEmail);
  accIdMain.append(accEmailRow);
  accIdRow.append(accIdAvatar, accIdMain);
  const accUsageBucket = el("div", "acc-usage-bucket");
  accSigned.append(accIdRow, accUsageBucket);
  accSigned.style.display = "none";
  const accLines = el("div", "account-status-stack acc-account-stack");
  accLines.append(accSigned);
  const accRow = el("div", "btn-row acc-account-actions");

  function refreshUsageStats() {
    if (usageStatsCache) {
      applyUsageDisplay(accUsageBucket, usageStatsCache);
    } else {
      applyUsageDisplay(accUsageBucket, null);
    }
    void (async () => {
      try {
        const raw = await readData("account");
        const accJson = raw as { session_token?: string } | null;
        if (!accJson?.session_token) {
          usageStatsCache = null;
          applyUsageDisplay(accUsageBucket, null);
          return;
        }
        const s = (await engineCmd("usage_stats", 12_000)) as UsageStatsPayload;
        usageStatsCache = s;
        applyUsageDisplay(accUsageBucket, s);
      } catch {
        if (!usageStatsCache) applyUsageDisplay(accUsageBucket, null);
      }
    })();
  }
  const btnInGoogle = oauthSignInButton("google", S.accountSignInGoogle);
  const btnInMicrosoft = oauthSignInButton(
    "microsoft",
    S.accountSignInMicrosoft,
  );
  const oauthBlock = el("div", "oauth-signin-block");
  const oauthBtnRow = el("div", "oauth-signin-buttons");
  oauthBtnRow.append(btnInGoogle, btnInMicrosoft);
  oauthBlock.append(
    el("span", "oauth-signin-prefix", S.accountSignInWithPrefix),
    oauthBtnRow,
  );
  const btnUp = el("button", "btn primary", S.accountUpgrade);
  const btnMan = el("button", "btn primary", S.accountManage);
  const btnOut = el("button", "btn secondary", S.accountSignOut);

  function applyAccountUi(
    raw: {
      session_token?: string;
      user?: Record<string, unknown>;
    } | null | undefined,
    options?: { refreshUsage?: boolean },
  ) {
    if (!raw || raw === null) {
      accSigned.style.display = "none";
      accLines.style.display = "none";
      accEmail.textContent = "";
      accProBadge.classList.remove("acc-pro-badge--active");
      accFreeBadge.classList.remove("acc-free-badge--active");
      applyUsageDisplay(accUsageBucket, null);
      oauthBlock.style.display = "";
      btnUp.style.display = "none";
      btnMan.style.display = "none";
      btnOut.style.display = "none";
      accRow.classList.add("acc-account-actions--signed-out");
      accRow.classList.remove("acc-account-actions--signed-in");
      return;
    }
    const tok = raw.session_token;
    const u = raw.user;
    const email = (u?.email as string) || "";
    const plan = (u?.plan_type as string) || "free";
    const pro = plan.toLowerCase() === "pro";
    if (tok && u) {
      accEmail.textContent = email;
      if (pro) {
        accProBadge.classList.add("acc-pro-badge--active");
        accFreeBadge.classList.remove("acc-free-badge--active");
      } else {
        accProBadge.classList.remove("acc-pro-badge--active");
        accFreeBadge.classList.add("acc-free-badge--active");
      }
      accLines.style.display = "";
      accSigned.style.display = "";
      oauthBlock.style.display = "none";
      btnUp.style.display = pro ? "none" : "inline-block";
      btnMan.style.display = pro ? "inline-block" : "none";
      btnOut.style.display = "inline-block";
      accRow.classList.remove("acc-account-actions--signed-out");
      accRow.classList.add("acc-account-actions--signed-in");
      if (options?.refreshUsage !== false) refreshUsageStats();
    } else {
      usageStatsCache = null;
      accSigned.style.display = "none";
      accLines.style.display = "none";
      accEmail.textContent = "";
      accProBadge.classList.remove("acc-pro-badge--active");
      accFreeBadge.classList.remove("acc-free-badge--active");
      applyUsageDisplay(accUsageBucket, null);
      oauthBlock.style.display = "";
      btnUp.style.display = "none";
      btnMan.style.display = "none";
      btnOut.style.display = "none";
      accRow.classList.add("acc-account-actions--signed-out");
      accRow.classList.remove("acc-account-actions--signed-in");
    }
  }

  async function refreshAccountUi() {
    const raw = await readData("account");
    applyAccountUi(
      raw as {
        session_token?: string;
        user?: Record<string, unknown>;
      } | null,
    );
  }

  async function runOAuthLogin(provider: "google" | "microsoft") {
    btnInGoogle.disabled = true;
    btnInMicrosoft.disabled = true;
    try {
      await engineCmd("oauth_login", 130_000, { provider });
      await render();
    } catch {
      /* キャンセル/拒否/例外: エンジンは error 応答。UI を再描画して inert/ナビを正す */
      await render();
    } finally {
      btnInGoogle.disabled = false;
      btnInMicrosoft.disabled = false;
    }
  }

  btnInGoogle.addEventListener("click", async () => {
    await runOAuthLogin("google");
  });
  btnInMicrosoft.addEventListener("click", async () => {
    await runOAuthLogin("microsoft");
  });
  btnOut.addEventListener("click", async () => {
    await invoke("account_logout");
    await render();
  });
  btnUp.addEventListener("click", async () => {
    btnUp.disabled = true;
    try {
      const r = (await engineCmd("polar_checkout", 45_000)) as {
        url?: string;
      };
      if (!r?.url) {
        throw new Error("Checkout URL was empty.");
      }
      checkoutReturnPending = true;
      checkoutBlurredSinceOpen = false;
      await invoke("open_external_url", { url: r.url });
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      alert(msg.trim() || "Could not open checkout.");
    } finally {
      btnUp.disabled = false;
    }
  });
  btnMan.addEventListener("click", async () => {
    try {
      const r = (await engineCmd("polar_portal", 30_000)) as { url?: string };
      if (r?.url) await invoke("open_external_url", { url: r.url });
      else alert("Could not open customer portal.");
    } catch {
      alert("Could not open customer portal.");
    }
  });

  accRow.append(oauthBlock, btnUp, btnMan, btnOut);
  applyAccountUi(accountCache, { refreshUsage: accountSignedIn });
  void refreshAccountUi();

  const accBody = el("div", "spc-card-body spc-card-body--account");
  accBody.append(accLines, accRow);
  const accCard = el("div", "settings-card spc-hero settings-card-elevated");
  accCard.append(accBody);

  if (!accountSignedIn) {
    const onlyStack = el("div", "settings-stack");
    onlyStack.append(accCard);
    wrap.append(onlyStack);
    container.append(wrap);
    return;
  }

  const gated = el("div", "settings-gated");

  // Language
  const langSel = el("select", "input input-block") as HTMLSelectElement;
  fillLanguageSelect(langSel);
  {
    const raw = (settingsCache.language as string) || "ja";
    langSel.value = isUiLanguageCode(raw) ? raw : "ja";
  }
  langSel.addEventListener("change", async () => {
    mergeSettingsPatch({ language: langSel.value });
    await saveSettings();
  });
  const langField = el("div", "field");
  langField.append(langSel);

  const appHead = el("div", "spc-card__head");
  const appIcon = el("div", "spc-card__icon");
  appIcon.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2" /><path d="M8 21h8M12 17v4" /></svg>';
  const appTitle = el("div", "spc-card__head-text");
  appTitle.append(el("div", "settings-card-title", S.settingsGeneralCardApp));
  appHead.append(appIcon, appTitle);
  const appBody = el("div", "spc-card-body");
  appBody.append(langField);
  const appCard = el("div", "settings-card spc-hero settings-card-elevated");
  appCard.append(appHead, appBody);

  // Hotkey (press keys to register)
  const hkMain = el("div", "gen-hotkey-inner");
  const hotkeyBlock = el("div", "gen-hotkey-block");
  const lead = el("p", "gen-hotkey-lead", S.settingsHotkeyHelp);
  const statusRow = el("div", "gen-hotkey-status");
  const curLabel = el("span", "gen-hotkey-status-label", S.settingsHotkeyCurrent);
  const curPills = el("span", "gen-hotkey-pills");
  function fillHotkeyPillsFromDisplay(display: string) {
    curPills.replaceChildren();
    const parts = display
      .split(/\s*\+\s*/)
      .map((p) => p.trim())
      .filter(Boolean);
    if (parts.length === 0) {
      curPills.append(el("span", "gen-kbd", "—"));
      return;
    }
    for (let i = 0; i < parts.length; i++) {
      if (i > 0) curPills.append(el("span", "gen-kbd-join", "+"));
      curPills.append(el("span", "gen-kbd", parts[i]!));
    }
  }
  function refreshHotkeyDisplay() {
    const display = formatHotkeyDisplay(
      (settingsCache.hotkey_modifier as string) || "",
      (settingsCache.hotkey_key as string) || "left shift",
    );
    fillHotkeyPillsFromDisplay(display);
  }
  refreshHotkeyDisplay();
  statusRow.append(curLabel, curPills);
  hotkeyBlock.append(lead, statusRow);
  hkMain.append(hotkeyBlock);
  const capRow = el("div", "gen-hotkey-cap-row");
  const captureBtn = el("button", "btn secondary gen-hotkey-set-btn", S.settingsHotkeyCapture);
  const listenNote = el("p", "gen-hotkey-listen hint small");
  listenNote.style.display = "none";
  capRow.append(captureBtn);
  hkMain.append(capRow);
  hkMain.append(listenNote);

  let capturingHotkey = false;
  /** 修飾キーを押しっぱなしにして2つ目を待っているとき、その1つ目の KeyboardEvent.code */
  let chordPendingFirstCode: string | null = null;
  function stopHotkeyCapture() {
    capturingHotkey = false;
    chordPendingFirstCode = null;
    detachHotkeyCaptureListener();
    captureBtn.textContent = S.settingsHotkeyCapture;
    listenNote.style.display = "none";
    listenNote.textContent = "";
  }
  function applyParsedHotkey(parsed: {
    modifier: string;
    key: string;
  }) {
    mergeSettingsPatch({
      hotkey_modifier: parsed.modifier,
      hotkey_key: parsed.key,
    });
    void (async () => {
      await saveSettings();
      refreshHotkeyDisplay();
      stopHotkeyCapture();
    })();
  }
  captureBtn.addEventListener("click", () => {
    if (capturingHotkey) {
      stopHotkeyCapture();
      return;
    }
    detachHotkeyCaptureListener();
    capturingHotkey = true;
    chordPendingFirstCode = null;
    captureBtn.textContent = S.settingsHotkeyCancel;
    listenNote.textContent = S.settingsHotkeyListening;
    listenNote.style.display = "block";
    hotkeyKeyupListener = (e: KeyboardEvent) => {
      if (!capturingHotkey || chordPendingFirstCode === null) return;
      if (e.code !== chordPendingFirstCode) return;
      const solo = soloBindingFromModifierCode(e.code);
      chordPendingFirstCode = null;
      if (solo) {
        applyParsedHotkey(solo);
      } else {
        listenNote.textContent = S.settingsHotkeyListening;
      }
    };
    hotkeyCaptureListener = (e: KeyboardEvent) => {
      if (!capturingHotkey) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      if (e.code === "Escape") {
        stopHotkeyCapture();
        return;
      }
      if (e.repeat) return;
      const parsed = parseHotkeyFromKeyboardEvent(e);
      if (!parsed) {
        listenNote.textContent = S.settingsHotkeyUnknown;
        listenNote.style.display = "block";
        return;
      }
      if (!chordPendingFirstCode && isModifierOnlyBinding(parsed)) {
        chordPendingFirstCode = e.code;
        listenNote.textContent = S.settingsHotkeyChordNext;
        listenNote.style.display = "block";
        return;
      }
      chordPendingFirstCode = null;
      applyParsedHotkey(parsed);
    };
    window.addEventListener("keydown", hotkeyCaptureListener, true);
    window.addEventListener("keyup", hotkeyKeyupListener, true);
    captureBtn.blur();
  });
  const hkBody = el("div", "spc-card-body");
  hkBody.append(hkMain);
  const hkHead = el("div", "spc-card__head");
  const hkIcon = el("div", "spc-card__icon");
  hkIcon.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="7" width="20" height="11" rx="2" /><path d="M6 11h.01M10 11h.01M14 11h.01M18 11h.01M7 15h10" /></svg>';
  const hkTitleWrap = el("div", "spc-card__head-text");
  hkTitleWrap.append(el("div", "settings-card-title", S.settingsGeneralCardHotkey));
  hkHead.append(hkIcon, hkTitleWrap);
  const hkCard = el("div", "settings-card spc-hero settings-card-elevated");
  hkCard.append(hkHead, hkBody);

  // Privacy
  const privHead = el("div", "spc-card__head");
  const privIcon = el("div", "spc-card__icon");
  privIcon.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /></svg>';
  const privTitleWrap = el("div", "spc-card__head-text");
  privTitleWrap.append(
    el("div", "settings-card-title", S.settingsGeneralCardPrivacy),
  );
  privHead.append(privIcon, privTitleWrap);
  const privCb = el("input") as HTMLInputElement;
  privCb.type = "checkbox";
  privCb.checked = !!settingsCache.privacy_mode;
  const privLbl = el("label", "check-line gen-hero__toggle");
  privLbl.append(
    privCb,
    document.createTextNode(" " + S.settingsPrivacyMode),
  );
  privCb.addEventListener("change", async () => {
    mergeSettingsPatch({ privacy_mode: privCb.checked });
    await saveSettings();
  });
  const privBlock = el("div", "gen-privacy-block");
  privBlock.append(privLbl);
  const privBody = el("div", "spc-card-body");
  privBody.append(privBlock);
  const privCard = el("div", "settings-card spc-hero settings-card-elevated");
  privCard.append(privHead, privBody);

  const genStack = el("div", "settings-stack");
  genStack.append(hkCard, appCard, privCard);
  gated.append(genStack);
  const generalStack = el("div", "settings-stack");
  generalStack.append(accCard, gated);
  wrap.append(generalStack);
  container.append(wrap);
}

function renderSettingsUpdates(container: HTMLElement) {
  detachHotkeyCaptureListener();
  container.innerHTML = "";
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.navUpdates),
    el("p", "settings-panel-lead", S.settingsUpdatesPanelLead),
  );

  const headU = el("div", "spc-card__head");
  const iconU = el("div", "spc-card__icon");
  iconU.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" /><path d="M3.27 6.96L12 12.01l8.73-5.05" /><path d="M12 22.08V12" /></svg>';
  const headTextU = el("div", "spc-card__head-text");
  headTextU.append(el("div", "settings-card-title", S.settingsUpdatesCardTitle));
  headU.append(iconU, headTextU);

  const upBody = el("div", "spc-card-body spc-card-body--updates");
  const upLbl = el("label", "check-line");
  const upCb = el("input") as HTMLInputElement;
  upCb.type = "checkbox";
  upCb.checked = settingsCache.auto_update_check !== false;
  upLbl.append(upCb, document.createTextNode(" " + S.settingsAutoUpdate));
  upCb.addEventListener("change", async () => {
    mergeSettingsPatch({ auto_update_check: upCb.checked });
    await saveSettings();
  });
  const ver = el("p", "muted spc-updates-version");
  invoke<string>("app_version").then((v) => {
    ver.textContent = `Version ${v}`;
  });
  const chk = el("button", "btn secondary", S.settingsCheckUpdate) as HTMLButtonElement;

  // 進捗バー状態をリセットして通常ボタンに戻す
  const resetProgress = () => {
    chk.classList.remove("btn--progress", "is-indeterminate", "is-error");
    chk.style.removeProperty("--progress");
  };
  const setProgressPct = (pct: number) => {
    chk.classList.add("btn--progress");
    chk.classList.remove("is-indeterminate", "is-error");
    chk.style.setProperty("--progress", `${Math.max(0, Math.min(100, pct))}%`);
  };
  const setIndeterminate = () => {
    chk.classList.add("btn--progress", "is-indeterminate");
    chk.classList.remove("is-error");
    chk.style.setProperty("--progress", "100%");
  };

  const isWindows = (() => {
    const ua = navigator.userAgent || "";
    const plat = (navigator as Navigator & { platform?: string }).platform ?? "";
    return /Win/i.test(plat) || /Windows/i.test(ua);
  })();

  chk.addEventListener("click", async () => {
    const originalLabel = chk.textContent ?? S.settingsCheckUpdate;
    chk.disabled = true;
    chk.textContent = S.settingsCheckUpdateChecking;
    resetProgress();
    try {
      const d = (await engineCmd("check_update", 30_000)) as Record<
        string,
        unknown
      >;
      const has = d?.has_update as boolean;
      const nv = d?.version as string;
      const pu = d?.primary_url as string;
      const gh = d?.github_url as string;
      const notes = d?.release_notes as string;
      const err = d?.error as string;
      if (err && !has) {
        alert(`${S.settingsCheckUpdateFail}: ${err}`);
        return;
      }
      if (!has) {
        alert(S.settingsCheckUpdateUpToDate.replace("{version}", nv || ""));
        return;
      }

      // Windows のパッケージ実行時のみサイレント自動更新が使える（pu は GitHub Setup EXE）。
      // 開発環境などではリリースページをブラウザで開く。
      if (isWindows && pu && /\.exe$/i.test(pu)) {
        const ok = (await invoke("update_confirm_dialog", {
          version: nv,
          notes: notes || "",
        })) as boolean;
        if (!ok) return;

        setIndeterminate();
        chk.textContent = S.settingsUpdateStarting;

        const unlisten = await listen<{
          phase?: string;
          written?: number;
          total?: number;
          error?: string;
        }>("voxera-update-status", ({ payload }) => {
          if (!payload) return;
          if (payload.phase === "downloading") {
            const written = Number(payload.written ?? 0);
            const total = Number(payload.total ?? 0);
            const mb = (written / (1024 * 1024)).toFixed(1);
            if (total > 0) {
              const pct = Math.min(100, Math.round((written / total) * 100));
              const tmb = (total / (1024 * 1024)).toFixed(1);
              setProgressPct(pct);
              chk.textContent = S.settingsUpdateDownloading
                .replace("{pct}", String(pct))
                .replace("{mb}", mb)
                .replace("{tmb}", tmb);
            } else {
              setIndeterminate();
              chk.textContent = S.settingsUpdateDownloadingNoTotal.replace(
                "{mb}",
                mb,
              );
            }
          } else if (payload.phase === "verifying") {
            setIndeterminate();
            chk.textContent = S.settingsUpdateVerifying;
          } else if (payload.phase === "launching") {
            setIndeterminate();
            chk.textContent = S.settingsUpdateLaunching;
          } else if (payload.phase === "error") {
            chk.classList.add("btn--progress", "is-error");
            chk.classList.remove("is-indeterminate");
            chk.textContent = `${S.settingsUpdateFailed}: ${payload.error || ""}`;
          }
        });

        try {
          await invoke("update_install", { url: pu, version: nv });
          // ここまで来た時点で app.quit() が呼ばれているはず。表示は念のため。
        } catch (e) {
          const msg = e instanceof Error ? e.message : String(e);
          chk.classList.add("btn--progress", "is-error");
          chk.classList.remove("is-indeterminate");
          chk.textContent = `${S.settingsUpdateFailed}: ${msg}`;
          alert(`${S.settingsUpdateFailed}: ${msg}`);
        } finally {
          unlisten();
        }
        return;
      }

      // 非 Windows / 非パッケージ環境のフォールバック
      const open = pu || gh;
      if (open && confirm(`Update available: v${nv}. Open release page?`)) {
        await invoke("open_external_url", { url: open });
      }
    } catch (e) {
      alert(`${S.settingsCheckUpdateFail}: ${e}`);
    } finally {
      chk.disabled = false;
      // エラー表示中はラベルを戻さず、ユーザーが状況確認できるよう残す
      if (!chk.classList.contains("is-error")) {
        chk.textContent = originalLabel;
        resetProgress();
      }
    }
  });
  upBody.append(upLbl, ver, chk);
  const upCard = el("div", "settings-card spc-hero settings-card-elevated");
  upCard.append(headU, upBody);
  const stackU = el("div", "settings-stack");
  stackU.append(upCard);
  wrap.append(stackU);
  container.append(wrap);
}

function renderSettingsMultilingual(container: HTMLElement) {
  detachHotkeyCaptureListener();
  container.innerHTML = "";
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.settingsMultilingualHub),
    el("p", "settings-panel-lead", S.settingsMultilingualPanelLead),
  );

  const gated = el("div", "settings-gated");
  if (!accountSignedIn) gated.setAttribute("inert", "");

  const featureIcon = el("div", "spc-card__icon");
  featureIcon.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 21a9 9 0 100-18 9 9 0 000 18z" /><path d="M2.4 9h19.2M2.4 15h19.2" /><path d="M12 3a15.3 15.3 0 010 18M12 3a15.3 15.3 0 000 18" /></svg>';
  const featureHeadText = el("div", "spc-card__head-text");
  featureHeadText.append(
    el("div", "settings-card-title", S.settingsMultilingualCardFeature),
  );
  const featureHead = el("div", "spc-card__head");
  featureHead.append(featureIcon, featureHeadText);

  const hubCb = el("input") as HTMLInputElement;
  hubCb.type = "checkbox";
  hubCb.checked = !!settingsCache.multilingual_hub_enabled;
  const hubLbl = el("label", "check-line gen-hero__toggle mhub-hero__toggle");
  hubLbl.append(
    hubCb,
    document.createTextNode(" " + S.settingsMultilingualHubEnable),
  );

  const featureBody = el("div", "spc-card-body");
  featureBody.append(
    hubLbl,
    el("p", "hint small spc-hero__hint", S.settingsMultilingualHint),
  );
  const featureCard = el("div", "settings-card spc-hero settings-card-elevated");
  featureCard.append(featureHead, featureBody);

  const tgtSel = el("select", "input input-block") as HTMLSelectElement;
  fillLanguageSelect(tgtSel);
  {
    const v = (settingsCache.multilingual_target_language as string) || "en";
    tgtSel.value = isUiLanguageCode(v) ? v : "en";
  }
  const regSel = el("select", "input input-block") as HTMLSelectElement;
  for (const [val, sk] of MULTILINGUAL_REGISTER_KEYS) {
    const opt = el("option", undefined, S[sk as keyof typeof S]) as HTMLOptionElement;
    opt.value = val;
    regSel.append(opt);
  }
  {
    const rv = (settingsCache.multilingual_register as string) || "neutral";
    const migrated =
      LEGACY_MULTILINGUAL_REGISTER[rv] ?? rv;
    const allowed = MULTILINGUAL_REGISTER_KEYS.map((x) => x[0]) as MultilingualRegisterId[];
    const pick: MultilingualRegisterId = allowed.includes(migrated as MultilingualRegisterId)
      ? (migrated as MultilingualRegisterId)
      : "neutral";
    regSel.value = pick;
  }

  const outIcon = el("div", "spc-card__icon");
  outIcon.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z" /></svg>';
  const outHeadText = el("div", "spc-card__head-text");
  outHeadText.append(
    el("div", "settings-card-title", S.settingsMultilingualFormatCard),
  );
  const outHead = el("div", "spc-card__head");
  outHead.append(outIcon, outHeadText);
  const outBody = el("div", "spc-card-body");
  const fieldTgt = el("div", "field");
  fieldTgt.append(
    el("span", "field-label", S.settingsMultilingualTarget),
    tgtSel,
  );
  const fieldReg = el("div", "field");
  fieldReg.append(
    el("span", "field-label", S.settingsMultilingualRegister),
    regSel,
  );
  outBody.append(fieldTgt, fieldReg);
  const outCard = el("div", "settings-card spc-hero settings-card-elevated");
  outCard.append(outHead, outBody);

  function syncMhubFormatBlockEnabled() {
    const on = hubCb.checked;
    if (on) {
      outCard.removeAttribute("inert");
    } else {
      outCard.setAttribute("inert", "");
    }
    outCard.classList.toggle("mhub-format-card--disabled", !on);
    tgtSel.disabled = !on;
    regSel.disabled = !on;
  }
  syncMhubFormatBlockEnabled();

  const stack = el("div", "settings-stack");
  stack.append(featureCard, outCard);
  gated.append(stack);

  hubCb.addEventListener("change", async () => {
    syncMhubFormatBlockEnabled();
    mergeSettingsPatch({ multilingual_hub_enabled: hubCb.checked });
    await saveSettings();
  });
  tgtSel.addEventListener("change", async () => {
    mergeSettingsPatch({ multilingual_target_language: tgtSel.value });
    await saveSettings();
  });
  regSel.addEventListener("change", async () => {
    mergeSettingsPatch({ multilingual_register: regSel.value });
    await saveSettings();
  });

  wrap.append(gated);
  container.append(wrap);
}

function formatSpecialCommandKeyLabel(k: string): string {
  const m: Record<string, string> = {
    backspace: "Backspace",
    enter: "Enter",
    tab: "Tab",
    space: "Space",
    escape: "Esc",
  };
  const l = k.toLowerCase();
  if (m[l]) return m[l];
  if (k.length === 1) return k.toUpperCase();
  return k.charAt(0).toUpperCase() + k.slice(1).toLowerCase();
}

function specialCommandTriggerPlaceholder(k: string): string {
  const m: Record<string, string> = {
    enter: S.cmdTriggerPlaceholderEnter,
    tab: S.cmdTriggerPlaceholderTab,
    backspace: S.cmdTriggerPlaceholderBackspace,
  };
  return m[k.toLowerCase()] ?? S.cmdTriggers;
}

function renderSettingsSpecialCommands(container: HTMLElement) {
  detachHotkeyCaptureListener();
  container.innerHTML = "";
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.settingsSpecialCommands),
    el("p", "settings-panel-lead", S.settingsSpecialCommandsPanelLead),
  );

  const gated = el("div", "settings-gated");
  if (!accountSignedIn) gated.setAttribute("inert", "");

  const tbl = el("table", "data-table spc-table");
  const thead = el("thead");
  const hr = el("tr");
  hr.append(
    el("th", "spc-th", S.cmdKey),
    el("th", "spc-th spc-th--wide", S.cmdTriggers),
  );
  thead.append(hr);
  const tb = el("tbody");
  tbl.append(thead, tb);
  const cmds = (settingsCache.special_commands as Record<string, string[]>) || {
    enter: ["エンターキー"],
    tab: ["タブキー"],
    backspace: ["バックキー"],
  };
  function row(k: string, triggers: string[]) {
    const tr = el("tr");
    const td0 = el("td", "spc-td spc-td--key");
    const kbd = el("kbd", "spc-kbd", formatSpecialCommandKeyLabel(k));
    kbd.title = k;
    td0.append(kbd);
    const td1 = el("td", "spc-td spc-td--triggers");
    const inp = el("input", "input spc-trigger-input") as HTMLInputElement;
    inp.setAttribute("aria-label", S.cmdTriggers);
    inp.setAttribute("spellcheck", "false");
    inp.setAttribute("autocomplete", "off");
    inp.placeholder = specialCommandTriggerPlaceholder(k);
    inp.value = triggers.join(", ");
    inp.addEventListener("change", async () => {
      const next = { ...cmds };
      next[k] = inp.value
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      mergeSettingsPatch({ special_commands: next });
      await saveSettings();
    });
    td1.append(inp);
    tr.append(td0, td1);
    return tr;
  }
  for (const k of Object.keys(cmds)) {
    tb.append(row(k, cmds[k] || []));
  }

  const cardHead = el("div", "spc-card__head");
  const iconWrap = el("div", "spc-card__icon");
  iconWrap.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="7" width="20" height="11" rx="2" /><path d="M6 11h.01M10 11h.01M14 11h.01M18 11h.01M7 15h10" /></svg>';
  const headText = el("div", "spc-card__head-text");
  headText.append(
    el("div", "settings-card-title", S.settingsSpecialCommandsCardTitle),
  );
  cardHead.append(iconWrap, headText);

  const tableWrap = el("div", "spc-table-wrap");
  tableWrap.append(tbl);

  const card = el("div", "settings-card spc-hero settings-card-elevated");
  card.append(cardHead, tableWrap);

  const stack = el("div", "settings-stack");
  stack.append(card);
  gated.append(stack);
  wrap.append(gated);
  container.append(wrap);
}

function renderSettingsCustomInstructions(container: HTMLElement) {
  detachHotkeyCaptureListener();
  container.innerHTML = "";
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.settingsInstructions),
    el("p", "settings-panel-lead", S.settingsInstructionsHint),
  );

  const gated = el("div", "settings-gated");
  if (!accountSignedIn) gated.setAttribute("inert", "");

  const headPreset = el("div", "spc-card__head");
  const iconPreset = el("div", "spc-card__icon");
  iconPreset.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z" /><path d="M14 2v6h6" /><path d="M8 13h8M8 17h4M8 9h1" /></svg>';
  const headTextPreset = el("div", "spc-card__head-text");
  headTextPreset.append(
    el("div", "settings-card-title", S.settingsActivePreset),
  );
  headPreset.append(iconPreset, headTextPreset);

  const bodyPreset = el("div", "spc-card-body");
  bodyPreset.append(
    el("p", "settings-card-subtitle", S.settingsSelectInstruction),
  );

  const selInst = el("select", "input input-block") as HTMLSelectElement;
  selInst.append(
    el("option", undefined, S.settingsNoInstruction) as HTMLOptionElement,
  );
  (selInst.firstChild as HTMLOptionElement).value = "";

  const previewPre = el("pre", "ci-preview");
  previewPre.textContent = "—";

  const delInst = el("button", "btn danger", S.settingsDelete);

  function updateInstructionPreview() {
    const t = selInst.value;
    const item = (instructionsDoc.global || []).find(
      (x) => (x.title || "") === t,
    );
    const body = item?.instruction?.trim();
    previewPre.textContent = body || "—";
    previewPre.classList.toggle("ci-preview--empty", !body);
  }

  function updatePresetDeleteState() {
    delInst.disabled = !selInst.value;
  }

  function rebuildInstCombo() {
    while (selInst.options.length > 1) selInst.remove(1);
    for (const item of instructionsDoc.global || []) {
      const t = item.title || "";
      if (!t) continue;
      const o = el("option", undefined, t) as HTMLOptionElement;
      o.value = t;
      selInst.append(o);
    }
    const cur = (settingsCache.selected_custom_instruction as string) || "";
    selInst.value = cur;
    updateInstructionPreview();
    updatePresetDeleteState();
  }
  delInst.addEventListener("click", async () => {
    const t = selInst.value;
    if (!t) return;
    instructionsDoc.global = (instructionsDoc.global || []).filter(
      (x) => x.title !== t,
    );
    if ((settingsCache.selected_custom_instruction as string) === t) {
      mergeSettingsPatch({ selected_custom_instruction: null });
    }
    await saveInstructions();
    await saveSettings();
    rebuildInstCombo();
  });

  rebuildInstCombo();

  selInst.addEventListener("change", async () => {
    mergeSettingsPatch({
      selected_custom_instruction: selInst.value || null,
    });
    await saveSettings();
    updateInstructionPreview();
    updatePresetDeleteState();
  });

  const previewBlock = el("div", "ci-preview-block");
  previewBlock.append(
    el("span", "field-label", S.settingsInstructionPreview),
    previewPre,
  );
  const presetActions = el("div", "ci-preset-actions");
  presetActions.append(delInst);
  presetActions.append(el("p", "settings-card-footnote", S.settingsDeleteHint));
  bodyPreset.append(selInst, previewBlock, presetActions);

  const cardPreset = el("div", "settings-card spc-hero settings-card-elevated");
  cardPreset.append(headPreset, bodyPreset);

  const openModalBtn = el("button", "btn primary", S.settingsNewInstructionCta);
  openModalBtn.type = "button";
  const headAdd = el("div", "spc-card__head");
  const iconAdd = el("div", "spc-card__icon");
  iconAdd.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 8v8M8 12h8" /></svg>';
  const headTextAdd = el("div", "spc-card__head-text");
  headTextAdd.append(
    el("div", "settings-card-title", S.settingsNewInstructionCard),
  );
  headAdd.append(iconAdd, headTextAdd);
  const bodyAdd = el("div", "spc-card-body");
  bodyAdd.append(
    el("p", "settings-card-subtitle", S.settingsNewInstructionHelp),
    openModalBtn,
  );
  const cardAdd = el(
    "div",
    "settings-card spc-hero settings-card-elevated ci-add-card",
  );
  cardAdd.append(headAdd, bodyAdd);
  const stack = el("div", "settings-stack");
  stack.append(cardPreset, cardAdd);
  gated.append(stack);
  wrap.append(gated);

  const titleInp = el("input", "input input-block") as HTMLInputElement;
  titleInp.placeholder = S.settingsInstructionTitlePh;
  titleInp.autocomplete = "off";
  const fieldName = el("div", "field");
  fieldName.append(
    el("span", "field-label", S.settingsInstructionFieldName),
    titleInp,
  );
  const bodyInp = el("textarea", "input input-block ci-textarea");
  bodyInp.placeholder = S.settingsInstructionBodyPh;
  const fieldBody = el("div", "field");
  fieldBody.append(
    el("span", "field-label", S.settingsInstructionFieldBody),
    bodyInp,
  );
  const addInst = el("button", "btn primary", S.settingsAdd);
  addInst.type = "button";
  const cancelModal = el("button", "btn secondary", S.settingsHotkeyCancel);
  cancelModal.type = "button";
  const modalFooter = el("div", "ci-modal__footer");
  modalFooter.append(cancelModal, addInst);
  const modalBody = el("div", "ci-modal__body");
  modalBody.append(fieldName, fieldBody);
  const modalTitle = el("h2", "ci-modal__title", S.settingsInstructionModalTitle);
  const modalHeader = el("div", "ci-modal__header");
  modalHeader.append(modalTitle);
  const modal = el("div", "ci-modal");
  modal.setAttribute("role", "dialog");
  modal.setAttribute("aria-modal", "true");
  modal.setAttribute("aria-labelledby", "ci-modal-instruction-title");
  modalTitle.id = "ci-modal-instruction-title";
  modal.append(modalHeader, modalBody, modalFooter);
  const backdrop = el("div", "ci-modal-backdrop");
  backdrop.append(modal);
  function closeInstructionModal() {
    backdrop.classList.remove("is-open");
    document.removeEventListener("keydown", onModalEsc);
    titleInp.value = "";
    bodyInp.value = "";
  }
  function openInstructionModal() {
    backdrop.classList.add("is-open");
    document.addEventListener("keydown", onModalEsc);
    void titleInp.focus();
  }
  function onModalEsc(e: KeyboardEvent) {
    if (e.key === "Escape") {
      e.preventDefault();
      closeInstructionModal();
    }
  }
  openModalBtn.addEventListener("click", () => {
    openInstructionModal();
  });
  cancelModal.addEventListener("click", () => {
    closeInstructionModal();
  });
  backdrop.addEventListener("click", (e) => {
    if (e.target === backdrop) {
      closeInstructionModal();
    }
  });
  addInst.addEventListener("click", async () => {
    const title = titleInp.value.trim();
    const instruction = bodyInp.value.trim();
    if (!title || !instruction) {
      alert("Title and content required.");
      return;
    }
    instructionsDoc.global = instructionsDoc.global || [];
    instructionsDoc.global.push({ title, instruction });
    await saveInstructions();
    closeInstructionModal();
    rebuildInstCombo();
  });

  container.append(wrap, backdrop);
}

function renderDictionary(container: HTMLElement) {
  container.innerHTML = "";
  if (!accountSignedIn) {
    const wrap = el("div", "panel spc-panel panel--settings-subpage");
    wrap.append(
      el("h1", "panel-title", S.navDictionary),
      el("p", "hint", S.settingsLockedHint),
    );
    container.append(wrap);
    return;
  }
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.navDictionary),
    el("p", "settings-panel-lead", S.dictIntro.replace("{max}", "800")),
  );

  const headDict = el("div", "spc-card__head");
  const iconDict = el("div", "spc-card__icon");
  iconDict.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z" /><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z" /><path d="M8 12h.01M12 12h.01M16 12h.01" /></svg>';
  const headTextDict = el("div", "spc-card__head-text");
  headTextDict.append(
    el("div", "settings-card-title", S.settingsDictionaryCardTitle),
  );
  headDict.append(iconDict, headTextDict);

  const bodyDict = el("div", "spc-card-body spc-card-body--dict");
  const statsEl = el("div", "dict-stats");
  const inp = el("input", "input dict-input-grow") as HTMLInputElement;
  inp.placeholder = S.dictPlaceholder;
  inp.setAttribute("autocomplete", "off");
  const add = el("button", "btn primary dict-add-btn", S.dictAdd);
  const addRow = el("div", "dict-add-row");
  addRow.append(inp, add);

  const list = el("div", "dict-list");
  const listScroll = el("div", "dict-list-scroll");
  listScroll.append(list);

  function refreshStats() {
    statsEl.replaceChildren();
    statsEl.append(
      el(
        "div",
        "dict-stat-pill",
        S.dictCount
          .replace("{count}", String(dictWords.length))
          .replace("{max}", "800"),
      ),
    );
  }

  function appendWordRow(x: string) {
    const row = el("div", "dict-row");
    const wordEl = el("span", "dict-word", x);
    row.append(wordEl);
    const tools = el("div", "dict-row-tools");
    const rm = el("button", "btn dict-remove-btn");
    rm.type = "button";
    rm.setAttribute("aria-label", S.dictRemoveWord);
    rm.append(document.createTextNode("×"));
    rm.addEventListener("click", async () => {
      dictWords = dictWords.filter((y) => y !== x);
      dictActiveWords = dictActiveWords.filter((y) => y !== x);
      await saveDictionary();
      renderDictionary(container);
    });
    tools.append(rm);
    row.append(tools);
    list.append(row);
  }

  function renderListBody() {
    list.replaceChildren();
    if (dictWords.length === 0) {
      list.append(el("p", "dict-empty", S.dictEmpty));
      return;
    }
    for (const x of dictWords) appendWordRow(x);
  }

  refreshStats();
  add.addEventListener("click", async () => {
    const w = inp.value.trim();
    if (!w) return;
    if (dictWords.length >= 800) {
      alert("Maximum 800 words.");
      return;
    }
    if (!dictWords.includes(w)) {
      dictWords.push(w);
      dictActiveWords = [...dictWords];
    }
    inp.value = "";
    await saveDictionary();
    refreshStats();
    renderListBody();
  });
  inp.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      add.click();
    }
  });

  renderListBody();
  bodyDict.append(statsEl, addRow, listScroll);
  const cardDict = el("div", "settings-card spc-hero settings-card-elevated");
  cardDict.append(headDict, bodyDict);
  const stackDict = el("div", "settings-stack");
  stackDict.append(cardDict);
  wrap.append(stackDict);
  container.append(wrap);
}

function renderHistory(container: HTMLElement) {
  container.innerHTML = "";
  if (!accountSignedIn) {
    const wrap = el("div", "panel spc-panel panel--settings-subpage");
    wrap.append(
      el("h1", "panel-title", S.historyTitle),
      el("p", "hint", S.settingsLockedHint),
    );
    container.append(wrap);
    return;
  }
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.historyTitle),
    el("p", "settings-panel-lead", S.settingsHistoryPanelLead),
  );
  const reportLead = el(
    "p",
    "settings-card-subtitle hist-report-lead",
    S.historySafetyLead,
  );
  const headHist = el("div", "spc-card__head");
  const iconHist = el("div", "spc-card__icon");
  iconHist.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /><path d="M3 12a9 9 0 0 0 1.1 4" /></svg>';
  const headTextHist = el("div", "spc-card__head-text");
  headTextHist.append(
    el("div", "settings-card-title", S.settingsHistoryCardTitle),
  );
  const clr = el("button", "btn danger hist-head-clear", S.historyClear);
  clr.addEventListener("click", async () => {
    if (!confirm(S.historyConfirmClear)) return;
    await saveHistoryData([]);
    renderHistory(container);
  });
  headHist.append(iconHist, headTextHist, clr);
  const bodyHist = el("div", "spc-card-body spc-card-body--history");
  const list = el("div", "hist-list");
  const listScrollH = el("div", "hist-list-scroll");
  listScrollH.append(list);
  const entries = [...historyEntries].reverse();
  const reportAddress = "contact@voxera-voiceapp.com";
  function reportHistoryEntry(item: Record<string, string>) {
    const subject = "Voxera report: AI output review";
    const output = (item.output_text || "").trim();
    // Some mail clients become unstable with very long mailto URLs.
    // Keep body compact and ASCII-friendly.
    const excerpt = output.length > 700 ? `${output.slice(0, 700)}...` : output;
    const body = [
      "Please review this AI-generated output.",
      "",
      "=== Please fill in ===",
      "Issue category (choose one):",
      "- Harmful / unsafe content",
      "- Sensitive or personal information",
      "- Dangerous or incorrect suggestion",
      "- Other:",
      "",
      "What happened? (required):",
      "[Write details here]",
      "",
      "=== Auto-attached reference (no input needed) ===",
      "App context:",
      `Type: ${item.type || ""}`,
      `Timestamp: ${item.timestamp || ""}`,
      "",
      "Output text (trimmed):",
      excerpt || "(empty)",
    ].join("\n");
    const mailto = `mailto:${reportAddress}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
    void invoke("open_external_url", { url: mailto });
  }
  if (entries.length === 0) {
    list.append(el("div", "hint", S.historyNoEntries));
  }
  for (const e of entries) {
    const item = e as Record<string, string>;
    const card = el("div", "hist-card");
    card.append(
      el("div", "hist-meta", `${item.type || ""} — ${item.timestamp || ""}`),
    );
    const out = el("pre", "hist-pre", item.output_text || "");
    const row = el("div", "hist-actions");
    const reportBtn = el("button", "btn secondary small", S.historyReportOutput);
    reportBtn.addEventListener("click", () => {
      reportHistoryEntry(item);
    });
    row.append(reportBtn);
    card.append(out, row);
    list.append(card);
  }
  bodyHist.append(reportLead, listScrollH);
  const cardHist = el("div", "settings-card spc-hero settings-card-elevated");
  cardHist.append(headHist, bodyHist);
  const stackHist = el("div", "settings-stack");
  stackHist.append(cardHist);
  wrap.append(stackHist);
  container.append(wrap);
}

async function render() {
  await loadAll(routeFromHash());
  const route = routeFromHash();
  if (!accountSignedIn && SHELL_NAV_REQUIRES_SIGNIN.includes(route)) {
    window.location.hash = ROUTE_SETTINGS_GENERAL;
    return;
  }
  document.querySelectorAll(".nav-btn").forEach((b) => {
    const btn = b as HTMLButtonElement;
    const key = (btn.dataset.route || "").trim();
    const on = key === route;
    btn.classList.toggle("active", on);
    const navLocked =
      !accountSignedIn && SHELL_NAV_REQUIRES_SIGNIN.includes(key);
    btn.disabled = navLocked;
    btn.title = navLocked ? S.navSignInRequired : "";
  });
  if (route === ROUTE_SETTINGS_GENERAL) renderSettingsGeneral(contentRoot);
  else if (route === ROUTE_SETTINGS_MULTILINGUAL)
    renderSettingsMultilingual(contentRoot);
  else if (route === ROUTE_SETTINGS_SPECIAL)
    renderSettingsSpecialCommands(contentRoot);
  else if (route === ROUTE_SETTINGS_CUSTOM)
    renderSettingsCustomInstructions(contentRoot);
  else if (route === ROUTE_SETTINGS_UPDATES) renderSettingsUpdates(contentRoot);
  else if (route === "dictionary") renderDictionary(contentRoot);
  else renderHistory(contentRoot);
}

function showInitFailure(err: unknown) {
  const msg = err instanceof Error ? err.message : String(err);
  document.body.innerHTML = "";
  document.body.className = "shell-body";
  const box = document.createElement("div");
  box.setAttribute("style", "padding:24px;max-width:560px;font-family:system-ui,sans-serif;");
  const h = document.createElement("h1");
  h.textContent = "Voxera を起動できませんでした";
  const p = document.createElement("p");
  p.textContent =
    "設定 UI を読み込めませんでした（多くの場合、エンジンが応答していない、または IPC がブロックされています）。詳細:";
  const pre = document.createElement("pre");
  pre.setAttribute(
    "style",
    "white-space:pre-wrap;background:#f4f4f4;padding:12px;border-radius:8px;font-size:13px;",
  );
  pre.textContent = msg;
  box.append(h, p, pre);
  document.body.append(box);
}

async function init() {
  try {
    contentRoot = buildLayout();
    const acctGate = (await readData("account")) as {
      session_token?: string;
    } | null;
    if (!acctGate?.session_token?.trim()) {
      window.location.hash = "settings";
    }
    await render();
    window.addEventListener("hashchange", () => void render());

    listen<Record<string, unknown>>("voxera-engine", (ev) => {
      const p = ev.payload;
      if (p.event === "open_route" && typeof p.route === "string") {
        window.location.hash = p.route;
        void getCurrentWindow().show();
        void getCurrentWindow().setFocus();
      }
      if (p.event === "history_changed") {
        if (routeFromHash() === "history") void render();
      }
    }).catch(console.error);

    listen("voxera-data-changed", () => {
      void render();
    }).catch(console.error);

    window.addEventListener("blur", () => {
      if (checkoutReturnPending) checkoutBlurredSinceOpen = true;
    });

    window.addEventListener("focus", () => {
      void (async () => {
        if (checkoutReturnPending && checkoutBlurredSinceOpen) {
          checkoutReturnPending = false;
          checkoutBlurredSinceOpen = false;
          try {
            await invoke("restart_settings_window");
          } catch (e) {
            console.error(e);
          }
          return;
        }
        const acct = (await readData("account")) as {
          session_token?: string;
        } | null;
        if (!acct?.session_token?.trim()) return;
        await syncAccountSession();
      })();
    });
  } catch (e) {
    console.error(e);
    showInitFailure(e);
  }
}

void init();

import { invoke } from "./platform_api";
import { S } from "./strings";
import {
  ROUTE_SETTINGS_GENERAL,
  SHELL_KNOWN_ROUTES,
  UI_LANGUAGE_CODES,
  UI_LANGUAGE_NAME,
  shell,
  shouldPrefetchUsageStats,
  type UiLanguageCode,
} from "./shell_state";
import type { Settings, UsageStatsPayload } from "./shell_types";

export function formatUILanguageLabel(code: string): string {
  const u = code.toLowerCase();
  const name = UI_LANGUAGE_NAME[u] ?? u.toUpperCase();
  return `${u.toUpperCase()} — ${name}`;
}

export function isUiLanguageCode(s: string): s is UiLanguageCode {
  return (UI_LANGUAGE_CODES as readonly string[]).includes(s);
}

export function fillLanguageSelect(sel: HTMLSelectElement) {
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
export function detachHotkeyCaptureListener() {
  if (shell.hotkeyCaptureListener) {
    window.removeEventListener("keydown", shell.hotkeyCaptureListener, true);
    shell.hotkeyCaptureListener = null;
  }
  if (shell.hotkeyKeyupListener) {
    window.removeEventListener("keyup", shell.hotkeyKeyupListener, true);
    shell.hotkeyKeyupListener = null;
  }
}
export function formatUsagePeriodDate(iso: string): string {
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
export function addOneDayToIsoDate(iso: string): string {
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

export function applyUsageDisplay(bucket: HTMLElement, s: UsageStatsPayload | null) {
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
export function el<K extends keyof HTMLElementTagNameMap>(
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

export function oauthSignInButton(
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
export async function readData(
  file:
    | "settings"
    | "dictionary"
    | "history"
    | "custom_instructions"
    | "account",
): Promise<unknown> {
  return invoke("data_read", { file });
}

export async function writeData(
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

export async function engineCmd(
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
/** ログイン中のみ /auth/session を再取得（短時間の重複呼び出しを抑止） */
export async function syncAccountSession(): Promise<boolean> {
  const raw = (await readData("account")) as { session_token?: string } | null;
  if (!raw?.session_token?.trim()) return false;

  const now = Date.now();
  if (shell.accountSessionSyncPromise) {
    return shell.accountSessionSyncPromise;
  }
  if (now - shell.accountSessionSyncFinishedAt < 2500) {
    return true;
  }

  shell.accountSessionSyncPromise = (async () => {
    try {
      await engineCmd("account_refresh", 15_000);
      shell.accountSessionSyncFinishedAt = Date.now();
      return true;
    } catch {
      return false;
    } finally {
      shell.accountSessionSyncPromise = null;
    }
  })();
  return shell.accountSessionSyncPromise;
}
export function routeFromHash(): string {
  const h = window.location.hash.replace(/^#/, "");
  if (!h || h === "settings") return ROUTE_SETTINGS_GENERAL;
  if (SHELL_KNOWN_ROUTES.has(h)) return h;
  return ROUTE_SETTINGS_GENERAL;
}
export function mergeSettingsPatch(patch: Partial<Settings>) {
  shell.settingsCache = { ...shell.settingsCache, ...patch };
}

export async function saveSettings() {
  await writeData("settings", shell.settingsCache);
}

export async function saveDictionary() {
  const active = [...shell.dictWords];
  await writeData("dictionary", {
    recognition_words: shell.dictWords,
    free_active_words: active,
    phrase_replacements: shell.dictPhraseReplacements,
  });
}

export async function saveInstructions() {
  await writeData("custom_instructions", shell.instructionsDoc);
}

export async function saveHistoryData(entries: unknown[]) {
  shell.historyEntries = entries;
  await writeData("history", entries);
}

export async function loadAll(route: string) {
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
  const ins = (await readData("custom_instructions")) as typeof shell.instructionsDoc;

  shell.settingsCache =
    s && typeof s === "object" && !Array.isArray(s) ? { ...s } : {};
  shell.accountSignedIn = signedIn;
  shell.accountCache =
    acct && typeof acct === "object"
      ? {
          session_token: acct.session_token,
          user: acct.user ? { ...(acct.user as Record<string, unknown>) } : undefined,
        }
      : null;
  if (usageForCache === null) {
    shell.usageStatsCache = null;
  } else if (usageForCache !== "skip") {
    shell.usageStatsCache = usageForCache;
  }

  shell.dictWords = Array.isArray(d?.recognition_words)
    ? [...d!.recognition_words!]
    : [];
  shell.dictActiveWords = Array.isArray(d?.free_active_words)
    ? [...d!.free_active_words!]
    : [];
  shell.dictPhraseReplacements =
    d?.phrase_replacements &&
    typeof d.phrase_replacements === "object" &&
    d.phrase_replacements !== null
      ? { ...d.phrase_replacements }
      : {};
  shell.dictActiveWords = [...shell.dictWords];
  shell.historyEntries = Array.isArray(h) ? h : [];
  shell.instructionsDoc =
    ins && typeof ins === "object" ? ins : { global: [] };
  if (!Array.isArray(shell.instructionsDoc.global)) shell.instructionsDoc.global = [];
}

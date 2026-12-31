import type { Settings, UsageStatsPayload } from "./shell_types";

/** General の UI 言語 & Multilingual hub の出力言語（同じ ISO 639-1 集合） */
export const UI_LANGUAGE_CODES = [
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
export type UiLanguageCode = (typeof UI_LANGUAGE_CODES)[number];

export const UI_LANGUAGE_NAME: Record<string, string> = {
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

export const MULTILINGUAL_REGISTER_KEYS = [
  ["neutral", "settingsRegisterNeutral"],
  ["casual", "settingsRegisterCasual"],
  ["academic", "settingsRegisterAcademic"],
  ["bullets", "settingsRegisterBullets"],
] as const;

export type MultilingualRegisterId = (typeof MULTILINGUAL_REGISTER_KEYS)[number][0];

export const LEGACY_MULTILINGUAL_REGISTER: Partial<
  Record<string, MultilingualRegisterId>
> = {
  formal_email: "neutral",
  brief_slack: "casual",
};

export const ROUTE_SETTINGS_GENERAL = "settings_general";
export const ROUTE_SETTINGS_MULTILINGUAL = "settings_multilingual";
export const ROUTE_SETTINGS_SPECIAL = "settings_special_commands";
export const ROUTE_SETTINGS_CUSTOM = "settings_custom_instructions";
export const ROUTE_SETTINGS_UPDATES = "settings_updates";

/**
 * 未サインイン時にサイドメニューを無効化するルート。
 * もともと Dictionary / History のみ；それに加え General・Updates 以外の設定系を同じ扱いにする。
 * （＝未サインインで開けるのは General・Updates のみ。）
 */
export const SHELL_NAV_REQUIRES_SIGNIN: readonly string[] = [
  ROUTE_SETTINGS_MULTILINGUAL,
  ROUTE_SETTINGS_SPECIAL,
  ROUTE_SETTINGS_CUSTOM,
  "dictionary",
  "history",
];

export const SHELL_KNOWN_ROUTES = new Set<string>([
  ROUTE_SETTINGS_GENERAL,
  ROUTE_SETTINGS_MULTILINGUAL,
  ROUTE_SETTINGS_SPECIAL,
  ROUTE_SETTINGS_CUSTOM,
  "dictionary",
  "history",
  ROUTE_SETTINGS_UPDATES,
]);

/** usage_stats を先読みする # ハッシュ（一般設定・ハブ等） */
export const ROUTES_WITH_USAGE_PREFETCH = new Set<string>([
  ROUTE_SETTINGS_GENERAL,
  ROUTE_SETTINGS_MULTILINGUAL,
  ROUTE_SETTINGS_SPECIAL,
  ROUTE_SETTINGS_CUSTOM,
  ROUTE_SETTINGS_UPDATES,
]);

export function shouldPrefetchUsageStats(route: string): boolean {
  return ROUTES_WITH_USAGE_PREFETCH.has(route);
}

export type InstructionsDoc = {
  global?: { title?: string; instruction?: string }[];
};

export type AccountCache = {
  session_token?: string;
  user?: Record<string, unknown>;
} | null;

export type UpdateInstallPhase =
  | "idle"
  | "checking"
  | "preparing"
  | "downloading"
  | "verifying"
  | "restarting"
  | "launching"
  | "error"
  | "completed";

export type UpdateInstallUi = {
  running: boolean;
  phase: UpdateInstallPhase;
  label: string;
  /** 0–100。null は不定進捗（アニメーション） */
  progressPct: number | null;
  error: string;
  opId: string;
};

export function idleUpdateInstallUi(): UpdateInstallUi {
  return {
    running: false,
    phase: "idle",
    label: "",
    progressPct: null,
    error: "",
    opId: "",
  };
}

/** シェル UI の共有可変状態（ページモジュールから参照） */
export const shell = {
  hotkeyCaptureListener: null as ((e: KeyboardEvent) => void) | null,
  hotkeyKeyupListener: null as ((e: KeyboardEvent) => void) | null,
  settingsCache: {} as Settings,
  dictWords: [] as string[],
  /** 任意: 誤転写→正表記（エンジン側で使用。UI 未実装時は {} のまま保持） */
  dictPhraseReplacements: {} as Record<string, string>,
  /** 辞書同期用（recognition_words と揃える） */
  dictActiveWords: [] as string[],
  /** session + user present (same rule as account UI "signed in") */
  accountSignedIn: false,
  /** loadAll で取得した account（タブ切替時の同期 UI 反映用） */
  accountCache: null as AccountCache,
  historyEntries: [] as unknown[],
  instructionsDoc: {} as InstructionsDoc,
  usageStatsCache: null as UsageStatsPayload | null,
  accountSessionSyncPromise: null as Promise<boolean> | null,
  accountSessionSyncFinishedAt: 0,
  /** Upgrade 後、ブラウザからアプリに戻ったら Settings を開き直す */
  checkoutReturnPending: false,
  checkoutBlurredSinceOpen: false,
  contentRoot: null as unknown as HTMLElement,
  /** 設定の再描画や data-changed でもアップデート進捗を残す */
  updateInstallUi: idleUpdateInstallUi(),
};

export type Settings = Record<string, unknown>;

/** 設定画面の転写クォータ表示用（loadAll でプリフェッチして遅延を防ぐ） */
export type UsageStatsPayload = {
  plan?: string;
  unlimited?: boolean;
  words_used?: number;
  words_limit?: number;
  chars_used?: number;
  chars_limit?: number;
  period_start?: string | null;
  period_end?: string | null;
};

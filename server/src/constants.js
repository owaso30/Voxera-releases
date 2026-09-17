/** ワーカー共有定数。運用上書きは wrangler [vars] / ダッシュボードの同名 env（GLOBAL_*_RPM 等）。 */

export const GROQ_UPSTREAM = 'https://api.groq.com';
export const OPENAI_UPSTREAM = 'https://api.openai.com';

export const PATH_TRANSCRIPTION = '/openai/v1/audio/transcriptions';
export const PATH_CHAT = '/openai/v1/chat/completions';
export const PATH_PIPELINE = '/v1/pipeline/transcribe';

/** Polar: subscription 系以外は Webhook で 202 を返して無視する */
export const POLAR_SUBSCRIPTION_EVENT_TYPES = new Set([
  'subscription.created',
  'subscription.active',
  'subscription.updated',
  'subscription.canceled',
  'subscription.uncanceled',
  'subscription.revoked',
  'subscription.past_due',
]);

export const POLAR_API_ORIGIN = 'https://api.polar.sh';

export const PATH_AUTH_SESSION = '/auth/session';
export const PATH_AUTH_GOOGLE_START = '/auth/google/start';
export const PATH_AUTH_GOOGLE_EXCHANGE = '/auth/google/exchange';
/** LP 等: Google 認可後に Polar チェックアウトへ 302 するブラウザ用コールバック（GET） */
export const PATH_AUTH_GOOGLE_WEB_CALLBACK = '/auth/google/web-callback';
export const PATH_AUTH_MICROSOFT_START = '/auth/microsoft/start';
export const PATH_AUTH_MICROSOFT_EXCHANGE = '/auth/microsoft/exchange';
export const PATH_AUTH_MICROSOFT_WEB_CALLBACK = '/auth/microsoft/web-callback';
export const PATH_BILLING_POLAR_WEBHOOK = '/billing/polar/webhook';
export const PATH_BILLING_POLAR_PORTAL_SESSION = '/billing/polar/portal-session';
/** デスクトップ Upgrade: Checkout Session API（email 固定・LP へ return/success） */
export const PATH_BILLING_POLAR_CHECKOUT_SESSION = '/billing/polar/checkout-session';
export const PATH_SYNC_SETTINGS = '/sync/settings';
export const PATH_SYNC_DICTIONARY = '/sync/dictionary';
export const PATH_SYNC_HISTORY = '/sync/history';
export const PATH_SYNC_CUSTOM_INSTRUCTIONS = '/sync/custom_instructions';
export const PATH_SYNC_USAGE = '/sync/usage';

/** 管理用: D1 api_usage_monthly の一覧（secret VOXERA_OPS_API_KEY） */
export const PATH_OPS_USAGE = '/ops/usage';

export const ALLOWED_PATHS = new Set([PATH_TRANSCRIPTION, PATH_CHAT, PATH_PIPELINE]);

export const CORS_HEADERS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, PATCH, OPTIONS',
  'Access-Control-Allow-Headers':
    'Content-Type, Authorization, X-Voxera-Skip-Pipeline-Proofread',
};

/** user_history 最大件数（超過は古い順に削除） */
export const MAX_HISTORY_ENTRIES = 200;

/** Pro: ユーザー単位 分間リクエスト上限（IP 上限と併用） */
export const PRO_RATE_LIMIT = 60;
export const FREE_RATE_LIMIT = 15;
/** Pro: IP 単位 分間上限（NAT 共有） */
export const PRO_IP_RATE_LIMIT = 300;

/** グローバル（全ユーザー合算）分あたり上限。環境変数 GLOBAL_GROQ_RPM / GLOBAL_OPENAI_RPM で上書き可。0 以下で無効 */
export const GLOBAL_GROQ_RPM_DEFAULT = 2000;
export const GLOBAL_OPENAI_RPM_DEFAULT = 1600;

/** KV 障害時 fail-open（RATE_LIMIT_KV_FAIL_OPEN で上書き） */
export const RATE_LIMIT_KV_FAIL_OPEN_DEFAULT = 'true';

/** プロキシ受信ボディ上限 */
export const MAX_AUDIO_BODY_BYTES = 26 * 1024 * 1024;
export const MAX_CHAT_BODY_BYTES = 512 * 1024;

/** Upstream リトライ（429/502/503）。Groq 上限が厳しいため試行回数と最大待ちをやや寛容に */
export const UPSTREAM_MAX_ATTEMPTS = 5;
export const UPSTREAM_BASE_DELAY_MS = 500;
export const UPSTREAM_MAX_DELAY_MS = 8000;
export const UPSTREAM_TIMEOUT_MS = 90_000;

/** Bearer 最大長 */
export const MAX_AUTH_TOKEN_CHARS = 2048;

/** 429 Discord アラート閾値 */
export const ALERT_429_THRESHOLD_DEFAULT = 20;
export const ALERT_429_WINDOW_MINUTES_DEFAULT = 5;
export const ALERT_WEBHOOK_COOLDOWN_SECONDS_DEFAULT = 3600;

/** パイプライン校正（core/proofreader.py _PROOFREAD_SYSTEM_MSG と同一） */
export const PROOFREAD_SYSTEM_MSG =
  '転写の誤字・句読点・漢字のみ整える。語順と内容は不変。' +
  '英固有名は維持、無理なカナ化禁止。追記・要約・比較・百科・Q&A的説明は禁止。本文のみ。';

/** 非日本語校正（proofreader.py _PROOFREAD_SYSTEM_MSG_NON_JA と同一） */
export const PROOFREAD_SYSTEM_MSG_NON_JA =
  'Transcript: spelling/punctuation only, same language. ' +
  'No additions, summaries, or answers. Body only.';

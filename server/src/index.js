/**
 * Voxera API Proxy — Cloudflare Worker
 *
 * 全ユーザーのリクエストをアプリトークンまたはアカウントセッションで認証し、
 * 転写 (Groq) / LLM (OpenAI) / パイプライン (転写+校正) を中継するリバースプロキシ。
 *
 * ファイル構成:
 *   ./constants.js … パス・CORS・レート上限など
 *   本ファイル … fetch handler → プロキシ / アカウント・同期 / Polar / D1・KV ヘルパ
 *
 * 認証:
 *   - Free: Authorization: Bearer <APP_TOKEN>
 *   - ログイン: Authorization: Bearer <session_token>
 *
 * Secrets（抜粋）:
 *   GROQ_API_KEY または GROQ_API_KEYS（複数、空白・カンマ区切り）, OPENAI_API_KEY / OPENAI_API_KEYS
 *   APP_TOKEN, LICENSE_CACHE
 *   UPSTASH_REDIS_REST_URL / UPSTASH_REDIS_REST_TOKEN（任意・両方揃ったとき Free/Pro/IP/グローバル RPM を KV ではなく Redis でカウント）
 *   POLAR_WEBHOOK_SECRET, POLAR_ORGANIZATION_ACCESS_TOKEN（Polar ダッシュボードで必要スコープを付与）, POLAR_ORG_SLUG / POLAR_CUSTOMER_PORTAL_URL
 * 数値・KV fail-open の既定は constants.js。上書きのみ wrangler [vars] 等
 * 429 / 月次利用閾値: DISCORD_ALERT_WEBHOOK_URL（Discord Incoming Webhook）
 * 管理: VOXERA_OPS_API_KEY（設定時のみ GET /ops/usage で D1 利用量 HTML / JSON）
 */

import {
  ALLOWED_PATHS,
  CORS_HEADERS,
  FREE_RATE_LIMIT,
  GLOBAL_GROQ_RPM_DEFAULT,
  GLOBAL_OPENAI_RPM_DEFAULT,
  GROQ_UPSTREAM,
  MAX_AUDIO_BODY_BYTES,
  MAX_AUTH_TOKEN_CHARS,
  MAX_CHAT_BODY_BYTES,
  MAX_HISTORY_ENTRIES,
  OPENAI_UPSTREAM,
  PATH_AUTH_GOOGLE_EXCHANGE,
  PATH_AUTH_GOOGLE_START,
  PATH_AUTH_GOOGLE_WEB_CALLBACK,
  PATH_AUTH_MICROSOFT_EXCHANGE,
  PATH_AUTH_MICROSOFT_START,
  PATH_AUTH_MICROSOFT_WEB_CALLBACK,
  PATH_AUTH_SESSION,
  PATH_BILLING_POLAR_PORTAL_SESSION,
  PATH_BILLING_POLAR_CHECKOUT_SESSION,
  PATH_BILLING_POLAR_WEBHOOK,
  PATH_CHAT,
  PATH_OPS_USAGE,
  PATH_PIPELINE,
  PATH_SYNC_DICTIONARY,
  PATH_SYNC_HISTORY,
  PATH_SYNC_SETTINGS,
  PATH_SYNC_CUSTOM_INSTRUCTIONS,
  PATH_SYNC_USAGE,
  PATH_TRANSCRIPTION,
  POLAR_API_ORIGIN,
  POLAR_SUBSCRIPTION_EVENT_TYPES,
  PROOFREAD_SYSTEM_MSG,
  PROOFREAD_SYSTEM_MSG_NON_JA,
  PRO_RATE_LIMIT,
  PRO_IP_RATE_LIMIT,
  RATE_LIMIT_KV_FAIL_OPEN_DEFAULT,
  UPSTREAM_BASE_DELAY_MS,
  UPSTREAM_MAX_ATTEMPTS,
  UPSTREAM_MAX_DELAY_MS,
  UPSTREAM_TIMEOUT_MS,
  ALERT_429_THRESHOLD_DEFAULT,
  ALERT_429_WINDOW_MINUTES_DEFAULT,
  ALERT_WEBHOOK_COOLDOWN_SECONDS_DEFAULT,
} from './constants.js';

import {
  microsoftClaimsToUserFields,
  verifyMicrosoftIdToken,
} from './microsoft_oidc.js';

import {
  currentUsageMonth,
  estimateGroqAudioSecondsFromContentLength,
  getApiUsageForBillingKey,
  listApiUsageMonthlyForMonth,
  normalizeUsageMonthParam,
  runUsageMonthlyAlerts,
  scheduleUsageRecord,
  summarizeApiUsageMonthlyForMonth,
  isUpstashRateLimitConfigured,
  upstashRateAllow,
} from './usage.js';

import { hasOpsAlertChannel, postOpsAlert } from './alerts.js';

// ---------------------------------------------------------------------------
// Worker エントリーポイント
// ---------------------------------------------------------------------------

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(runUsageMonthlyAlerts(env));
  },

  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    // CORS preflight
    if (request.method === 'OPTIONS') {
      // Preflight for both proxy API and app API
      if (
        url.pathname === PATH_AUTH_GOOGLE_START ||
        url.pathname === PATH_AUTH_GOOGLE_WEB_CALLBACK ||
        url.pathname === PATH_AUTH_GOOGLE_EXCHANGE ||
        url.pathname === PATH_AUTH_MICROSOFT_START ||
        url.pathname === PATH_AUTH_MICROSOFT_WEB_CALLBACK ||
        url.pathname === PATH_AUTH_MICROSOFT_EXCHANGE ||
        url.pathname === PATH_BILLING_POLAR_WEBHOOK ||
        url.pathname === PATH_BILLING_POLAR_PORTAL_SESSION ||
        url.pathname === PATH_BILLING_POLAR_CHECKOUT_SESSION ||
        url.pathname === PATH_AUTH_SESSION ||
        url.pathname === PATH_SYNC_SETTINGS ||
        url.pathname === PATH_SYNC_DICTIONARY ||
        url.pathname === PATH_SYNC_HISTORY ||
        url.pathname === PATH_SYNC_CUSTOM_INSTRUCTIONS ||
        url.pathname === PATH_SYNC_USAGE ||
        ALLOWED_PATHS.has(url.pathname)
      ) {
        return new Response(null, { status: 204, headers: CORS_HEADERS });
      }
      return json(404, { error: 'Not found' });
    }

    // ヘルスチェック
    if (url.pathname === '/health') {
      return json(200, { status: 'ok', timestamp: Date.now() });
    }

    if (url.pathname === PATH_OPS_USAGE && request.method === 'GET') {
      return handleOpsUsageDashboard(request, env, url);
    }

    // ------------------------------
    // アカウント認証 / 同期 API
    // ------------------------------
    if (url.pathname === PATH_BILLING_POLAR_WEBHOOK && request.method === 'POST') {
      return handlePolarWebhook(request, env);
    }

    if (url.pathname === PATH_BILLING_POLAR_PORTAL_SESSION && request.method === 'GET') {
      return handlePolarPortalSession(request, env);
    }

    if (url.pathname === PATH_BILLING_POLAR_CHECKOUT_SESSION && request.method === 'GET') {
      return handlePolarCheckoutSession(request, env);
    }

    if (url.pathname === PATH_AUTH_GOOGLE_START && request.method === 'GET') {
      return startGoogleAuth(request, env);
    }

    if (url.pathname === PATH_AUTH_GOOGLE_WEB_CALLBACK && request.method === 'GET') {
      return handleGoogleWebCallback(request, env);
    }

    if (url.pathname === PATH_AUTH_GOOGLE_EXCHANGE && request.method === 'POST') {
      return exchangeGoogleCodeForSession(request, env);
    }

    if (url.pathname === PATH_AUTH_MICROSOFT_START && request.method === 'GET') {
      return startMicrosoftAuth(request, env);
    }

    if (url.pathname === PATH_AUTH_MICROSOFT_WEB_CALLBACK && request.method === 'GET') {
      return handleMicrosoftWebCallback(request, env);
    }

    if (url.pathname === PATH_AUTH_MICROSOFT_EXCHANGE && request.method === 'POST') {
      return exchangeMicrosoftCodeForSession(request, env);
    }

    if (url.pathname === PATH_AUTH_SESSION && request.method === 'GET') {
      const userId = await authenticateSession(request, env);
      if (!userId) return json(401, { error: 'Invalid or expired session' });
      const user = await getUserById(env, userId);
      if (!user) return json(404, { error: 'User not found' });
      const usageRow = await getApiUsageForBillingKey(env, userId);
      const api_usage_this_month = usageRow
        ? {
            month: usageRow.month,
            openai_tokens: usageRow.openai_tokens,
            openai_requests: usageRow.openai_requests,
            groq_audio_seconds_est: usageRow.groq_audio_seconds_est,
            groq_requests: usageRow.groq_requests,
            updated_at: usageRow.updated_at,
          }
        : null;
      return json(200, {
        user: {
          id: user.id,
          email: user.email,
          plan_type: user.plan_type,
          subscription_status: user.subscription_status,
          subscription_variant_id: user.subscription_variant_id,
          subscription_renews_at: user.subscription_renews_at,
          subscription_ends_at: user.subscription_ends_at,
          customer_portal_url: user.customer_portal_url,
          last_billing_event: user.last_billing_event,
          created_at: user.created_at || null,
          usage_quota_day_of_month: user.usage_quota_day_of_month ?? null,
        },
        api_usage_this_month,
      });
    }

    if (url.pathname === PATH_SYNC_SETTINGS) {
      const userId = await authenticateSession(request, env);
      if (!userId) return json(401, { error: 'Invalid or expired session' });
      if (request.method === 'GET') {
        return getUserSettings(userId, env);
      }
      if (request.method === 'PATCH') {
        return updateUserSettings(userId, request, env);
      }
      return json(405, { error: 'Method not allowed' });
    }

    if (url.pathname === PATH_SYNC_DICTIONARY) {
      const userId = await authenticateSession(request, env);
      if (!userId) return json(401, { error: 'Invalid or expired session' });
      if (request.method === 'GET') return getUserDictionary(userId, env);
      if (request.method === 'PATCH') return updateUserDictionary(userId, request, env);
      return json(405, { error: 'Method not allowed' });
    }

    if (url.pathname === PATH_SYNC_HISTORY) {
      const userId = await authenticateSession(request, env);
      if (!userId) return json(401, { error: 'Invalid or expired session' });
      if (request.method === 'GET') return getUserHistory(userId, env);
      if (request.method === 'PATCH') return updateUserHistory(userId, request, env);
      return json(405, { error: 'Method not allowed' });
    }

    if (url.pathname === PATH_SYNC_CUSTOM_INSTRUCTIONS) {
      const userId = await authenticateSession(request, env);
      if (!userId) return json(401, { error: 'Invalid or expired session' });
      if (request.method === 'GET') return getUserCustomInstructions(userId, env);
      if (request.method === 'PATCH') return updateUserCustomInstructions(userId, request, env);
      return json(405, { error: 'Method not allowed' });
    }

    if (url.pathname === PATH_SYNC_USAGE) {
      const userId = await authenticateSession(request, env);
      if (!userId) return json(401, { error: 'Invalid or expired session' });
      if (request.method === 'GET') return getUserUsage(userId, env);
      if (request.method === 'PATCH') return updateUserUsage(userId, request, env);
      return json(405, { error: 'Method not allowed' });
    }

    // ------------------------------
    // 既存のプロキシ API
    // ------------------------------

    if (request.method !== 'POST') {
      return json(405, { error: 'Method not allowed' });
    }
    if (!ALLOWED_PATHS.has(url.pathname)) {
      return json(404, { error: 'Not found' });
    }

    const earlyCl = request.headers.get('Content-Length');
    if (earlyCl) {
      const n = parseInt(earlyCl, 10);
      if (!Number.isFinite(n) || n < 0) {
        return json(400, { error: 'Invalid Content-Length' });
      }
      const maxEarly =
        url.pathname === PATH_CHAT ? MAX_CHAT_BODY_BYTES : MAX_AUDIO_BODY_BYTES;
      if (n > maxEarly) {
        return json(413, { error: 'Payload too large' }, { RetryAfter: '60' });
      }
    }

    const auth = request.headers.get('Authorization');
    if (!auth || !auth.startsWith('Bearer ')) {
      return json(401, { error: 'Missing authorization' });
    }
    const token = auth.slice(7).trim();
    if (token.length > MAX_AUTH_TOKEN_CHARS) {
      return json(400, { error: 'Invalid authorization' });
    }
    const ip = request.headers.get('CF-Connecting-IP') || 'unknown';
    const appToken = (env.APP_TOKEN || '').trim();

    const clParsed = earlyCl ? parseInt(earlyCl, 10) : 0;
    const clSafe = Number.isFinite(clParsed) && clParsed >= 0 ? clParsed : 0;

    const guard = validateProxyContentType(url.pathname, request.headers.get('Content-Type') || '');
    if (!guard.ok) {
      return json(guard.status, { error: guard.error });
    }

    const pathUsesGroqUpstream =
      url.pathname === PATH_PIPELINE || url.pathname === PATH_TRANSCRIPTION;
    const pathIsChat = url.pathname === PATH_CHAT;

    let rateSeed;
    let billingKey;
    if (token === appToken) {
      const [freeOk, globalGroqOk, globalOpenaiOk] = await Promise.all([
        checkFreeRateLimit(ip, env),
        pathUsesGroqUpstream ? checkGlobalGroqRate(env) : Promise.resolve(true),
        pathIsChat ? checkGlobalOpenaiRate(env) : Promise.resolve(true),
      ]);
      if (!freeOk) {
        return json(429, { error: 'Rate limit exceeded. Please wait.' }, { RetryAfter: '60' });
      }
      if (!globalGroqOk) {
        schedule429Alert(env, ctx, 'global_groq');
        return json(429, { error: 'Server busy. Please try again shortly.' }, { RetryAfter: '30' });
      }
      if (!globalOpenaiOk) {
        schedule429Alert(env, ctx, 'global_openai');
        return json(429, { error: 'Server busy. Please try again shortly.' }, { RetryAfter: '30' });
      }
      rateSeed = `free:${ip}`;
      billingKey = `free:${ip}`;
    } else {
      const userId = await authenticateSessionToken(token, env);
      if (!userId) return json(401, { error: 'Invalid or expired session' });
      const [ipOk, userOk, globalGroqOk, globalOpenaiOk] = await Promise.all([
        checkProIpRateLimit(ip, env),
        checkProRateLimit(userId, env),
        pathUsesGroqUpstream ? checkGlobalGroqRate(env) : Promise.resolve(true),
        pathIsChat ? checkGlobalOpenaiRate(env) : Promise.resolve(true),
      ]);
      if (!ipOk || !userOk) {
        return json(429, { error: 'Rate limit exceeded. Please wait.' }, { RetryAfter: '60' });
      }
      if (!globalGroqOk) {
        schedule429Alert(env, ctx, 'global_groq');
        return json(429, { error: 'Server busy. Please try again shortly.' }, { RetryAfter: '30' });
      }
      if (!globalOpenaiOk) {
        schedule429Alert(env, ctx, 'global_openai');
        return json(429, { error: 'Server busy. Please try again shortly.' }, { RetryAfter: '30' });
      }
      rateSeed = `pro:${userId}`;
      billingKey = userId;
    }

    const groqKeys = parseApiKeyList(env, 'GROQ_API_KEYS', 'GROQ_API_KEY');
    const openaiKeys = parseApiKeyList(env, 'OPENAI_API_KEYS', 'OPENAI_API_KEY');

    if (pathUsesGroqUpstream) {
      if (groqKeys.length === 0) {
        return json(503, { error: 'Transcription service is not configured' });
      }
    }
    if (pathIsChat) {
      if (openaiKeys.length === 0) {
        return json(503, { error: 'Chat service is not configured' });
      }
    }

    if (url.pathname === PATH_PIPELINE) {
      if (openaiKeys.length === 0) {
        return json(503, { error: 'Proofreading service is not configured' });
      }
      return handlePipeline(request, env, groqKeys, openaiKeys, rateSeed, ctx, {
        billingKey,
        contentLength: clSafe,
      });
    }
    if (url.pathname === PATH_CHAT) {
      return proxyUpstream(request, url, env, OPENAI_UPSTREAM, openaiKeys, rateSeed, ctx);
    }
    return proxyUpstream(request, url, env, GROQ_UPSTREAM, groqKeys, rateSeed, ctx);
  },
};

// ---------------------------------------------------------------------------
// パイプライン: Groq 転写 → OpenAI 校正 を Worker 内で直結
// ---------------------------------------------------------------------------

function parseApiKeyList(env, multiBinding, singleBinding) {
  const raw = env[multiBinding];
  const keys = [];
  if (raw != null && String(raw).trim()) {
    for (const part of String(raw).split(/[\s,]+/)) {
      const t = part.trim();
      if (t) keys.push(t);
    }
  }
  const single = (env[singleBinding] || '').trim();
  if (keys.length === 0 && single) keys.push(single);
  return keys;
}

function pickKeyIndex(seed, n) {
  if (n <= 1) return 0;
  let h = 0;
  const s = String(seed);
  for (let i = 0; i < s.length; i++) {
    h = (Math.imul(31, h) + s.charCodeAt(i)) | 0;
  }
  return Math.abs(h) % n;
}

function parseEnvInt(val, defaultVal) {
  const n = parseInt(String(val ?? '').trim(), 10);
  return Number.isFinite(n) ? n : defaultVal;
}

function isKvRateFailOpen(env) {
  const v = String(env.RATE_LIMIT_KV_FAIL_OPEN ?? RATE_LIMIT_KV_FAIL_OPEN_DEFAULT).toLowerCase();
  return v !== 'false' && v !== '0' && v !== 'no';
}

function validateProxyContentType(pathname, contentType) {
  const ct = (contentType || '').toLowerCase();
  if (pathname === PATH_CHAT) {
    if (!ct.includes('application/json')) {
      return { ok: false, status: 415, error: 'Content-Type must be application/json' };
    }
    return { ok: true };
  }
  if (pathname === PATH_TRANSCRIPTION || pathname === PATH_PIPELINE) {
    if (!ct.includes('multipart/form-data')) {
      return { ok: false, status: 415, error: 'Content-Type must be multipart/form-data' };
    }
    return { ok: true };
  }
  return { ok: true };
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function upstreamRetryDelay(attempt) {
  return Math.min(
    UPSTREAM_BASE_DELAY_MS * 2 ** attempt + Math.floor(Math.random() * 250),
    UPSTREAM_MAX_DELAY_MS,
  );
}

function isUpstreamRetriableStatus(status) {
  return status === 429 || status === 502 || status === 503;
}

function mergeCorsHeaders(resp) {
  const respHeaders = new Headers(resp.headers);
  for (const [k, v] of Object.entries(CORS_HEADERS)) respHeaders.set(k, v);
  return respHeaders;
}

// ---------------------------------------------------------------------------
// 429 集計 → Discord（上流・グローバル上限のみ）
// ---------------------------------------------------------------------------

function has429AlertConfigured(env) {
  return hasOpsAlertChannel(env);
}

function schedule429Alert(env, ctx, tag) {
  if (!has429AlertConfigured(env)) return;
  const run = () => recordAndMaybeFire429Alert(env, tag);
  if (ctx && typeof ctx.waitUntil === 'function') {
    ctx.waitUntil(run());
  } else {
    run();
  }
}

async function dispatch429Alerts(env, payload) {
  await postOpsAlert(env, payload.text, {
    alert: 'http_429_threshold',
    latest_tag: payload.latest_tag,
    count_in_window: payload.count_in_window,
    window_minutes: payload.window_minutes,
    threshold: payload.threshold,
    ts: payload.ts,
  });
}

async function recordAndMaybeFire429Alert(env, latestTag) {
  const windowMin = Math.max(
    1,
    parseEnvInt(env.ALERT_429_WINDOW_MINUTES, ALERT_429_WINDOW_MINUTES_DEFAULT),
  );
  const threshold = Math.max(
    1,
    parseEnvInt(env.ALERT_429_THRESHOLD, ALERT_429_THRESHOLD_DEFAULT),
  );
  const cooldownSec = Math.max(
    60,
    parseEnvInt(env.ALERT_WEBHOOK_COOLDOWN_SECONDS, ALERT_WEBHOOK_COOLDOWN_SECONDS_DEFAULT),
  );

  const period = Math.floor(Date.now() / (windowMin * 60_000));
  const countKey = `ops:429:win:${period}`;
  const cooldownKey = 'ops:429:notify_sent';

  let n = 1;
  try {
    const cur = parseInt((await env.LICENSE_CACHE.get(countKey)) || '0', 10);
    n = cur + 1;
    await env.LICENSE_CACHE.put(countKey, String(n), {
      expirationTtl: Math.max(120, windowMin * 60 * 2),
    });
  } catch {
    return;
  }

  if (n < threshold) return;

  try {
    const cooling = await env.LICENSE_CACHE.get(cooldownKey);
    if (cooling) return;
    await env.LICENSE_CACHE.put(cooldownKey, '1', { expirationTtl: cooldownSec });
  } catch {
    /* 通知のみ試行 */
  }

  const ts = new Date().toISOString();
  const text = `HTTP 429 が ${n} 回 / ${windowMin} 分（閾値 ${threshold}）。最新区分: ${latestTag}`;
  await dispatch429Alerts(env, {
    text,
    latest_tag: latestTag,
    count_in_window: n,
    window_minutes: windowMin,
    threshold,
    ts,
  });
}

/**
 * 上流へ POST。429/502/503 時はバックオフ＋任意で別 API キーに切替。
 * 各試行で request.clone() によりボディを再送可能にする。
 */
async function fetchUpstreamPostWithRetry(fullUrl, request, apiKeys, seed, buildHeaders, env, ctx, providerTag) {
  if (apiKeys.length === 0) {
    return json(503, { error: 'Upstream is not configured' });
  }
  let keyIdx = pickKeyIndex(seed, apiKeys.length);
  let lastResp = null;

  for (let attempt = 0; attempt < UPSTREAM_MAX_ATTEMPTS; attempt++) {
    const apiKey = apiKeys[keyIdx];
    const headers = buildHeaders(apiKey);
    let resp;
    try {
      resp = await fetch(fullUrl, {
        method: 'POST',
        headers,
        body: request.clone().body,
        signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
      });
    } catch {
      lastResp = null;
      if (attempt < UPSTREAM_MAX_ATTEMPTS - 1) {
        await sleep(upstreamRetryDelay(attempt));
        if (apiKeys.length > 1) keyIdx = (keyIdx + 1) % apiKeys.length;
        continue;
      }
      return json(502, { error: 'Upstream request failed' });
    }

    lastResp = resp;
    if (isUpstreamRetriableStatus(resp.status) && attempt < UPSTREAM_MAX_ATTEMPTS - 1) {
      await sleep(upstreamRetryDelay(attempt));
      if (resp.status === 429 && apiKeys.length > 1) {
        keyIdx = (keyIdx + 1) % apiKeys.length;
      }
      continue;
    }

    if (resp.status === 429 && providerTag) {
      schedule429Alert(env, ctx, providerTag);
    }
    const outHeaders = mergeCorsHeaders(resp);
    const ra = resp.headers.get('Retry-After');
    if (ra) outHeaders.set('Retry-After', ra);
    return new Response(resp.body, { status: resp.status, headers: outHeaders });
  }

  if (lastResp) {
    if (lastResp.status === 429 && providerTag) {
      schedule429Alert(env, ctx, providerTag);
    }
    const outHeaders = mergeCorsHeaders(lastResp);
    const ra = lastResp.headers.get('Retry-After');
    if (ra) outHeaders.set('Retry-After', ra);
    return new Response(lastResp.body, { status: lastResp.status, headers: outHeaders });
  }
  return json(502, { error: 'Upstream request failed' });
}

async function fetchOpenAiJsonWithRetry(url, apiKeys, seed, jsonBody, env, ctx) {
  if (apiKeys.length === 0) {
    return { ok: false, response: null };
  }
  let keyIdx = pickKeyIndex(`${seed}:openai`, apiKeys.length);

  for (let attempt = 0; attempt < UPSTREAM_MAX_ATTEMPTS; attempt++) {
    const apiKey = apiKeys[keyIdx];
    let resp;
    try {
      resp = await fetch(url, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${apiKey}`,
          'Content-Type': 'application/json',
        },
        body: jsonBody,
        signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
      });
    } catch {
      if (attempt < UPSTREAM_MAX_ATTEMPTS - 1) {
        await sleep(upstreamRetryDelay(attempt));
        if (apiKeys.length > 1) keyIdx = (keyIdx + 1) % apiKeys.length;
        continue;
      }
      return { ok: false, response: null };
    }

    if (isUpstreamRetriableStatus(resp.status) && attempt < UPSTREAM_MAX_ATTEMPTS - 1) {
      await sleep(upstreamRetryDelay(attempt));
      if (resp.status === 429 && apiKeys.length > 1) {
        keyIdx = (keyIdx + 1) % apiKeys.length;
      }
      continue;
    }

    if (resp.status === 429) {
      schedule429Alert(env, ctx, 'upstream_openai');
    }
    return { ok: true, response: resp };
  }
  return { ok: false, response: null };
}

/**
 * 1 リクエストで転写 + 校正を完結させ、クライアント⇔Worker の往復を削減する。
 * 校正: 転写が 15 文字超で、スキップヘッダが無いとき。日本語っぽい本文は和文用プロンプト、それ以外は多言語用。
 * OpenAI Predicted Outputs で推論を高速化する。
 */
function truthyHeader(v) {
  const s = String(v ?? '').trim().toLowerCase();
  return s === '1' || s === 'true' || s === 'yes';
}

async function handlePipeline(request, env, groqKeys, openaiKeys, rateSeed, ctx, opts) {
  const billingKey = opts && opts.billingKey ? String(opts.billingKey) : '';
  const contentLength = opts && Number.isFinite(opts.contentLength) ? opts.contentLength : 0;
  const skipServerProofread = truthyHeader(request.headers.get('X-Voxera-Skip-Pipeline-Proofread'));
  const ct = request.headers.get('Content-Type');
  const groqUrl = `${GROQ_UPSTREAM}/openai/v1/audio/transcriptions`;

  let whisperLang = '';
  try {
    const fd = await request.clone().formData();
    whisperLang = String(fd.get('language') ?? '')
      .trim()
      .toLowerCase();
  } catch {
    whisperLang = '';
  }

  const groqResp = await fetchUpstreamPostWithRetry(
    groqUrl,
    request,
    groqKeys,
    `${rateSeed}:groq`,
    (apiKey) => {
      const h = new Headers();
      h.set('Authorization', `Bearer ${apiKey}`);
      if (ct) h.set('Content-Type', ct);
      return h;
    },
    env,
    ctx,
    'upstream_groq',
  );

  if (!groqResp.ok) {
    return groqResp;
  }

  let rawText;
  let groqData;
  try {
    groqData = await groqResp.json();
    rawText = groqData.text || '';
  } catch {
    return json(502, { error: 'Failed to parse transcription response' });
  }

  let groqSec = estimateGroqAudioSecondsFromContentLength(contentLength);
  if (groqData && Array.isArray(groqData.segments) && groqData.segments.length > 0) {
    let maxEnd = 0;
    for (const s of groqData.segments) {
      if (s && typeof s.end === 'number' && s.end > maxEnd) maxEnd = s.end;
    }
    if (maxEnd > 0) groqSec = Math.max(groqSec, maxEnd);
  }
  const groqDelta = { groq_requests: 1, groq_seconds_est: groqSec };

  const trimmed = rawText.trim();
  if (skipServerProofread || trimmed.length <= 15) {
    scheduleUsageRecord(env, ctx, billingKey, groqDelta);
    return json(200, { text: rawText, proofread_text: null });
  }

  if (!(await checkGlobalOpenaiRate(env))) {
    scheduleUsageRecord(env, ctx, billingKey, groqDelta);
    return json(200, { text: rawText, proofread_text: null });
  }

  const looksJapanese = /[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FAF]/.test(rawText);
  const useJaPrompt = looksJapanese || whisperLang === 'ja';
  const systemMsg = useJaPrompt ? PROOFREAD_SYSTEM_MSG : PROOFREAD_SYSTEM_MSG_NON_JA;
  const userMsg = useJaPrompt ? rawText : `${whisperLang || 'auto'}\n${rawText}`;

  const u = rawText.length;
  const maxTokens = Math.min(Math.max(Math.ceil(u * 1.22) + 72, 96), 480);
  const openaiBody = JSON.stringify({
    model: 'gpt-4o-mini',
    messages: [
      { role: 'system', content: systemMsg },
      { role: 'user', content: userMsg },
    ],
    temperature: 0,
    max_tokens: maxTokens,
    prediction: { type: 'content', content: rawText },
  });

  const oa = await fetchOpenAiJsonWithRetry(
    `${OPENAI_UPSTREAM}/v1/chat/completions`,
    openaiKeys,
    rateSeed,
    openaiBody,
    env,
    ctx,
  );

  if (!oa.ok || !oa.response) {
    scheduleUsageRecord(env, ctx, billingKey, groqDelta);
    return json(200, { text: rawText, proofread_text: null });
  }

  const openaiResp = oa.response;
  if (!openaiResp.ok) {
    scheduleUsageRecord(env, ctx, billingKey, groqDelta);
    return json(200, { text: rawText, proofread_text: null });
  }

  try {
    const openaiData = await openaiResp.json();
    const proofreadText = openaiData.choices?.[0]?.message?.content?.trim() || null;
    const tok =
      openaiData.usage && typeof openaiData.usage.total_tokens === 'number'
        ? openaiData.usage.total_tokens
        : 0;
    scheduleUsageRecord(env, ctx, billingKey, {
      groq_requests: 1,
      groq_seconds_est: groqSec,
      openai_requests: 1,
      openai_tokens: tok,
    });
    return json(200, { text: rawText, proofread_text: proofreadText });
  } catch {
    scheduleUsageRecord(env, ctx, billingKey, groqDelta);
    return json(200, { text: rawText, proofread_text: null });
  }
}

// ---------------------------------------------------------------------------
// 汎用プロキシ
// ---------------------------------------------------------------------------

/** リクエストをそのまま upstream に転送し、レスポンスに CORS ヘッダーを付与する。 */
async function proxyUpstream(request, url, env, upstream, apiKeys, seed, ctx) {
  const path = upstream === OPENAI_UPSTREAM
    ? url.pathname.replace('/openai/v1/', '/v1/')
    : url.pathname;

  const ct = request.headers.get('Content-Type');
  const providerTag = upstream === GROQ_UPSTREAM ? 'upstream_groq' : 'upstream_openai';
  return fetchUpstreamPostWithRetry(
    upstream + path,
    request,
    apiKeys,
    seed,
    (apiKey) => {
      const headers = new Headers();
      headers.set('Authorization', `Bearer ${apiKey}`);
      if (ct) headers.set('Content-Type', ct);
      return headers;
    },
    env,
    ctx,
    providerTag,
  );
}

// ---------------------------------------------------------------------------
// レート制限
// ---------------------------------------------------------------------------

async function checkProRateLimit(userId, env) {
  const minute = Math.floor(Date.now() / 60000);
  if (isUpstashRateLimitConfigured(env)) {
    return upstashRateAllow(env, `vox:pro:${userId}:${minute}`, PRO_RATE_LIMIT, 120);
  }
  return _checkRate(`rate:pro:${userId}`, PRO_RATE_LIMIT, env);
}

async function checkFreeRateLimit(ip, env) {
  const minute = Math.floor(Date.now() / 60000);
  if (isUpstashRateLimitConfigured(env)) {
    return upstashRateAllow(env, `vox:free:${ip}:${minute}`, FREE_RATE_LIMIT, 120);
  }
  return _checkRate(`rate:free:${ip}`, FREE_RATE_LIMIT, env);
}

async function checkProIpRateLimit(ip, env) {
  const minute = Math.floor(Date.now() / 60000);
  if (isUpstashRateLimitConfigured(env)) {
    return upstashRateAllow(env, `vox:proip:${ip}:${minute}`, PRO_IP_RATE_LIMIT, 120);
  }
  return _checkRate(`rate:proip:${ip}`, PRO_IP_RATE_LIMIT, env);
}

async function checkGlobalGroqRate(env) {
  const limit = parseEnvInt(env.GLOBAL_GROQ_RPM, GLOBAL_GROQ_RPM_DEFAULT);
  if (limit <= 0) return true;
  const minute = Math.floor(Date.now() / 60000);
  if (isUpstashRateLimitConfigured(env)) {
    return upstashRateAllow(env, `vox:global:groq:${minute}`, limit, 120);
  }
  return _checkRate('rate:global:groq', limit, env);
}

async function checkGlobalOpenaiRate(env) {
  const limit = parseEnvInt(env.GLOBAL_OPENAI_RPM, GLOBAL_OPENAI_RPM_DEFAULT);
  if (limit <= 0) return true;
  const minute = Math.floor(Date.now() / 60000);
  if (isUpstashRateLimitConfigured(env)) {
    return upstashRateAllow(env, `vox:global:openai:${minute}`, limit, 120);
  }
  return _checkRate('rate:global:openai', limit, env);
}

/**
 * 1 分間ウィンドウのカウンタベースレート制限。
 * KV 障害時: RATE_LIMIT_KV_FAIL_OPEN が false なら拒否、それ以外は許可（fail-open）。
 */
async function _checkRate(rateKey, limit, env) {
  if (limit <= 0) return true;
  const minute = Math.floor(Date.now() / 60_000);
  const key = `${rateKey}:${minute}`;

  try {
    const count = parseInt((await env.LICENSE_CACHE.get(key)) || '0', 10);
    if (count >= limit) return false;
    await env.LICENSE_CACHE.put(key, String(count + 1), { expirationTtl: 120 });
    return true;
  } catch {
    return isKvRateFailOpen(env);
  }
}

// ---------------------------------------------------------------------------
// ユーティリティ
// ---------------------------------------------------------------------------

/** JSON レスポンスを CORS ヘッダー付きで返す。hdrs.RetryAfter → Retry-After */
function json(status, body, hdrs = {}) {
  const h = { 'Content-Type': 'application/json', ...CORS_HEADERS };
  if (hdrs.RetryAfter != null) h['Retry-After'] = String(hdrs.RetryAfter);
  return new Response(JSON.stringify(body), { status, headers: h });
}

function escapeHtmlForOps(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function adjacentUsageMonth(monthStr, delta) {
  const parts = String(monthStr).split('-');
  const y = parseInt(parts[0], 10);
  const m = parseInt(parts[1], 10);
  if (!Number.isFinite(y) || !Number.isFinite(m)) return currentUsageMonth();
  const d = new Date(Date.UTC(y, m - 1 + delta, 1));
  const yy = d.getUTCFullYear();
  const mm = String(d.getUTCMonth() + 1).padStart(2, '0');
  return `${yy}-${mm}`;
}

/** @returns {null|Response} null = OK */
function checkOpsAuthRequest(request, secret) {
  const auth = request.headers.get('Authorization') || '';
  if (auth.startsWith('Bearer ')) {
    if (auth.slice(7).trim() === secret) return null;
  } else if (auth.startsWith('Basic ')) {
    try {
      const raw = atob(auth.slice(6).trim());
      const c = raw.indexOf(':');
      const pass = c >= 0 ? raw.slice(c + 1) : raw;
      if (pass === secret) return null;
    } catch (_) {
      /* ignore */
    }
  }
  return new Response('Authentication required', {
    status: 401,
    headers: { 'WWW-Authenticate': 'Basic realm="Voxera API usage"' },
  });
}

/** secret VOXERA_OPS_API_KEY 未設定時は 404（経路を隠す） */
async function handleOpsUsageDashboard(request, env, url) {
  const secret = (env.VOXERA_OPS_API_KEY || '').trim();
  if (!secret) return new Response('Not found', { status: 404 });

  const authErr = checkOpsAuthRequest(request, secret);
  if (authErr) return authErr;

  const month = normalizeUsageMonthParam(url.searchParams.get('month'));
  let limit = parseInt(url.searchParams.get('limit') || '200', 10);
  if (!Number.isFinite(limit)) limit = 200;
  limit = Math.min(Math.max(limit, 1), 500);
  const format = (url.searchParams.get('format') || '').toLowerCase();

  const [rows, sums] = await Promise.all([
    listApiUsageMonthlyForMonth(env, month, limit),
    summarizeApiUsageMonthlyForMonth(env, month),
  ]);

  if (format === 'json') {
    return json(200, { month, summary: sums, rows });
  }

  const sn = sums || {};
  const n = Number(sn.n || 0);
  const sot = Number(sn.sum_openai_tokens || 0);
  const sorq = Number(sn.sum_openai_requests || 0);
  const sgs = Number(sn.sum_groq_seconds_est || 0);
  const sgrq = Number(sn.sum_groq_requests || 0);

  const prevM = adjacentUsageMonth(month, -1);
  const nextM = adjacentUsageMonth(month, 1);
  const nowM = currentUsageMonth();

  const rowHtml = rows
    .map((r) => {
      const bk = escapeHtmlForOps(r.billing_key);
      const em = r.user_email ? escapeHtmlForOps(r.user_email) : '—';
      const plan = r.user_plan_type ? escapeHtmlForOps(r.user_plan_type) : '—';
      const ot = Number(r.openai_tokens || 0);
      const orq = Number(r.openai_requests || 0);
      const gse = Number(r.groq_audio_seconds_est || 0);
      const grq = Number(r.groq_requests || 0);
      const ua = escapeHtmlForOps(r.updated_at || '');
      return `<tr><td>${bk}</td><td>${em}</td><td>${plan}</td><td>${ot}</td><td>${orq}</td><td>${gse.toFixed(1)}</td><td>${grq}</td><td>${ua}</td></tr>`;
    })
    .join('');

  const html = `<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>API usage ${escapeHtmlForOps(month)}</title>
<style>
body{font-family:system-ui,sans-serif;margin:1rem;background:#1a1a1e;color:#e8e8ec;line-height:1.5}
.summary{margin:0 0 1rem;padding:12px 16px;background:#2a2a32;border-radius:8px}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{border:1px solid #444;padding:8px 10px;text-align:right}
th:first-child,td:first-child{text-align:left;max-width:280px;word-break:break-all}
th{background:#25252c}
tr:nth-child(even){background:#222228}
.nav a{color:#7cb7ff;margin-right:12px}
small{color:#888}
</style>
</head>
<body>
<h1>API 利用量（D1）</h1>
<p class="summary"><strong>月:</strong> ${escapeHtmlForOps(month)} &nbsp;|&nbsp;
<strong>行数:</strong> ${n} &nbsp;|&nbsp;
<strong>OpenAI tokens 合計:</strong> ${sot.toLocaleString()} &nbsp;|&nbsp;
<strong>OpenAI req 合計:</strong> ${sorq.toLocaleString()} &nbsp;|&nbsp;
<strong>Groq 推定秒 合計（請求値ではない）:</strong> ${sgs.toFixed(1)} &nbsp;|&nbsp;
<strong>Groq req 合計:</strong> ${sgrq.toLocaleString()}</p>
<p class="nav">
<a href="?month=${prevM}">← 前月</a>
<a href="?month=${nextM}">翌月 →</a>
<a href="?month=${nowM}">今月</a>
<a href="?month=${encodeURIComponent(month)}&amp;format=json">JSON</a>
</p>
<p><small>billing_key: ログイン済みはユーザー ID（UUID）、未ログイン（APP_TOKEN）は <code>free:&lt;IP&gt;</code>。OpenAI tokens はパイプライン校正成功時のみ加算。Groq 秒はアップロードサイズ等からの<strong>推定</strong>（Groq 請求秒数ではない）。表示は OpenAI トークン降順（最大 ${limit} 行）。</small></p>
<table>
<thead><tr><th>billing_key</th><th>email</th><th>plan</th><th>openai_tokens</th><th>openai_requests</th><th>groq_sec_est<br><small>（推定・非請求）</small></th><th>groq_requests</th><th>updated_at</th></tr></thead>
<tbody>${rowHtml || '<tr><td colspan="8">行がありません</td></tr>'}</tbody>
</table>
</body>
</html>`;

  return new Response(html, {
    status: 200,
    headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' },
  });
}

// ---------------------------------------------------------------------------
// Polar.sh Webhook（Standard Webhooks 署名・subscription → D1 users）
// 秘密鍵の扱いは @polar-sh/sdk の validateEvent と同等（平文シークレット → UTF-8 → Base64 文字列 → デコードして HMAC キー）。
// ---------------------------------------------------------------------------

/**
 * POST /billing/polar/webhook
 * - Raw body + webhook-id / webhook-timestamp / webhook-signature ヘッダで検証
 * - subscription.* イベントのみ users を更新
 */
async function handlePolarWebhook(request, env) {
  const secret = (env.POLAR_WEBHOOK_SECRET || '').trim();
  if (!secret) {
    return json(500, { error: 'Server is not configured for Polar webhooks (POLAR_WEBHOOK_SECRET)' });
  }

  const rawBody = await request.text();
  const okSig = await verifyStandardWebhookSignature(rawBody, request.headers, secret);
  if (!okSig) {
    return new Response('', { status: 403 });
  }

  let payload;
  try {
    payload = JSON.parse(rawBody);
  } catch {
    return new Response('', { status: 400 });
  }

  const eventType = (payload && payload.type) || '';
  if (!POLAR_SUBSCRIPTION_EVENT_TYPES.has(eventType)) {
    return new Response('', { status: 202 });
  }

  const sub = payload.data;
  if (!sub || typeof sub !== 'object') {
    return new Response('', { status: 202 });
  }

  const customer = sub.customer && typeof sub.customer === 'object' ? sub.customer : null;
  const emailRaw =
    customer != null
      ? sc(customer, 'email', 'email')
      : sc(sub, 'customer_email', 'customerEmail');
  const email = typeof emailRaw === 'string' ? emailRaw.trim() : '';
  const metaRaw = sc(sub, 'metadata', 'metadata');
  const meta = metaRaw && typeof metaRaw === 'object' && !Array.isArray(metaRaw) ? metaRaw : {};
  const extId = pickExternalCustomerId(customer || {});
  const customUid = pickMetadataUserId(meta) || extId || '';

  const targetUserId = customUid || (await getUserIdByEmail(env, email));
  if (!targetUserId) {
    return json(202, {
      ok: true,
      ignored: true,
      event: eventType,
      note: 'No voxera_user_id/user_id in metadata, external_id, or unique email match',
    });
  }

  const plan = resolvePlanFromPolarSubscription(sub, eventType);
  if (plan == null) {
    return new Response('', { status: 202 });
  }

  let prevRow = null;
  try {
    prevRow = await env.DB.prepare('SELECT plan_type, usage_quota_day_of_month FROM users WHERE id = ?')
      .bind(targetUserId)
      .first();
  } catch {
    prevRow = null;
  }
  const oldPlan = (prevRow && prevRow.plan_type) || 'free';
  const utcNow = new Date();
  const todayDom = utcNow.getUTCDate();
  const transition =
    (oldPlan === 'free' && plan === 'pro') || (oldPlan === 'pro' && plan === 'free');

  const status = String(sc(sub, 'status', 'status') || '');
  const priceRaw = sc(sub, 'price_id', 'priceId');
  const priceId = priceRaw != null ? String(priceRaw) : '';
  const renewsAt = toIsoOrNull(sc(sub, 'current_period_end', 'currentPeriodEnd'));
  const endsAt = toIsoOrNull(
    sc(sub, 'ends_at', 'endsAt') ||
      sc(sub, 'ended_at', 'endedAt') ||
      sc(sub, 'canceled_at', 'canceledAt')
  );
  const portalUrl = resolvePolarCustomerPortalUrl(env);
  let polarCustRaw =
    customer != null ? sc(customer, 'id', 'id') : null;
  if (polarCustRaw == null || !String(polarCustRaw).trim()) {
    polarCustRaw = sc(sub, 'customer_id', 'customerId');
  }
  const polarCustomerId =
    polarCustRaw != null && String(polarCustRaw).trim() ? String(polarCustRaw).trim() : null;

  const now = new Date().toISOString();
  const result = await env.DB.prepare(
    `UPDATE users
     SET
       plan_type = ?,
       subscription_status = ?,
       subscription_variant_id = ?,
       subscription_renews_at = ?,
       subscription_ends_at = ?,
       customer_portal_url = COALESCE(?, customer_portal_url),
       polar_customer_id = COALESCE(?, polar_customer_id),
       last_billing_event = ?,
       usage_quota_day_of_month = CASE WHEN ? != 0 THEN ? ELSE usage_quota_day_of_month END,
       updated_at = ?
     WHERE id = ?`
  )
    .bind(
      plan,
      status || null,
      priceId || null,
      renewsAt,
      endsAt,
      portalUrl,
      polarCustomerId,
      eventType || null,
      transition ? 1 : 0,
      todayDom,
      now,
      targetUserId
    )
    .run();

  return json(200, {
    ok: true,
    event: eventType,
    user_id: targetUserId,
    plan_type: plan,
    updated: result?.meta?.changes || 0,
  });
}

/** JSON の snake_case / camelCase の両方を試す（Polar ペイロードの揺らぎ対策） */
function sc(obj, snake, camel) {
  if (!obj || typeof obj !== 'object') return undefined;
  if (Object.prototype.hasOwnProperty.call(obj, snake) && obj[snake] != null) return obj[snake];
  if (camel && Object.prototype.hasOwnProperty.call(obj, camel) && obj[camel] != null) {
    return obj[camel];
  }
  return undefined;
}

function pickExternalCustomerId(customer) {
  if (!customer || typeof customer !== 'object') return '';
  const v = sc(customer, 'external_id', 'externalId');
  if (v != null && String(v).trim()) return String(v).trim();
  return '';
}

function pickMetadataUserId(meta) {
  // reference_id: Checkout Link URL のクエリ (?reference_id=) から metadata に入る
  const keys = ['voxera_user_id', 'user_id', 'reference_id'];
  for (const k of keys) {
    const v = meta[k];
    if (v != null && String(v).trim()) return String(v).trim();
  }
  return '';
}

function toIsoOrNull(v) {
  if (v == null) return null;
  if (typeof v === 'string' && v.trim()) return v.trim();
  return null;
}

function resolvePolarCustomerPortalUrl(env) {
  const full = (env.POLAR_CUSTOMER_PORTAL_URL || '').trim();
  if (full) return full;
  const slug = (env.POLAR_ORG_SLUG || '').trim();
  if (slug) return `https://polar.sh/${encodeURIComponent(slug)}/portal`;
  return null;
}

/**
 * D1 のユーザー行に対して Polar Customer Session を作成し、結果を返す。
 * アプリの Manage plan（/billing/polar/portal-session）と LP の web-callback（Pro 時）で共通。
 *
 * @returns {Promise<{ success: true, url: string } | { success: false, response: Response, fallbackUrl: string | null }>}
 */
async function polarPortalSessionOutcome(env, user) {
  const genericFallback = resolvePolarCustomerPortalUrl(env) || null;
  const oat = (env.POLAR_ORGANIZATION_ACCESS_TOKEN || env.POLAR_ACCESS_TOKEN || '').trim();

  if (!oat) {
    return {
      success: false,
      response: json(501, {
        error: 'polar_token_missing',
        message: 'Set Worker secret POLAR_ORGANIZATION_ACCESS_TOKEN (scope: customer_sessions:write)',
        fallback_url: genericFallback,
      }),
      fallbackUrl: genericFallback,
    };
  }

  const userId = user && user.id ? String(user.id).trim() : '';
  const pcid = (user.polar_customer_id || '').trim();
  const bodyObj = pcid ? { customer_id: pcid } : { external_customer_id: userId };
  // Polar: return_url を渡すとカスタマーポータルに「戻る」ボタンが出る（未設定時はボタンなし）
  const landing = (env.VOXERA_LANDING_URL || '').trim();
  if (landing.startsWith('https://')) {
    bodyObj.return_url = landing;
  }

  try {
    const pr = await fetch(`${POLAR_API_ORIGIN}/v1/customer-sessions/`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${oat}`,
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(bodyObj),
    });
    const txt = await pr.text();
    if (!pr.ok) {
      let detail = txt.slice(0, 500);
      try {
        const ej = JSON.parse(txt);
        if (ej.detail) detail = typeof ej.detail === 'string' ? ej.detail : JSON.stringify(ej.detail);
      } catch {
        /* keep txt slice */
      }
      return {
        success: false,
        response: json(502, {
          error: 'polar_session_failed',
          http_status: pr.status,
          detail,
          fallback_url: genericFallback,
        }),
        fallbackUrl: genericFallback,
      };
    }
    let data;
    try {
      data = JSON.parse(txt);
    } catch {
      return {
        success: false,
        response: json(502, { error: 'polar_invalid_json', fallback_url: genericFallback }),
        fallbackUrl: genericFallback,
      };
    }
    const cs = data.customer_session && typeof data.customer_session === 'object' ? data.customer_session : data;
    const portalUrl =
      cs.customer_portal_url ||
      cs.customerPortalUrl ||
      data.customer_portal_url ||
      data.customerPortalUrl;
    if (!portalUrl || typeof portalUrl !== 'string') {
      return {
        success: false,
        response: json(502, {
          error: 'polar_no_portal_url',
          fallback_url: genericFallback,
        }),
        fallbackUrl: genericFallback,
      };
    }
    return { success: true, url: portalUrl };
  } catch (e) {
    return {
      success: false,
      response: json(502, {
        error: 'polar_fetch_error',
        message: String(e && e.message ? e.message : e).slice(0, 240),
        fallback_url: genericFallback,
      }),
      fallbackUrl: genericFallback,
    };
  }
}

/**
 * ログインセッションで Polar の事前認証 Customer Portal URL を取得する。
 * GET /billing/polar/portal-session  Authorization: Bearer <session_token>
 */
async function handlePolarPortalSession(request, env) {
  const userId = await authenticateSession(request, env);
  if (!userId) return json(401, { error: 'Invalid or expired session' });

  const user = await getUserById(env, userId);
  if (!user) return json(404, { error: 'User not found' });

  const out = await polarPortalSessionOutcome(env, user);
  if (out.success) return json(200, { customer_portal_url: out.url });
  return out.response;
}

/**
 * デスクトップ Upgrade 用: Polar Checkout Session API で URL を発行する。
 * ensurePolarCustomerId → customer_id 付きセッションで email を編集不可にする。
 * return_url / success_url は VOXERA_LANDING_URL（製品 LP）。
 *
 * GET /billing/polar/checkout-session  Authorization: Bearer <session_token>
 */
async function handlePolarCheckoutSession(request, env) {
  const userId = await authenticateSession(request, env);
  if (!userId) return json(401, { error: 'Invalid or expired session' });

  const user = await getUserById(env, userId);
  if (!user) return json(404, { error: 'User not found' });

  const clientIp = clientIpFromRequest(request);
  const out = await resolvePolarCheckoutSessionUrlOnly(env, user, clientIp);
  if (out.ok && out.url) {
    return json(200, { checkout_url: out.url });
  }
  return json(502, {
    error: 'checkout_session_failed',
    message: out.message || 'Could not create a Polar checkout session.',
    polar_status: out.polar_status ?? null,
    polar_detail: out.polar_detail ?? null,
  });
}

function clientIpFromRequest(request) {
  const cf = (request.headers.get('CF-Connecting-IP') || '').trim();
  if (cf) return cf;
  const xff = (request.headers.get('X-Forwarded-For') || '').split(',')[0]?.trim();
  return xff || '';
}

/**
 * active / trialing / past_due（猶予）→ pro
 * canceled / unpaid / incomplete_expired / incomplete → free
 * subscription.revoked イベント → free
 */
function resolvePlanFromPolarSubscription(sub, eventType) {
  if (eventType === 'subscription.revoked') return 'free';

  const st = String(sc(sub, 'status', 'status') || '').toLowerCase();
  if (
    st === 'canceled' ||
    st === 'unpaid' ||
    st === 'incomplete_expired' ||
    st === 'incomplete'
  ) {
    return 'free';
  }
  if (st === 'active' || st === 'trialing' || st === 'past_due') {
    return 'pro';
  }
  return null;
}

async function getUserIdByEmail(env, email) {
  const e = (email || '').toString().trim().toLowerCase();
  if (!e) return null;
  try {
    const rows = await env.DB.prepare('SELECT id FROM users WHERE lower(email) = ? LIMIT 2')
      .bind(e)
      .all();
    const list = rows?.results || [];
    if (list.length !== 1) return null;
    return list[0].id || null;
  } catch {
    return null;
  }
}

function utf8ToBase64(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = '';
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin);
}

function base64ToBytes(b64) {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/** Polar / standardwebhooks: whsec_ または SDK 同等（平文シークレットの UTF-8 → Base64 → デコードしてキー） */
function decodeWebhookSecret(secret) {
  const s = (secret || '').trim();
  if (!s) return null;
  if (s.startsWith('whsec_')) {
    return base64ToBytes(s.slice('whsec_'.length));
  }
  return base64ToBytes(utf8ToBase64(s));
}

async function verifyStandardWebhookSignature(rawBody, headers, secret) {
  const keyBytes = decodeWebhookSecret(secret);
  if (!keyBytes || !keyBytes.length) return false;

  const h = {};
  headers.forEach((v, k) => {
    h[k.toLowerCase()] = v;
  });
  const msgId = h['webhook-id'];
  const msgSig = h['webhook-signature'];
  const msgTs = h['webhook-timestamp'];
  if (!msgId || !msgSig || !msgTs) return false;

  const now = Math.floor(Date.now() / 1000);
  const ts = parseInt(msgTs, 10);
  if (Number.isNaN(ts) || Math.abs(now - ts) > 300) return false;

  const signedPayload = `${msgId}.${msgTs}.${rawBody}`;
  const cryptoKey = await crypto.subtle.importKey(
    'raw',
    keyBytes,
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign']
  );
  const sigBuf = await crypto.subtle.sign(
    'HMAC',
    cryptoKey,
    new TextEncoder().encode(signedPayload)
  );
  const expectedB64 = btoa(String.fromCharCode(...new Uint8Array(sigBuf)));

  for (const part of msgSig.trim().split(/\s+/)) {
    const idx = part.indexOf(',');
    if (idx < 0) continue;
    const ver = part.slice(0, idx);
    const sig = part.slice(idx + 1);
    if (ver === 'v1' && timingSafeEqualB64(sig, expectedB64)) return true;
  }
  return false;
}

function timingSafeEqualB64(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

// ---------------------------------------------------------------------------
// アカウント / 同期ユーティリティ
// ---------------------------------------------------------------------------

/**
 * /auth/google/start
 * - クライアントから redirect_uri（例: http://127.0.0.1:53219/callback）を受け取り
 * - PKCE チャレンジを生成、state とともに KV に保存
 * - Google の認可エンドポイントに 302 リダイレクト
 */
async function startGoogleAuth(request, env) {
  const url = new URL(request.url);
  const redirectUri = url.searchParams.get('redirect_uri');
  if (!redirectUri) {
    return json(400, { error: 'redirect_uri is required' });
  }

  const clientId = (env.GOOGLE_CLIENT_ID || '').trim();
  if (!clientId) {
    return json(500, { error: 'Server is not configured for Google auth' });
  }

  // PKCE verifier/challenge
  const verifier = base64UrlEncode(crypto.getRandomValues(new Uint8Array(32)));
  const challenge = await sha256Base64Url(verifier);
  const state = base64UrlEncode(crypto.getRandomValues(new Uint8Array(16)));

  try {
    await env.LICENSE_CACHE.put(`pkce:${state}`, JSON.stringify({ verifier, redirectUri }), {
      expirationTtl: 600, // 10 minutes
    });
  } catch {
    /* ignore */
  }

  const params = new URLSearchParams({
    client_id: clientId,
    redirect_uri: redirectUri,
    response_type: 'code',
    scope: 'openid email',
    state,
    code_challenge: challenge,
    code_challenge_method: 'S256',
    access_type: 'offline',
    prompt: 'consent',
  });
  const authUrl = `https://accounts.google.com/o/oauth2/v2/auth?${params.toString()}`;
  return Response.redirect(authUrl, 302);
}

/**
 * Google ID トークンを検証し、ユーザーを作成 or 取得してセッショントークンを発行する。
 *
 * クライアントは body に { id_token } を JSON で渡すことを想定。
 */
async function handleGoogleIdToken(request, env) {
  let payload;
  try {
    payload = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const idToken = (payload && typeof payload.id_token === 'string' && payload.id_token.trim()) || '';
  if (!idToken) {
    return json(400, { error: 'id_token is required' });
  }

  const clientId = (env.GOOGLE_CLIENT_ID || '').trim();
  if (!clientId) {
    return json(500, { error: 'Server is not configured for Google auth' });
  }

  // Verify ID token with Google
  let tokenInfo;
  try {
    const resp = await fetch(`https://oauth2.googleapis.com/tokeninfo?id_token=${encodeURIComponent(idToken)}`);
    if (!resp.ok) {
      return json(401, { error: 'Invalid id_token' });
    }
    tokenInfo = await resp.json();
  } catch {
    return json(502, { error: 'Failed to verify id_token' });
  }

  if (tokenInfo.aud !== clientId) {
    return json(401, { error: 'Mismatched client_id' });
  }

  const provider = 'google';
  const providerUserId = tokenInfo.sub;
  const email = tokenInfo.email || '';
  const emailVerified = tokenInfo.email_verified === true || tokenInfo.email_verified === 'true';

  if (!providerUserId) {
    return json(400, { error: 'Token missing subject' });
  }

  const user = await getOrCreateUser(env, {
    provider,
    providerUserId,
    email,
    emailVerified,
  });

  const sessionToken = await createSessionToken(env, user.id);

  return json(200, {
    session_token: sessionToken,
    user: {
      id: user.id,
      email: user.email,
      plan_type: user.plan_type,
    },
  });
}

/**
 * /auth/google/exchange
 * - body: { code, state, redirect_uri }
 * - KV から対応する PKCE verifier を取得し、Google Token エンドポイントで id_token を取得
 * - そのまま ID トークン検証の処理に渡してセッショントークンを返す
 */
async function exchangeGoogleCodeForSession(request, env) {
  let payload;
  try {
    payload = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }
  const code = (payload && typeof payload.code === 'string' && payload.code.trim()) || '';
  const state = (payload && typeof payload.state === 'string' && payload.state.trim()) || '';
  const redirectUri = (payload && typeof payload.redirect_uri === 'string' && payload.redirect_uri.trim()) || '';
  if (!code || !state || !redirectUri) {
    return json(400, { error: 'code, state, redirect_uri are required' });
  }

  let pkce;
  try {
    const raw = await env.LICENSE_CACHE.get(`pkce:${state}`);
    pkce = raw ? JSON.parse(raw) : null;
  } catch {
    pkce = null;
  }
  if (!pkce || pkce.redirectUri !== redirectUri) {
    return json(400, { error: 'Invalid or expired state' });
  }

  const clientId = (env.GOOGLE_CLIENT_ID || '').trim();
  const clientSecret = (env.GOOGLE_CLIENT_SECRET || '').trim(); // optional for installed/PCKE, but support if provided
  if (!clientId) {
    return json(500, { error: 'Server is not configured for Google auth' });
  }

  const tokenParams = new URLSearchParams({
    client_id: clientId,
    code,
    code_verifier: pkce.verifier,
    redirect_uri: redirectUri,
    grant_type: 'authorization_code',
  });
  if (clientSecret) tokenParams.set('client_secret', clientSecret);

  let tokenInfo;
  try {
    const resp = await fetch('https://oauth2.googleapis.com/token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: tokenParams.toString(),
    });
    if (!resp.ok) {
      try {
        await resp.text();
      } catch {}
      return json(resp.status, {
        error: 'Failed to exchange code',
        hint: clientSecret
          ? 'Check redirect_uri and code/state freshness'
          : 'If using a Web OAuth client, GOOGLE_CLIENT_SECRET is usually required. Also ensure redirect_uri is registered.',
      });
    }
    const tokenData = await resp.json();
    tokenInfo = tokenData;
  } catch {
    return json(502, { error: 'Token endpoint failure' });
  }

  const idToken = tokenInfo.id_token;
  if (!idToken) {
    return json(401, { error: 'No id_token' });
  }

  // Reuse existing id_token path
  const fakeReq = new Request('https://dummy.local', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id_token: idToken }),
  });
  return handleGoogleIdToken(fakeReq, env);
}

function microsoftTenantSegment(env) {
  const t = (env.MICROSOFT_TENANT || 'common').trim();
  return t || 'common';
}

function isLoopbackRedirectUri(raw) {
  try {
    const u = new URL(String(raw || '').trim());
    if (u.protocol !== 'http:') return false;
    const h = (u.hostname || '').toLowerCase();
    return h === '127.0.0.1' || h === 'localhost' || h === '::1';
  } catch {
    return false;
  }
}

/** Azure アプリ登録の「アプリケーション (クライアント) ID」形式 */
const AZURE_APP_CLIENT_ID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * OAuth のクライアント ID は公開情報。Secret が壊れる事例があるため正規化して検証する。
 * @returns {{ ok: true, clientId: string } | { ok: false, reason: 'missing' | 'invalid' }}
 */
function resolveMicrosoftClientId(env) {
  const raw = env.MICROSOFT_CLIENT_ID;
  if (raw == null || raw === undefined) {
    return { ok: false, reason: 'missing' };
  }
  const s = String(raw)
    .replace(/^\uFEFF/, '')
    .trim();
  if (!s) {
    return { ok: false, reason: 'missing' };
  }
  if (!AZURE_APP_CLIENT_ID_RE.test(s)) {
    return { ok: false, reason: 'invalid' };
  }
  return { ok: true, clientId: s };
}

function jsonMicrosoftClientIdMisconfigured() {
  return json(500, {
    error: 'MICROSOFT_CLIENT_ID is missing or not a valid Azure application (client) UUID.',
    hint:
      'Public OAuth client IDs may be set in wrangler.toml [vars]. If a Workers Secret with the same name exists, it overrides [vars] — run: wrangler secret delete MICROSOFT_CLIENT_ID then redeploy, or fix the secret. Avoid pasting from rich-text editors.',
  });
}

/**
 * /auth/microsoft/start — PKCE + Microsoft 認可 URL へ 302
 */
async function startMicrosoftAuth(request, env) {
  const url = new URL(request.url);
  const redirectUri = url.searchParams.get('redirect_uri');
  if (!redirectUri) {
    return json(400, { error: 'redirect_uri is required' });
  }

  const resolved = resolveMicrosoftClientId(env);
  if (!resolved.ok) {
    return resolved.reason === 'missing'
      ? json(500, { error: 'Server is not configured for Microsoft auth' })
      : jsonMicrosoftClientIdMisconfigured();
  }
  const clientId = resolved.clientId;

  const verifier = base64UrlEncode(crypto.getRandomValues(new Uint8Array(32)));
  const challenge = await sha256Base64Url(verifier);
  const state = base64UrlEncode(crypto.getRandomValues(new Uint8Array(16)));

  try {
    await env.LICENSE_CACHE.put(`pkce:${state}`, JSON.stringify({ verifier, redirectUri }), {
      expirationTtl: 600,
    });
  } catch {
    /* ignore */
  }

  const tenant = microsoftTenantSegment(env);
  const scope = 'openid profile email offline_access';
  const params = new URLSearchParams({
    client_id: clientId,
    redirect_uri: redirectUri,
    response_type: 'code',
    scope,
    state,
    code_challenge: challenge,
    code_challenge_method: 'S256',
    response_mode: 'query',
  });
  const authUrl = `https://login.microsoftonline.com/${tenant}/oauth2/v2.0/authorize?${params.toString()}`;
  return Response.redirect(authUrl, 302);
}

/**
 * Microsoft id_token を検証し getOrCreateUser → セッション
 */
async function handleMicrosoftIdToken(request, env) {
  let payload;
  try {
    payload = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const idToken = (payload && typeof payload.id_token === 'string' && payload.id_token.trim()) || '';
  if (!idToken) {
    return json(400, { error: 'id_token is required' });
  }

  const resolvedMs = resolveMicrosoftClientId(env);
  if (!resolvedMs.ok) {
    return resolvedMs.reason === 'missing'
      ? json(500, { error: 'Server is not configured for Microsoft auth' })
      : jsonMicrosoftClientIdMisconfigured();
  }
  const clientId = resolvedMs.clientId;

  const verified = await verifyMicrosoftIdToken(idToken, clientId);
  if (!verified.ok) {
    return json(401, { error: 'Invalid id_token', detail: verified.error });
  }

  const { providerUserId, email, emailVerified } = microsoftClaimsToUserFields(verified.payload);
  if (!providerUserId) {
    return json(400, { error: 'Token missing subject' });
  }

  const provider = 'microsoft';
  const user = await getOrCreateUser(env, {
    provider,
    providerUserId,
    email,
    emailVerified,
  });

  const sessionToken = await createSessionToken(env, user.id);

  return json(200, {
    session_token: sessionToken,
    user: {
      id: user.id,
      email: user.email,
      plan_type: user.plan_type,
    },
  });
}

/**
 * /auth/microsoft/exchange
 */
async function exchangeMicrosoftCodeForSession(request, env) {
  let payload;
  try {
    payload = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }
  const code = (payload && typeof payload.code === 'string' && payload.code.trim()) || '';
  const state = (payload && typeof payload.state === 'string' && payload.state.trim()) || '';
  const redirectUri = (payload && typeof payload.redirect_uri === 'string' && payload.redirect_uri.trim()) || '';
  if (!code || !state || !redirectUri) {
    return json(400, { error: 'code, state, redirect_uri are required' });
  }

  let pkce;
  try {
    const raw = await env.LICENSE_CACHE.get(`pkce:${state}`);
    pkce = raw ? JSON.parse(raw) : null;
  } catch {
    pkce = null;
  }
  if (!pkce || pkce.redirectUri !== redirectUri) {
    return json(400, { error: 'Invalid or expired state' });
  }

  const resolvedEx = resolveMicrosoftClientId(env);
  if (!resolvedEx.ok) {
    return resolvedEx.reason === 'missing'
      ? json(500, { error: 'Server is not configured for Microsoft auth' })
      : jsonMicrosoftClientIdMisconfigured();
  }
  const clientId = resolvedEx.clientId;
  const clientSecret = (env.MICROSOFT_CLIENT_SECRET || '').trim();
  const useClientSecret = !!clientSecret && !isLoopbackRedirectUri(redirectUri);

  const tenant = microsoftTenantSegment(env);
  const tokenParams = new URLSearchParams({
    client_id: clientId,
    code,
    code_verifier: pkce.verifier,
    redirect_uri: redirectUri,
    grant_type: 'authorization_code',
  });
  if (useClientSecret) tokenParams.set('client_secret', clientSecret);

  let tokenInfo;
  try {
    const resp = await fetch(
      `https://login.microsoftonline.com/${tenant}/oauth2/v2.0/token`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: tokenParams.toString(),
      },
    );
    if (!resp.ok) {
      let detail = null;
      try {
        detail = await resp.json();
      } catch {
        try {
          detail = (await resp.text()).slice(0, 500);
        } catch {
          detail = null;
        }
      }
      let hint = useClientSecret
        ? 'Check redirect_uri and code/state freshness'
        : 'If the Azure app uses a web client secret, set MICROSOFT_CLIENT_SECRET. Public client: ensure PKCE and registered redirect URI.';
      if (!useClientSecret && detail && typeof detail === 'object') {
        const err = String(detail.error || '');
        const desc = String(detail.error_description || '').toLowerCase();
        if (
          err === 'invalid_client' ||
          err === 'unauthorized_client' ||
          desc.includes('client secret') ||
          desc.includes('secret') ||
          desc.includes('credential')
        ) {
          hint =
            'Microsoft rejected the token request without a client secret. In Entra ID, open your app → Certificates & secrets → create a client secret, then run: wrangler secret put MICROSOFT_CLIENT_SECRET (same Worker as production). Redirect URI can already be correct.';
        }
      }
      // クライアント側で切り分えできるよう、可能な限り Microsoft 側の詳細も返す
      let detailText = null;
      if (detail) {
        if (typeof detail === 'string') {
          detailText = detail.slice(0, 700);
        } else {
          try {
            detailText = JSON.stringify(detail).slice(0, 700);
          } catch {
            detailText = null;
          }
        }
      }
      return json(resp.status, {
        error: 'Failed to exchange code',
        hint,
        detail: detailText,
      });
    }
    tokenInfo = await resp.json();
  } catch {
    return json(502, { error: 'Token endpoint failure' });
  }

  const idToken = tokenInfo.id_token;
  if (!idToken) {
    return json(401, { error: 'No id_token' });
  }

  const fakeReq = new Request('https://dummy.local', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id_token: idToken }),
  });
  return handleMicrosoftIdToken(fakeReq, env);
}

/**
 * GET /auth/microsoft/web-callback — LP 用（Polar へ）
 */
async function handleMicrosoftWebCallback(request, env) {
  const url = new URL(request.url);
  const gErr = url.searchParams.get('error');
  if (gErr) {
    return htmlAuthCallbackError(
      'Sign-in cancelled',
      'Microsoft sign-in did not complete. Close this tab and try Upgrade to Pro again from the Voxera website.',
      400,
      env,
    );
  }
  const code = (url.searchParams.get('code') || '').trim();
  const state = (url.searchParams.get('state') || '').trim();
  if (!code || !state) {
    return htmlAuthCallbackError(
      'Sign-in incomplete',
      'Missing authorization code. Open the Voxera site and start checkout again from the pricing section.',
      400,
      env,
    );
  }
  const redirectUri = `${url.origin}${PATH_AUTH_MICROSOFT_WEB_CALLBACK}`;
  const innerReq = new Request('https://internal/auth/microsoft/exchange', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code, state, redirect_uri: redirectUri }),
  });
  const res = await exchangeMicrosoftCodeForSession(innerReq, env);
  if (!res.ok) {
    let hint = '';
    try {
      const j = await res.json();
      hint = (j && (j.hint || j.error)) || '';
    } catch {
      hint = '';
    }
    return htmlAuthCallbackError(
      'Sign-in failed',
      hint || 'Could not verify your Microsoft account. Try again, or sign in from the Voxera app and upgrade under Settings → Account.',
      res.status >= 400 && res.status < 600 ? res.status : 502,
      env,
    );
  }
  let data;
  try {
    data = await res.json();
  } catch {
    return htmlAuthCallbackError('Sign-in error', 'Unexpected server response.', 502, env);
  }
  const user = data && data.user;
  const planType = String((user && user.plan_type) || '').toLowerCase();
  if (planType === 'pro' && user && user.id) {
    const fullUser = await getUserById(env, user.id);
    if (fullUser) {
      const out = await polarPortalSessionOutcome(env, fullUser);
      if (out.success) {
        return Response.redirect(out.url, 302);
      }
      const stored = (fullUser.customer_portal_url || '').trim();
      if (stored) {
        return Response.redirect(stored, 302);
      }
      if (out.fallbackUrl) {
        return Response.redirect(out.fallbackUrl, 302);
      }
    }
    return htmlAuthCallbackError(
      'Subscription management unavailable',
      'We could not open your customer portal. Use the Voxera app: Settings → Account → Manage plan.',
      503,
      env,
    );
  }

  const polarUrl = await resolvePolarWebCheckoutUrl(env, user);
  if (!polarUrl) {
    return htmlAuthCallbackError(
      'Checkout unavailable',
      'Billing URL is not configured on the server. Upgrade from the Voxera desktop app (Settings → Account) instead.',
      503,
      env,
    );
  }
  return Response.redirect(polarUrl, 302);
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function htmlAuthCallbackError(title, message, status = 400, env = {}) {
  const storeUrl = (env.VOXERA_STORE_WEB_URL || '').trim() || 'https://apps.microsoft.com/';
  const body = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/><title>${escapeHtml(title)}</title></head><body style="font-family:system-ui,sans-serif;max-width:36rem;margin:2rem auto;padding:0 1rem"><h1 style="font-size:1.25rem">${escapeHtml(title)}</h1><p style="white-space:pre-wrap;line-height:1.55;word-break:break-word">${escapeHtml(message)}</p><p><a href="${escapeHtml(storeUrl)}">Get Voxera (Microsoft Store)</a> · <a href="https://github.com/owaso30/Voxera-releases/releases">Release notes</a></p></body></html>`;
  return new Response(body, {
    status,
    headers: { 'Content-Type': 'text/html; charset=utf-8' },
  });
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function parsePolarCheckoutLinkIdFromBuyUrl(checkoutBase) {
  try {
    const u = new URL(checkoutBase);
    const parts = u.pathname.replace(/\/+$/, '').split('/').filter(Boolean);
    return parts.length ? parts[parts.length - 1] : '';
  } catch {
    return '';
  }
}

function polarBuyUrlsMatch(apiUrl, configuredBuyUrl) {
  try {
    const a = new URL(apiUrl);
    const b = new URL(configuredBuyUrl);
    return a.hostname === b.hostname && a.pathname.replace(/\/$/, '') === b.pathname.replace(/\/$/, '');
  } catch {
    return false;
  }
}

function parseEnvPolarCheckoutProductIds(env) {
  const raw = (env.POLAR_CHECKOUT_PRODUCT_ID || env.POLAR_CHECKOUT_PRODUCT_IDS || '').trim();
  if (!raw) return [];
  return raw
    .split(/[\s,]+/)
    .map((s) => s.trim())
    .filter((id) => UUID_RE.test(id));
}

function productIdsFromCheckoutLinkRow(linkRow) {
  const productsArr = linkRow && Array.isArray(linkRow.products) ? linkRow.products : [];
  return productsArr
    .map((p) => (p && p.id != null ? String(p.id).trim() : ''))
    .filter((id) => UUID_RE.test(id));
}

function polarOat(env) {
  return (env.POLAR_ORGANIZATION_ACCESS_TOKEN || env.POLAR_ACCESS_TOKEN || '').trim();
}

function polarCustomerIdFromPayload(data) {
  if (!data || typeof data !== 'object') return null;
  const c =
    data.customer && typeof data.customer === 'object'
      ? data.customer
      : data;
  const id = c.id;
  return id != null && UUID_RE.test(String(id)) ? String(id) : null;
}

/** Checkout Session URL と Checkout Link（polar_cl_…）を区別 */
function isPolarCheckoutSessionUrl(url) {
  try {
    const u = new URL(url);
    if (u.protocol !== 'https:') return false;
    const blob = `${u.pathname}${u.search}${u.hash}`;
    if (blob.includes('polar_cl_')) return false;
    if (blob.includes('polar_c_')) return true;
    return u.hostname === 'buy.polar.sh' || u.hostname.endsWith('.polar.sh');
  } catch {
    return false;
  }
}

async function polarGetCustomerById(env, polarCustomerId) {
  const oat = polarOat(env);
  const pid = (polarCustomerId || '').trim();
  if (!oat || !UUID_RE.test(pid)) return null;
  try {
    const gr = await fetch(`${POLAR_API_ORIGIN}/v1/customers/${encodeURIComponent(pid)}`, {
      method: 'GET',
      headers: { Authorization: `Bearer ${oat}`, Accept: 'application/json' },
    });
    if (gr.status === 404) return null;
    if (!gr.ok) return null;
    const data = await gr.json();
    return polarCustomerIdFromPayload(data);
  } catch {
    return null;
  }
}

async function clearPolarCustomerId(env, userId) {
  const uid = (userId || '').trim();
  if (!uid) return;
  try {
    await env.DB.prepare(
      `UPDATE users SET polar_customer_id = NULL, updated_at = ? WHERE id = ?`
    )
      .bind(new Date().toISOString(), uid)
      .run();
  } catch {
    /* non-fatal */
  }
}

async function polarGetCustomerByExternalId(env, externalId) {
  const oat = polarOat(env);
  const ext = (externalId || '').trim();
  if (!oat || !ext) return null;
  try {
    const gr = await fetch(`${POLAR_API_ORIGIN}/v1/customers/external/${encodeURIComponent(ext)}`, {
      method: 'GET',
      headers: { Authorization: `Bearer ${oat}`, Accept: 'application/json' },
    });
    if (gr.status === 404) return null;
    if (!gr.ok) return null;
    const data = await gr.json();
    return polarCustomerIdFromPayload(data);
  } catch {
    return null;
  }
}

async function polarGetCustomerByEmail(env, email) {
  const oat = polarOat(env);
  const em = (email || '').trim();
  if (!oat || !em) return null;
  try {
    const u = new URL(`${POLAR_API_ORIGIN}/v1/customers/`);
    u.searchParams.set('email', em);
    u.searchParams.set('limit', '1');
    const orgId = (env.POLAR_ORGANIZATION_ID || '').trim();
    if (UUID_RE.test(orgId)) u.searchParams.set('organization_id', orgId);
    const gr = await fetch(u.toString(), {
      method: 'GET',
      headers: { Authorization: `Bearer ${oat}`, Accept: 'application/json' },
    });
    if (!gr.ok) return null;
    const data = await gr.json();
    const items = data && Array.isArray(data.items) ? data.items : [];
    return items.length ? polarCustomerIdFromPayload(items[0]) : null;
  } catch {
    return null;
  }
}

async function persistPolarCustomerIdIfEmpty(env, userId, polarCustomerId) {
  const pid = (polarCustomerId || '').trim();
  const uid = (userId || '').trim();
  if (!UUID_RE.test(pid) || !uid) return;
  try {
    await env.DB.prepare(
      `UPDATE users SET polar_customer_id = ?, updated_at = ?
       WHERE id = ? AND (polar_customer_id IS NULL OR polar_customer_id = '')`
    )
      .bind(pid, new Date().toISOString(), uid)
      .run();
  } catch {
    /* non-fatal */
  }
}

async function polarCreateCustomerRecord(env, user) {
  const oat = polarOat(env);
  const uid = user && user.id ? String(user.id).trim() : '';
  const em = user && user.email ? String(user.email).trim() : '';
  if (!oat || !uid || !em) return null;
  const body = { email: em, external_id: uid, type: 'individual' };
  const orgId = (env.POLAR_ORGANIZATION_ID || '').trim();
  if (UUID_RE.test(orgId)) body.organization_id = orgId;
  try {
    const pr = await fetch(`${POLAR_API_ORIGIN}/v1/customers/`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${oat}`,
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(body),
    });
    if (pr.status === 201) {
      const data = await pr.json();
      return polarCustomerIdFromPayload(data);
    }
    if (pr.status === 422 || pr.status === 409) {
      let id = await polarGetCustomerByExternalId(env, uid);
      if (!id) id = await polarGetCustomerByEmail(env, em);
      if (id) return id;
    }
  } catch {
    /* fall through */
  }
  return null;
}

/** 既存 Polar Customer に external_id / email を揃える（Checkout で email 固定に必要）。 */
async function polarPatchCustomerLink(env, polarCustomerId, externalId, email) {
  const oat = polarOat(env);
  const pid = (polarCustomerId || '').trim();
  const ext = (externalId || '').trim();
  const em = (email || '').trim();
  if (!oat || !UUID_RE.test(pid) || !ext) return;
  const patch = { external_id: ext };
  if (em) patch.email = em;
  try {
    await fetch(`${POLAR_API_ORIGIN}/v1/customers/${encodeURIComponent(pid)}`, {
      method: 'PATCH',
      headers: {
        Authorization: `Bearer ${oat}`,
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(patch),
    });
  } catch {
    /* non-fatal */
  }
}

/** Polar Customer を解決し D1 にキャッシュ。Checkout の customer_id で email を固定する。 */
async function ensurePolarCustomerId(env, user) {
  const uid = user && user.id ? String(user.id).trim() : '';
  const em = user && user.email ? String(user.email).trim() : '';
  if (!uid) return null;

  const stored = user && user.polar_customer_id ? String(user.polar_customer_id).trim() : '';
  if (UUID_RE.test(stored)) {
    if (await polarGetCustomerById(env, stored)) return stored;
    await clearPolarCustomerId(env, uid);
  }

  let id = await polarGetCustomerByExternalId(env, uid);
  if (!id) id = await polarCreateCustomerRecord(env, user);
  if (!id && em) id = await polarGetCustomerByEmail(env, em);
  if (id) {
    if (em) await polarPatchCustomerLink(env, id, uid, em);
    await persistPolarCustomerIdIfEmpty(env, uid, id);
  }
  return id;
}

async function fetchPolarSubscriptionProductIds(env) {
  const oat = polarOat(env);
  if (!oat) return [];
  try {
    const u = new URL(`${POLAR_API_ORIGIN}/v1/products/`);
    u.searchParams.set('limit', '100');
    u.searchParams.set('is_archived', 'false');
    const orgId = (env.POLAR_ORGANIZATION_ID || '').trim();
    if (UUID_RE.test(orgId)) u.searchParams.set('organization_id', orgId);
    const gr = await fetch(u.toString(), {
      method: 'GET',
      headers: { Authorization: `Bearer ${oat}`, Accept: 'application/json' },
    });
    if (!gr.ok) return [];
    const data = await gr.json();
    const items = data && Array.isArray(data.items) ? data.items : [];
    return items
      .filter((p) => {
        if (!p || p.id == null) return false;
        if (p.is_recurring === true) return true;
        if (String(p.type || '').toLowerCase() === 'subscription') return true;
        if (p.recurring_interval) return true;
        return false;
      })
      .map((p) => String(p.id).trim())
      .filter((id) => UUID_RE.test(id));
  } catch {
    return [];
  }
}

async function resolvePolarCheckoutProductIds(env, checkoutBase) {
  const fromEnv = parseEnvPolarCheckoutProductIds(env);
  if (fromEnv.length) return fromEnv;

  if (checkoutBase.startsWith('https://')) {
    const fromList = await fetchCheckoutLinkRowByBuyUrl(env, checkoutBase);
    if (fromList) {
      const pids = productIdsFromCheckoutLinkRow(fromList);
      if (pids.length) return pids;
    }
  }

  return fetchPolarSubscriptionProductIds(env);
}

/**
 * デスクトップ Upgrade 専用: Checkout Session URL のみ（Checkout Link フォールバックなし）。
 */
async function resolvePolarCheckoutSessionUrlOnly(env, user, clientIp) {
  const checkoutBase = (env.POLAR_CHECKOUT_URL || '').trim();
  const landingRaw = (env.VOXERA_LANDING_URL || '').trim();
  const landing = landingRaw.startsWith('https://') ? landingRaw.replace(/\/$/, '') : '';
  const oat = polarOat(env);
  if (!landing) {
    return { ok: false, message: 'VOXERA_LANDING_URL is not configured on the Worker.' };
  }
  if (!oat) {
    return { ok: false, message: 'POLAR_ORGANIZATION_ACCESS_TOKEN is not configured on the Worker.' };
  }

  const productIds = await resolvePolarCheckoutProductIds(env, checkoutBase);
  if (!productIds.length) {
    return {
      ok: false,
      message:
        'No Polar product IDs found. Set POLAR_CHECKOUT_PRODUCT_ID on the Worker, or add OAT scopes checkout_links:read and products:read.',
    };
  }

  let linkRow = null;
  if (checkoutBase.startsWith('https://')) {
    linkRow = await fetchCheckoutLinkRowByBuyUrl(env, checkoutBase);
  }
  const bodyBase = linkRow
    ? checkoutPostBodyFromLinkRow(linkRow, productIds)
    : { products: productIds };

  const created = await polarCheckoutSession(env, user, bodyBase, clientIp, { requireCustomer: true });
  if (created.url && isPolarCheckoutSessionUrl(created.url)) {
    return { ok: true, url: created.url };
  }

  let message = 'Polar checkout session could not be created.';
  if (!created.polarCustomerId) {
    message =
      'Could not link your account to a Polar customer (OAT needs customers:read and customers:write).';
  } else if (created.polarStatus === 403) {
    message =
      'Polar API returned 403. OAT needs customers:read, customers:write, and checkouts:write.';
  } else if (created.polarStatus === 401) {
    message = 'Polar API returned 401. Check POLAR_ORGANIZATION_ACCESS_TOKEN on the Worker.';
  } else if (created.polarDetail) {
    message = `Polar checkout error (HTTP ${created.polarStatus || '?'}): ${created.polarDetail}`;
  } else if (created.url && !isPolarCheckoutSessionUrl(created.url)) {
    message = 'Polar returned a checkout link URL instead of a session.';
  }
  return {
    ok: false,
    message,
    polar_status: created.polarStatus ?? null,
    polar_detail: created.polarDetail ?? null,
  };
}

async function polarPostCheckout(oat, body) {
  try {
    const pr = await fetch(`${POLAR_API_ORIGIN}/v1/checkouts/`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${oat}`,
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(body),
    });
    const txt = await pr.text();
    if (!pr.ok) {
      let polarDetail = txt.slice(0, 800);
      try {
        const ej = JSON.parse(txt);
        if (ej.detail != null) {
          polarDetail =
            typeof ej.detail === 'string' ? ej.detail : JSON.stringify(ej.detail).slice(0, 800);
        } else if (ej.error) {
          polarDetail = String(ej.error).slice(0, 800);
        } else if (ej.message) {
          polarDetail = String(ej.message).slice(0, 800);
        }
      } catch {
        /* keep txt slice */
      }
      return { url: null, polarStatus: pr.status, polarDetail };
    }
    let data;
    try {
      data = JSON.parse(txt);
    } catch {
      return { url: null, polarStatus: pr.status, polarDetail: 'invalid JSON from Polar' };
    }
    const co = data && data.checkout && typeof data.checkout === 'object' ? data.checkout : data;
    const checkoutUrl = co && (co.url || co.checkout_url);
    if (checkoutUrl && typeof checkoutUrl === 'string' && checkoutUrl.startsWith('https://')) {
      return { url: checkoutUrl, polarStatus: pr.status, polarDetail: '' };
    }
    return { url: null, polarStatus: pr.status, polarDetail: 'Polar response had no checkout URL' };
  } catch (e) {
    return { url: null, polarStatus: 0, polarDetail: String(e).slice(0, 300) };
  }
}

async function polarCheckoutSession(env, user, bodyBase, clientIp, options = {}) {
  const requireCustomer = options.requireCustomer === true;
  const landingRaw = (env.VOXERA_LANDING_URL || '').trim();
  const landing = landingRaw.startsWith('https://') ? landingRaw.replace(/\/$/, '') : '';
  const oat = polarOat(env);
  if (!landing || !oat) {
    return { url: null, polarStatus: 0, polarDetail: 'missing landing or OAT', polarCustomerId: null };
  }

  const polarCustomerId = await ensurePolarCustomerId(env, user);
  if (requireCustomer && !polarCustomerId) {
    return {
      url: null,
      polarStatus: 0,
      polarDetail: 'Polar customer could not be created or resolved',
      polarCustomerId: null,
    };
  }

  const uid = user && user.id ? String(user.id).trim() : '';
  const body = {
    ...bodyBase,
    return_url: `${landing}/`,
    success_url: `${landing}/?checkout_id={CHECKOUT_ID}`,
  };
  if (polarCustomerId) {
    body.customer_id = polarCustomerId;
    if (uid) body.external_customer_id = uid;
  } else if (uid) {
    body.external_customer_id = uid;
  }
  if (uid) {
    const prev = body.metadata && typeof body.metadata === 'object' ? body.metadata : {};
    body.metadata = { ...prev, reference_id: uid, voxera_user_id: uid };
  }
  const ip = (clientIp || '').trim();
  if (ip) body.customer_ip_address = ip;

  const result = await polarPostCheckout(oat, body);
  return { ...result, polarCustomerId };
}

async function polarCheckoutSessionUrl(env, user, bodyBase, clientIp) {
  return (await polarCheckoutSession(env, user, bodyBase, clientIp)).url || null;
}

/** POLAR_CHECKOUT_URL に一致する Checkout Link を一覧から取得（polar_cl_… は UUID GET 不可のため） */
async function fetchCheckoutLinkRowByBuyUrl(env, checkoutBase) {
  const oat = (env.POLAR_ORGANIZATION_ACCESS_TOKEN || env.POLAR_ACCESS_TOKEN || '').trim();
  if (!oat || !checkoutBase.startsWith('https://')) return null;

  const orgId = (env.POLAR_ORGANIZATION_ID || '').trim();
  let page = 1;
  let maxPage = 1;

  try {
    do {
      const u = new URL(`${POLAR_API_ORIGIN}/v1/checkout-links/`);
      u.searchParams.set('limit', '100');
      u.searchParams.set('page', String(page));
      if (UUID_RE.test(orgId)) u.searchParams.set('organization_id', orgId);

      const gr = await fetch(u.toString(), {
        method: 'GET',
        headers: {
          Authorization: `Bearer ${oat}`,
          Accept: 'application/json',
        },
      });
      if (!gr.ok) return null;
      let data;
      try {
        data = await gr.json();
      } catch {
        return null;
      }
      const items = data && Array.isArray(data.items) ? data.items : [];
      for (const item of items) {
        if (item && typeof item.url === 'string' && polarBuyUrlsMatch(item.url, checkoutBase)) {
          return item;
        }
      }
      const pag = data && data.pagination;
      maxPage = pag && typeof pag.max_page === 'number' ? pag.max_page : page;
      page += 1;
    } while (page <= maxPage && page <= 15);
  } catch {
    return null;
  }
  return null;
}

async function fetchCheckoutLinkRowById(env, linkId) {
  const oat = (env.POLAR_ORGANIZATION_ACCESS_TOKEN || env.POLAR_ACCESS_TOKEN || '').trim();
  if (!oat || !UUID_RE.test(linkId)) return null;
  try {
    const gr = await fetch(`${POLAR_API_ORIGIN}/v1/checkout-links/${encodeURIComponent(linkId)}`, {
      method: 'GET',
      headers: {
        Authorization: `Bearer ${oat}`,
        Accept: 'application/json',
      },
    });
    if (!gr.ok) return null;
    let linkJson;
    try {
      linkJson = await gr.json();
    } catch {
      return null;
    }
    return linkJson && typeof linkJson === 'object' && linkJson.checkout_link && typeof linkJson.checkout_link === 'object'
      ? linkJson.checkout_link
      : linkJson;
  } catch {
    return null;
  }
}

function checkoutPostBodyFromLinkRow(linkRow, productIds) {
  const body = { products: productIds };
  if (linkRow && linkRow.discount_id && String(linkRow.discount_id).trim()) {
    body.discount_id = String(linkRow.discount_id).trim();
  }
  if (linkRow && typeof linkRow.allow_discount_codes === 'boolean') {
    body.allow_discount_codes = linkRow.allow_discount_codes;
  }
  if (linkRow && typeof linkRow.require_billing_address === 'boolean') {
    body.require_billing_address = linkRow.require_billing_address;
  }
  return body;
}

/** LP OAuth 後: API でチェックアウトセッションを作り LP に戻す。失敗時は共有 Checkout Link URL。 */
async function resolvePolarWebCheckoutUrl(env, user, clientIp) {
  const checkoutBase = (env.POLAR_CHECKOUT_URL || '').trim();
  if (!checkoutBase.startsWith('https://')) return null;

  const landingRaw = (env.VOXERA_LANDING_URL || '').trim();
  const landing = landingRaw.startsWith('https://') ? landingRaw.replace(/\/$/, '') : '';
  const oat = (env.POLAR_ORGANIZATION_ACCESS_TOKEN || env.POLAR_ACCESS_TOKEN || '').trim();

  const fallback = () => buildPolarCheckoutUrlWithUser(checkoutBase, user);

  if (!landing || !oat) {
    return fallback();
  }

  const fromEnvIds = parseEnvPolarCheckoutProductIds(env);
  if (fromEnvIds.length) {
    const url = await polarCheckoutSessionUrl(env, user, { products: fromEnvIds }, clientIp);
    if (url) return url;
  }

  const fromList = await fetchCheckoutLinkRowByBuyUrl(env, checkoutBase);
  if (fromList) {
    const pids = productIdsFromCheckoutLinkRow(fromList);
    if (pids.length) {
      const url = await polarCheckoutSessionUrl(
        env,
        user,
        checkoutPostBodyFromLinkRow(fromList, pids),
        clientIp
      );
      if (url) return url;
    }
  }

  const configuredLinkId = (env.POLAR_CHECKOUT_LINK_ID || '').trim();
  const parsedId = parsePolarCheckoutLinkIdFromBuyUrl(checkoutBase);
  const idForGet = UUID_RE.test(configuredLinkId)
    ? configuredLinkId
    : UUID_RE.test(parsedId)
      ? parsedId
      : '';
  if (idForGet) {
    const linkRow = await fetchCheckoutLinkRowById(env, idForGet);
    if (linkRow) {
      const pids = productIdsFromCheckoutLinkRow(linkRow);
      if (pids.length) {
        const url = await polarCheckoutSessionUrl(
          env,
          user,
          checkoutPostBodyFromLinkRow(linkRow, pids),
          clientIp
        );
        if (url) return url;
      }
    }
  }

  return fallback();
}

function buildPolarCheckoutUrlWithUser(checkoutBase, user) {
  let u;
  try {
    u = new URL(checkoutBase);
  } catch {
    return null;
  }
  const uid = user && user.id ? String(user.id).trim() : '';
  const em = user && user.email ? String(user.email).trim() : '';
  if (uid) {
    u.searchParams.set('reference_id', uid);
    u.searchParams.set('external_customer_id', uid);
  }
  if (em) u.searchParams.set('customerEmail', em);
  return u.toString();
}

/**
 * GET /auth/google/web-callback
 * 公式サイト等「Upgrade to Pro」用: Google 認可後にセッションを発行。
 * plan_type が pro の場合は Polar Customer Session（アプリの Manage plan と同じ事前認証ポータル）へ 302。
 * それ以外は Polar チェックアウトへ 302。
 * start 時の redirect_uri は本 URL と完全一致させること（Google Console に登録）。
 */
async function handleGoogleWebCallback(request, env) {
  const url = new URL(request.url);
  const gErr = url.searchParams.get('error');
  if (gErr) {
    return htmlAuthCallbackError(
      'Sign-in cancelled',
      'Google sign-in did not complete. Close this tab and try Upgrade to Pro again from the Voxera website.',
      400,
      env,
    );
  }
  const code = (url.searchParams.get('code') || '').trim();
  const state = (url.searchParams.get('state') || '').trim();
  if (!code || !state) {
    return htmlAuthCallbackError(
      'Sign-in incomplete',
      'Missing authorization code. Open the Voxera site and start checkout again from the pricing section.',
      400,
      env,
    );
  }
  const redirectUri = `${url.origin}${PATH_AUTH_GOOGLE_WEB_CALLBACK}`;
  const innerReq = new Request('https://internal/auth/google/exchange', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code, state, redirect_uri: redirectUri }),
  });
  const res = await exchangeGoogleCodeForSession(innerReq, env);
  if (!res.ok) {
    let hint = '';
    try {
      const j = await res.json();
      hint = (j && (j.hint || j.error)) || '';
    } catch {
      hint = '';
    }
    return htmlAuthCallbackError(
      'Sign-in failed',
      hint || 'Could not verify your Google account. Try again, or sign in from the Voxera app and upgrade under Settings → Account.',
      res.status >= 400 && res.status < 600 ? res.status : 502,
      env,
    );
  }
  let data;
  try {
    data = await res.json();
  } catch {
    return htmlAuthCallbackError('Sign-in error', 'Unexpected server response.', 502, env);
  }
  const user = data && data.user;
  const planType = String((user && user.plan_type) || '').toLowerCase();
  if (planType === 'pro' && user && user.id) {
    const fullUser = await getUserById(env, user.id);
    if (fullUser) {
      const out = await polarPortalSessionOutcome(env, fullUser);
      if (out.success) {
        return Response.redirect(out.url, 302);
      }
      const stored = (fullUser.customer_portal_url || '').trim();
      if (stored) {
        return Response.redirect(stored, 302);
      }
      if (out.fallbackUrl) {
        return Response.redirect(out.fallbackUrl, 302);
      }
    }
    return htmlAuthCallbackError(
      'Subscription management unavailable',
      'We could not open your customer portal. Use the Voxera app: Settings → Account → Manage plan.',
      503,
      env,
    );
  }

  const polarUrl = await resolvePolarWebCheckoutUrl(env, user);
  if (!polarUrl) {
    return htmlAuthCallbackError(
      'Checkout unavailable',
      'Billing URL is not configured on the server. Upgrade from the Voxera desktop app (Settings → Account) instead.',
      503,
      env,
    );
  }
  return Response.redirect(polarUrl, 302);
}

/** セッショントークンから user_id を取得する。 */
async function authenticateSession(request, env) {
  const auth = request.headers.get('Authorization') || '';
  if (!auth.startsWith('Bearer ')) return null;
  const token = auth.slice(7).trim();
  return authenticateSessionToken(token, env);
}

/** セッショントークン文字列から user_id を取得する。 */
async function authenticateSessionToken(token, env) {
  if (!token) return null;

  const key = `sess:${token}`;
  try {
    const userId = await env.LICENSE_CACHE.get(key);
    return userId || null;
  } catch {
    return null;
  }
}

/** ランダムなセッショントークンを生成し、KV に保存する。 */
async function createSessionToken(env, userId) {
  const random = crypto.getRandomValues(new Uint8Array(32));
  const token = [...random].map((b) => b.toString(16).padStart(2, '0')).join('');
  const key = `sess:${token}`;
  try {
    // 30 日間有効なセッション
    await env.LICENSE_CACHE.put(key, userId, { expirationTtl: 60 * 60 * 24 * 30 });
  } catch {
    // KV 障害時は短命なインメモリセッションにフォールバックできないので、そのまま返す
  }
  return token;
}

/** users テーブルからユーザーを取得 or 作成する。 */
async function getOrCreateUser(env, { provider, providerUserId, email, emailVerified }) {
  const now = new Date().toISOString();
  const planTypeDefault = 'free';

  try {
    const existing = await env.DB.prepare(
      'SELECT id, email, plan_type FROM users WHERE auth_provider = ? AND provider_user_id = ?'
    )
      .bind(provider, providerUserId)
      .first();

    if (existing) {
      return {
        id: existing.id,
        email: existing.email,
        plan_type: existing.plan_type || planTypeDefault,
      };
    }

    const userId = crypto.randomUUID();
    const domFromNow = parseInt(String(now).slice(8, 10), 10) || 1;
    await env.DB.prepare(
      `INSERT INTO users (id, email, email_verified, auth_provider, provider_user_id, plan_type, created_at, updated_at, usage_quota_day_of_month)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`
    )
      .bind(
        userId,
        email,
        emailVerified ? 1 : 0,
        provider,
        providerUserId,
        planTypeDefault,
        now,
        now,
        domFromNow,
      )
      .run();

    return {
      id: userId,
      email,
      plan_type: planTypeDefault,
    };
  } catch (e) {
    // DB エラー時は匿名の一時ユーザーとして扱う（フォールバック）
    const fallbackId = `anon-${provider}-${providerUserId}`;
    return {
      id: fallbackId,
      email,
      plan_type: planTypeDefault,
    };
  }
}

/** user_id からユーザー情報を取得する。存在しない場合は null を返す。 */
async function getUserById(env, userId) {
  try {
    const row = await env.DB.prepare(
      `SELECT
         id,
         email,
         plan_type,
         subscription_status,
         subscription_variant_id,
         subscription_renews_at,
         subscription_ends_at,
         customer_portal_url,
         polar_customer_id,
         last_billing_event,
         created_at,
         usage_quota_day_of_month
       FROM users
       WHERE id = ?`
    )
      .bind(userId)
      .first();
    if (!row) return null;
    let dom = row.usage_quota_day_of_month;
    if (dom == null || dom === '') {
      const ca = row.created_at || '';
      const dpart = typeof ca === 'string' && ca.length >= 10 ? ca.slice(8, 10) : '01';
      dom = parseInt(dpart, 10) || 1;
    } else {
      dom = parseInt(String(dom), 10) || 1;
    }
    if (dom < 1) dom = 1;
    if (dom > 31) dom = 31;
    return {
      id: row.id,
      email: row.email,
      plan_type: row.plan_type || 'free',
      subscription_status: row.subscription_status || null,
      subscription_variant_id: row.subscription_variant_id || null,
      subscription_renews_at: row.subscription_renews_at || null,
      subscription_ends_at: row.subscription_ends_at || null,
      customer_portal_url: row.customer_portal_url || null,
      polar_customer_id: row.polar_customer_id || null,
      last_billing_event: row.last_billing_event || null,
      created_at: row.created_at || null,
      usage_quota_day_of_month: dom,
    };
  } catch {
    return null;
  }
}

// ------------------------------
// user_settings 同期
// ------------------------------

async function getUserSettings(userId, env) {
  try {
    const row = await env.DB.prepare(
      'SELECT data, version, updated_at FROM user_settings WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (!row) {
      return json(200, {
        version: 0,
        data: null,
      });
    }

    let data;
    try {
      data = JSON.parse(row.data);
    } catch {
      data = null;
    }

    return json(200, {
      version: row.version,
      updated_at: row.updated_at,
      data,
    });
  } catch {
    return json(500, { error: 'Failed to load settings' });
  }
}

// ---------------------------------------------------------------------------
// 小ユーティリティ
// ---------------------------------------------------------------------------
function base64UrlEncode(uint8) {
  let str = '';
  for (let i = 0; i < uint8.length; i++) str += String.fromCharCode(uint8[i]);
  return btoa(str).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

async function sha256Base64Url(text) {
  const data = new TextEncoder().encode(text);
  const digest = await crypto.subtle.digest('SHA-256', data);
  return base64UrlEncode(new Uint8Array(digest));
}

async function updateUserSettings(userId, request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const clientVersion = typeof body.version === 'number' ? body.version : 0;
  const data = body.data;

  if (data === undefined) {
    return json(400, { error: 'data is required' });
  }

  const serialized = JSON.stringify(data);
  const now = new Date().toISOString();

  try {
    const existing = await env.DB.prepare(
      'SELECT version FROM user_settings WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (existing && typeof existing.version === 'number' && clientVersion < existing.version) {
      return json(409, {
        error: 'Version conflict',
        current_version: existing.version,
      });
    }

    const nextVersion = (existing && existing.version + 1) || 1;

    await env.DB.prepare(
      `INSERT INTO user_settings (user_id, data, version, updated_at)
       VALUES (?, ?, ?, ?)
       ON CONFLICT(user_id) DO UPDATE SET
         data = excluded.data,
         version = excluded.version,
         updated_at = excluded.updated_at`
    )
      .bind(userId, serialized, nextVersion, now)
      .run();

    return json(200, {
      version: nextVersion,
      updated_at: now,
    });
  } catch {
    return json(500, { error: 'Failed to update settings' });
  }
}

// ------------------------------
// user_dictionary 同期
// ------------------------------

async function getUserDictionary(userId, env) {
  try {
    const row = await env.DB.prepare(
      'SELECT data, version, updated_at FROM user_dictionary WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (!row) {
      return json(200, { version: 0, data: null });
    }

    let data;
    try {
      data = JSON.parse(row.data);
    } catch {
      data = null;
    }

    return json(200, {
      version: row.version,
      updated_at: row.updated_at,
      data,
    });
  } catch {
    return json(500, { error: 'Failed to load dictionary' });
  }
}

async function updateUserDictionary(userId, request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const clientVersion = typeof body.version === 'number' ? body.version : 0;
  const data = body.data;

  if (data === undefined || data === null || typeof data !== 'object' || Array.isArray(data)) {
    return json(400, { error: 'data must be a JSON object' });
  }
  if (data.recognition_words != null && !Array.isArray(data.recognition_words)) {
    return json(400, { error: 'recognition_words must be an array' });
  }

  const payload = {
    recognition_words: Array.isArray(data.recognition_words) ? data.recognition_words : [],
  };
  const serialized = JSON.stringify(payload);
  const now = new Date().toISOString();

  try {
    const existing = await env.DB.prepare(
      'SELECT version FROM user_dictionary WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (existing && typeof existing.version === 'number' && clientVersion < existing.version) {
      return json(409, {
        error: 'Version conflict',
        current_version: existing.version,
      });
    }

    const nextVersion = (existing && existing.version + 1) || 1;

    await env.DB.prepare(
      `INSERT INTO user_dictionary (user_id, data, version, updated_at)
       VALUES (?, ?, ?, ?)
       ON CONFLICT(user_id) DO UPDATE SET
         data = excluded.data,
         version = excluded.version,
         updated_at = excluded.updated_at`
    )
      .bind(userId, serialized, nextVersion, now)
      .run();

    return json(200, { version: nextVersion, updated_at: now });
  } catch {
    return json(500, { error: 'Failed to update dictionary' });
  }
}

// ------------------------------
// user_history 同期
// ------------------------------

async function getUserHistory(userId, env) {
  try {
    const row = await env.DB.prepare(
      'SELECT data, version, updated_at FROM user_history WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (!row) {
      return json(200, { version: 0, data: null });
    }

    let data;
    try {
      data = JSON.parse(row.data);
    } catch {
      data = null;
    }

    return json(200, {
      version: row.version,
      updated_at: row.updated_at,
      data,
    });
  } catch {
    return json(500, { error: 'Failed to load history' });
  }
}

async function updateUserHistory(userId, request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const clientVersion = typeof body.version === 'number' ? body.version : 0;
  let data = body.data;

  if (!Array.isArray(data)) {
    return json(400, { error: 'data must be a JSON array' });
  }

  if (data.length > MAX_HISTORY_ENTRIES) {
    data = data.slice(-MAX_HISTORY_ENTRIES);
  }

  const serialized = JSON.stringify(data);
  if (serialized.length > 900000) {
    return json(413, { error: 'History payload too large' });
  }

  const now = new Date().toISOString();

  try {
    const existing = await env.DB.prepare(
      'SELECT version FROM user_history WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (existing && typeof existing.version === 'number' && clientVersion < existing.version) {
      return json(409, {
        error: 'Version conflict',
        current_version: existing.version,
      });
    }

    const nextVersion = (existing && existing.version + 1) || 1;

    await env.DB.prepare(
      `INSERT INTO user_history (user_id, data, version, updated_at)
       VALUES (?, ?, ?, ?)
       ON CONFLICT(user_id) DO UPDATE SET
         data = excluded.data,
         version = excluded.version,
         updated_at = excluded.updated_at`
    )
      .bind(userId, serialized, nextVersion, now)
      .run();

    return json(200, { version: nextVersion, updated_at: now });
  } catch {
    return json(500, { error: 'Failed to update history' });
  }
}

// ------------------------------
// user_custom_instructions 同期
// ------------------------------

async function getUserCustomInstructions(userId, env) {
  try {
    const row = await env.DB.prepare(
      'SELECT data, version, updated_at FROM user_custom_instructions WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (!row) {
      return json(200, { version: 0, data: null });
    }

    let data;
    try {
      data = JSON.parse(row.data);
    } catch {
      data = null;
    }

    return json(200, {
      version: row.version,
      updated_at: row.updated_at,
      data,
    });
  } catch {
    return json(500, { error: 'Failed to load custom instructions' });
  }
}

async function updateUserCustomInstructions(userId, request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const clientVersion = typeof body.version === 'number' ? body.version : 0;
  const data = body.data;

  if (data === undefined || data === null || typeof data !== 'object' || Array.isArray(data)) {
    return json(400, { error: 'data must be a JSON object' });
  }

  const serialized = JSON.stringify(data);
  if (serialized.length > 500000) {
    return json(413, { error: 'Custom instructions payload too large' });
  }

  const now = new Date().toISOString();

  try {
    const existing = await env.DB.prepare(
      'SELECT version FROM user_custom_instructions WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (existing && typeof existing.version === 'number' && clientVersion < existing.version) {
      return json(409, {
        error: 'Version conflict',
        current_version: existing.version,
      });
    }

    const nextVersion = (existing && existing.version + 1) || 1;

    await env.DB.prepare(
      `INSERT INTO user_custom_instructions (user_id, data, version, updated_at)
       VALUES (?, ?, ?, ?)
       ON CONFLICT(user_id) DO UPDATE SET
         data = excluded.data,
         version = excluded.version,
         updated_at = excluded.updated_at`
    )
      .bind(userId, serialized, nextVersion, now)
      .run();

    return json(200, { version: nextVersion, updated_at: now });
  } catch {
    return json(500, { error: 'Failed to update custom instructions' });
  }
}

// ------------------------------
// user_usage（Free ワードクォータ等・JSON blob）
// ------------------------------

async function getUserUsage(userId, env) {
  try {
    const row = await env.DB.prepare(
      'SELECT data, version, updated_at FROM user_usage WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (!row) {
      return json(200, { version: 0, data: null });
    }

    let data;
    try {
      data = JSON.parse(row.data);
    } catch {
      data = null;
    }

    return json(200, {
      version: row.version,
      updated_at: row.updated_at,
      data,
    });
  } catch {
    return json(500, { error: 'Failed to load usage' });
  }
}

async function updateUserUsage(userId, request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return json(400, { error: 'Invalid JSON body' });
  }

  const clientVersion = typeof body.version === 'number' ? body.version : 0;
  const data = body.data;

  if (data === undefined || data === null || typeof data !== 'object' || Array.isArray(data)) {
    return json(400, { error: 'data must be a JSON object' });
  }

  const serialized = JSON.stringify(data);
  if (serialized.length > 32000) {
    return json(413, { error: 'Usage payload too large' });
  }

  const now = new Date().toISOString();

  try {
    const existing = await env.DB.prepare(
      'SELECT version FROM user_usage WHERE user_id = ?'
    )
      .bind(userId)
      .first();

    if (existing && typeof existing.version === 'number' && clientVersion < existing.version) {
      return json(409, {
        error: 'Version conflict',
        current_version: existing.version,
      });
    }

    const nextVersion = (existing && existing.version + 1) || 1;

    await env.DB.prepare(
      `INSERT INTO user_usage (user_id, data, version, updated_at)
       VALUES (?, ?, ?, ?)
       ON CONFLICT(user_id) DO UPDATE SET
         data = excluded.data,
         version = excluded.version,
         updated_at = excluded.updated_at`
    )
      .bind(userId, serialized, nextVersion, now)
      .run();

    return json(200, { version: nextVersion, updated_at: now });
  } catch {
    return json(500, { error: 'Failed to update usage' });
  }
}

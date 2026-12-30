/** Groq / OpenAI reverse proxy, rate limits, and ops usage dashboard. */

import {
  CORS_HEADERS,
  FREE_RATE_LIMIT,
  GLOBAL_GROQ_RPM_DEFAULT,
  GLOBAL_OPENAI_RPM_DEFAULT,
  GROQ_UPSTREAM,
  OPENAI_UPSTREAM,
  PATH_CHAT,
  PATH_PIPELINE,
  PATH_TRANSCRIPTION,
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
  currentUsageMonth,
  estimateGroqAudioSecondsFromContentLength,
  listApiUsageMonthlyForMonth,
  normalizeUsageMonthParam,
  scheduleUsageRecord,
  summarizeApiUsageMonthlyForMonth,
  isUpstashRateLimitConfigured,
  upstashRateAllow,
} from './usage.js';
import {
  hasOpsAlertChannel,
  postOpsAlert,
} from './alerts.js';
import {
  json,
  escapeHtmlForOps,
} from './http.js';


// ---------------------------------------------------------------------------
// パイプライン: Groq 転写 → OpenAI 校正 を Worker 内で直結
// ---------------------------------------------------------------------------

export function parseApiKeyList(env, multiBinding, singleBinding) {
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


export function pickKeyIndex(seed, n) {
  if (n <= 1) return 0;
  let h = 0;
  const s = String(seed);
  for (let i = 0; i < s.length; i++) {
    h = (Math.imul(31, h) + s.charCodeAt(i)) | 0;
  }
  return Math.abs(h) % n;
}


export function parseEnvInt(val, defaultVal) {
  const n = parseInt(String(val ?? '').trim(), 10);
  return Number.isFinite(n) ? n : defaultVal;
}


export function isKvRateFailOpen(env) {
  const v = String(env.RATE_LIMIT_KV_FAIL_OPEN ?? RATE_LIMIT_KV_FAIL_OPEN_DEFAULT).toLowerCase();
  return v !== 'false' && v !== '0' && v !== 'no';
}


export function validateProxyContentType(pathname, contentType) {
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


export function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}


export function upstreamRetryDelay(attempt) {
  return Math.min(
    UPSTREAM_BASE_DELAY_MS * 2 ** attempt + Math.floor(Math.random() * 250),
    UPSTREAM_MAX_DELAY_MS,
  );
}


export function isUpstreamRetriableStatus(status) {
  return status === 429 || status === 502 || status === 503;
}


export function mergeCorsHeaders(resp) {
  const respHeaders = new Headers(resp.headers);
  for (const [k, v] of Object.entries(CORS_HEADERS)) respHeaders.set(k, v);
  return respHeaders;
}


// ---------------------------------------------------------------------------
// 429 集計 → Discord（上流・グローバル上限のみ）
// ---------------------------------------------------------------------------

export function has429AlertConfigured(env) {
  return hasOpsAlertChannel(env);
}


export function schedule429Alert(env, ctx, tag) {
  if (!has429AlertConfigured(env)) return;
  const run = () => recordAndMaybeFire429Alert(env, tag);
  if (ctx && typeof ctx.waitUntil === 'function') {
    ctx.waitUntil(run());
  } else {
    run();
  }
}


export async function dispatch429Alerts(env, payload) {
  await postOpsAlert(env, payload.text, {
    alert: 'http_429_threshold',
    latest_tag: payload.latest_tag,
    count_in_window: payload.count_in_window,
    window_minutes: payload.window_minutes,
    threshold: payload.threshold,
    ts: payload.ts,
  });
}


export async function recordAndMaybeFire429Alert(env, latestTag) {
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
export async function fetchUpstreamPostWithRetry(fullUrl, request, apiKeys, seed, buildHeaders, env, ctx, providerTag) {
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


export async function fetchOpenAiJsonWithRetry(url, apiKeys, seed, jsonBody, env, ctx) {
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
export function truthyHeader(v) {
  const s = String(v ?? '').trim().toLowerCase();
  return s === '1' || s === 'true' || s === 'yes';
}


export async function handlePipeline(request, env, groqKeys, openaiKeys, rateSeed, ctx, opts) {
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
export async function proxyUpstream(request, url, env, upstream, apiKeys, seed, ctx) {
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

export async function checkProRateLimit(userId, env) {
  const minute = Math.floor(Date.now() / 60000);
  if (isUpstashRateLimitConfigured(env)) {
    return upstashRateAllow(env, `vox:pro:${userId}:${minute}`, PRO_RATE_LIMIT, 120);
  }
  return _checkRate(`rate:pro:${userId}`, PRO_RATE_LIMIT, env);
}


export async function checkFreeRateLimit(ip, env) {
  const minute = Math.floor(Date.now() / 60000);
  if (isUpstashRateLimitConfigured(env)) {
    return upstashRateAllow(env, `vox:free:${ip}:${minute}`, FREE_RATE_LIMIT, 120);
  }
  return _checkRate(`rate:free:${ip}`, FREE_RATE_LIMIT, env);
}


export async function checkProIpRateLimit(ip, env) {
  const minute = Math.floor(Date.now() / 60000);
  if (isUpstashRateLimitConfigured(env)) {
    return upstashRateAllow(env, `vox:proip:${ip}:${minute}`, PRO_IP_RATE_LIMIT, 120);
  }
  return _checkRate(`rate:proip:${ip}`, PRO_IP_RATE_LIMIT, env);
}


export async function checkGlobalGroqRate(env) {
  const limit = parseEnvInt(env.GLOBAL_GROQ_RPM, GLOBAL_GROQ_RPM_DEFAULT);
  if (limit <= 0) return true;
  const minute = Math.floor(Date.now() / 60000);
  if (isUpstashRateLimitConfigured(env)) {
    return upstashRateAllow(env, `vox:global:groq:${minute}`, limit, 120);
  }
  return _checkRate('rate:global:groq', limit, env);
}


export async function checkGlobalOpenaiRate(env) {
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
export async function _checkRate(rateKey, limit, env) {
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


export function adjacentUsageMonth(monthStr, delta) {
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
export function checkOpsAuthRequest(request, secret) {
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
export async function handleOpsUsageDashboard(request, env, url) {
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

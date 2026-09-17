/**
 * D1 月次利用量・Upstash レート補助・定期アラート（Discord Webhook）
 */

import { hasOpsAlertChannel, postOpsAlert } from './alerts.js';

export function currentUsageMonth() {
  return new Date().toISOString().slice(0, 7);
}

/** multipart 全体の Content-Length から 16kHz mono 16bit WAV 相当の秒数を粗推定（上限あり） */
export function estimateGroqAudioSecondsFromContentLength(contentLength) {
  const n = parseInt(String(contentLength || 0), 10);
  if (!Number.isFinite(n) || n < 512) return 0;
  const payload = Math.max(0, n - 8192);
  return Math.min(7200, payload / 32000);
}

/**
 * URL・トークンが揃っているときだけ Redis でレート制限する（片方だけだと誤って無制限になり得るため KV にフォールバックしない）。
 */
export function isUpstashRateLimitConfigured(env) {
  const url = (env.UPSTASH_REDIS_REST_URL || '').trim();
  const token = (env.UPSTASH_REDIS_REST_TOKEN || '').trim();
  return Boolean(url && token);
}

/**
 * Upstash Redis REST: INCR + 初回のみ EXPIRE。limit 超過で false（呼び出し側は 429）。
 * 未設定時は true（スキップ）。
 */
export async function upstashRateAllow(env, key, limit, ttlSec = 120) {
  const url = (env.UPSTASH_REDIS_REST_URL || '').trim().replace(/\/$/, '');
  const token = (env.UPSTASH_REDIS_REST_TOKEN || '').trim();
  if (!url || !token) return true;
  try {
    const r = await fetch(url, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: JSON.stringify(['INCR', key]),
    });
    const j = await r.json();
    const n = parseInt(String(j.result != null ? j.result : ''), 10);
    if (!Number.isFinite(n)) return true;
    if (n === 1) {
      await fetch(url, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        body: JSON.stringify(['EXPIRE', key, String(ttlSec)]),
      });
    }
    return n <= limit;
  } catch {
    return true;
  }
}

export async function recordApiUsageDelta(env, billingKey, delta) {
  if (!billingKey || !env.DB) return;
  const month = currentUsageMonth();
  const now = new Date().toISOString();
  const ot = Math.max(0, parseInt(String(delta.openai_tokens || 0), 10) || 0);
  const orq = Math.max(0, parseInt(String(delta.openai_requests || 0), 10) || 0);
  const gs = Math.max(0, Number(delta.groq_seconds_est) || 0);
  const grq = Math.max(0, parseInt(String(delta.groq_requests || 0), 10) || 0);
  if (ot === 0 && orq === 0 && gs === 0 && grq === 0) return;
  try {
    await env.DB.prepare(
      `INSERT INTO api_usage_monthly (billing_key, month, openai_tokens, openai_requests, groq_audio_seconds_est, groq_requests, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, ?)
       ON CONFLICT(billing_key, month) DO UPDATE SET
         openai_tokens = openai_tokens + excluded.openai_tokens,
         openai_requests = openai_requests + excluded.openai_requests,
         groq_audio_seconds_est = groq_audio_seconds_est + excluded.groq_audio_seconds_est,
         groq_requests = groq_requests + excluded.groq_requests,
         updated_at = excluded.updated_at`
    )
      .bind(billingKey, month, ot, orq, gs, grq, now)
      .run();
  } catch {
    /* 未マイグレーション時 */
  }
}

export async function getApiUsageForBillingKey(env, billingKey) {
  if (!billingKey || !env.DB) return null;
  const month = currentUsageMonth();
  try {
    return await env.DB.prepare(
      `SELECT openai_tokens, openai_requests, groq_audio_seconds_est, groq_requests, updated_at, month
       FROM api_usage_monthly WHERE billing_key = ? AND month = ?`
    )
      .bind(billingKey, month)
      .first();
  } catch {
    return null;
  }
}

const MONTH_RE = /^\d{4}-\d{2}$/;

export function normalizeUsageMonthParam(s) {
  const t = String(s || '').trim();
  if (MONTH_RE.test(t)) return t;
  return currentUsageMonth();
}

/** 指定月の全 billing_key 行（集計・管理画面用）。users と JOIN して email / plan_type を付与。最大 500 件。 */
export async function listApiUsageMonthlyForMonth(env, month, limit = 200) {
  if (!env.DB) return [];
  const m = normalizeUsageMonthParam(month);
  const lim = Math.min(Math.max(parseInt(String(limit), 10) || 200, 1), 500);
  try {
    const res = await env.DB.prepare(
      `SELECT u.billing_key, u.month, u.openai_tokens, u.openai_requests,
              u.groq_audio_seconds_est, u.groq_requests, u.updated_at,
              usr.email AS user_email, usr.plan_type AS user_plan_type
       FROM api_usage_monthly u
       LEFT JOIN users usr ON usr.id = u.billing_key
       WHERE u.month = ?
       ORDER BY u.openai_tokens DESC, u.groq_requests DESC
       LIMIT ?`
    )
      .bind(m, lim)
      .all();
    return res.results || [];
  } catch {
    return [];
  }
}

/** 指定月の合計（行数・トークン・Groq 推定秒など） */
export async function summarizeApiUsageMonthlyForMonth(env, month) {
  if (!env.DB) return null;
  const m = normalizeUsageMonthParam(month);
  try {
    return await env.DB.prepare(
      `SELECT COUNT(*) AS n,
              COALESCE(SUM(openai_tokens), 0) AS sum_openai_tokens,
              COALESCE(SUM(openai_requests), 0) AS sum_openai_requests,
              COALESCE(SUM(groq_audio_seconds_est), 0) AS sum_groq_seconds_est,
              COALESCE(SUM(groq_requests), 0) AS sum_groq_requests
       FROM api_usage_monthly WHERE month = ?`
    )
      .bind(m)
      .first();
  } catch {
    return null;
  }
}

function parseEnvInt(val, defaultVal) {
  const n = parseInt(String(val ?? '').trim(), 10);
  return Number.isFinite(n) ? n : defaultVal;
}

function parseEnvFloat(val, defaultVal) {
  const n = parseFloat(String(val ?? '').trim());
  return Number.isFinite(n) ? n : defaultVal;
}

async function tryMonthlyAlertOnce(env, kvKey, text, meta) {
  if (!hasOpsAlertChannel(env)) return;
  try {
    if (await env.LICENSE_CACHE.get(kvKey)) return;
  } catch {
    /* 続行 */
  }
  const ok = await postOpsAlert(env, text, meta);
  if (ok) {
    try {
      await env.LICENSE_CACHE.put(kvKey, '1', { expirationTtl: 86400 * 40 });
    } catch {
      /* 続行 */
    }
  }
}

/** 当月の OpenAI トークン合計が閾値超え → Discord（月 1 回まで KV） */
async function runOpenAiMonthlyUsageDiscordAlert(env) {
  const threshold = parseEnvInt(env.USAGE_MONTHLY_TOKEN_ALERT_THRESHOLD, 0);
  if (threshold <= 0 || !env.DB) return;

  const month = currentUsageMonth();
  let row;
  try {
    row = await env.DB.prepare(
      `SELECT COALESCE(SUM(openai_tokens), 0) AS t FROM api_usage_monthly WHERE month = ?`
    )
      .bind(month)
      .first();
  } catch {
    return;
  }
  const t = parseInt(String(row?.t ?? 0), 10) || 0;
  if (t < threshold) return;

  const ck = `ops:usage:discord:openai:${month}`;
  await tryMonthlyAlertOnce(
    env,
    ck,
    `月次 OpenAI 利用アラート（${month}）\n全 billing_key の openai_tokens 合計が ${t.toLocaleString()}（閾値 ${threshold.toLocaleString()}）を超えました。`,
    { alert: 'usage_monthly_openai_tokens', month, total_tokens: t, threshold },
  );
}

/** 当月の Groq リクエスト合計が閾値超え → Discord（月 1 回） */
async function runGroqRequestsMonthlyDiscordAlert(env) {
  const threshold = parseEnvInt(env.USAGE_MONTHLY_GROQ_REQUESTS_ALERT_THRESHOLD, 0);
  if (threshold <= 0 || !env.DB) return;

  const month = currentUsageMonth();
  let row;
  try {
    row = await env.DB.prepare(
      `SELECT COALESCE(SUM(groq_requests), 0) AS n FROM api_usage_monthly WHERE month = ?`
    )
      .bind(month)
      .first();
  } catch {
    return;
  }
  const n = parseInt(String(row?.n ?? 0), 10) || 0;
  if (n < threshold) return;

  const ck = `ops:usage:discord:groq_req:${month}`;
  await tryMonthlyAlertOnce(
    env,
    ck,
    `月次 Groq 利用アラート（${month}）\n全 billing_key の groq_requests 合計が ${n.toLocaleString()}（閾値 ${threshold.toLocaleString()}）を超えました。`,
    { alert: 'usage_monthly_groq_requests', month, total_requests: n, threshold },
  );
}

/** 当月の Groq 推定音声秒合計が閾値超え → Discord（月 1 回） */
async function runGroqSecondsMonthlyDiscordAlert(env) {
  const threshold = parseEnvFloat(env.USAGE_MONTHLY_GROQ_SECONDS_ALERT_THRESHOLD, 0);
  if (threshold <= 0 || !env.DB) return;

  const month = currentUsageMonth();
  let row;
  try {
    row = await env.DB.prepare(
      `SELECT COALESCE(SUM(groq_audio_seconds_est), 0) AS s FROM api_usage_monthly WHERE month = ?`
    )
      .bind(month)
      .first();
  } catch {
    return;
  }
  const s = Number(row?.s ?? 0) || 0;
  if (s < threshold) return;

  const ck = `ops:usage:discord:groq_sec:${month}`;
  const sRounded = Math.round(s * 10) / 10;
  const thRounded = Math.round(threshold * 10) / 10;
  await tryMonthlyAlertOnce(
    env,
    ck,
    `月次 Groq 利用アラート（${month}）\n全 billing_key の groq_audio_seconds_est 合計が ${sRounded} 秒（閾値 ${thRounded} 秒）を超えました。`,
    { alert: 'usage_monthly_groq_seconds', month, total_seconds_est: sRounded, threshold: thRounded },
  );
}

/** Cron: OpenAI トークン・Groq リクエスト・Groq 推定秒の月次閾値をそれぞれ Discord へ（各メトリクス月 1 通知） */
export async function runUsageMonthlyAlerts(env) {
  await runOpenAiMonthlyUsageDiscordAlert(env);
  await runGroqRequestsMonthlyDiscordAlert(env);
  await runGroqSecondsMonthlyDiscordAlert(env);
}

export function scheduleUsageRecord(env, ctx, billingKey, delta) {
  if (!billingKey) return;
  const run = () => recordApiUsageDelta(env, billingKey, delta);
  if (ctx && typeof ctx.waitUntil === 'function') {
    ctx.waitUntil(run());
  } else {
    run();
  }
}

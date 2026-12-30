/**
 * Voxera API Proxy — Cloudflare Worker
 *
 * 全ユーザーのリクエストをアプリトークンまたはアカウントセッションで認証し、
 * 転写 (Groq) / LLM (OpenAI) / パイプライン (転写+校正) を中継するリバースプロキシ。
 *
 * ファイル構成:
 *   ./constants.js … パス・CORS・レート上限など
 *   ./http.js … JSON / HTML レスポンス
 *   ./users.js … セッション / D1 users
 *   ./auth.js … Google / Microsoft OAuth
 *   ./billing.js … Polar webhook / portal / checkout
 *   ./sync_handlers.js … /sync/* 
 *   ./proxy.js … 転写・校正・chat 中継、レート制限、ops
 *   本ファイル … fetch / scheduled のルーティング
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
  GROQ_UPSTREAM,
  MAX_AUDIO_BODY_BYTES,
  MAX_AUTH_TOKEN_CHARS,
  MAX_CHAT_BODY_BYTES,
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
} from './constants.js';
import {
  getApiUsageForBillingKey,
  runUsageMonthlyAlerts,
} from './usage.js';
import { json } from './http.js';
import {
  authenticateSession,
  authenticateSessionToken,
  getUserById,
} from './users.js';
import {
  handlePolarWebhook,
  handlePolarPortalSession,
  handlePolarCheckoutSession,
} from './billing.js';
import {
  startGoogleAuth,
  exchangeGoogleCodeForSession,
  startMicrosoftAuth,
  exchangeMicrosoftCodeForSession,
  handleMicrosoftWebCallback,
  handleGoogleWebCallback,
} from './auth.js';
import {
  getUserSettings,
  updateUserSettings,
  getUserDictionary,
  updateUserDictionary,
  getUserHistory,
  updateUserHistory,
  getUserCustomInstructions,
  updateUserCustomInstructions,
  getUserUsage,
  updateUserUsage,
} from './sync_handlers.js';
import {
  parseApiKeyList,
  validateProxyContentType,
  schedule429Alert,
  handlePipeline,
  proxyUpstream,
  checkProRateLimit,
  checkFreeRateLimit,
  checkProIpRateLimit,
  checkGlobalGroqRate,
  checkGlobalOpenaiRate,
  handleOpsUsageDashboard,
} from './proxy.js';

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

/** Polar webhook, portal, and checkout handlers. */

import {
  POLAR_API_ORIGIN,
  POLAR_SUBSCRIPTION_EVENT_TYPES,
} from './constants.js';
import { json } from './http.js';
import {
  authenticateSession,
  getUserById,
} from './users.js';


// ---------------------------------------------------------------------------
// Polar.sh Webhook（Standard Webhooks 署名・subscription → D1 users）
// 秘密鍵の扱いは @polar-sh/sdk の validateEvent と同等（平文シークレット → UTF-8 → Base64 文字列 → デコードして HMAC キー）。
// ---------------------------------------------------------------------------

/**
 * POST /billing/polar/webhook
 * - Raw body + webhook-id / webhook-timestamp / webhook-signature ヘッダで検証
 * - subscription.* イベントのみ users を更新
 */
export async function handlePolarWebhook(request, env) {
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
export function sc(obj, snake, camel) {
  if (!obj || typeof obj !== 'object') return undefined;
  if (Object.prototype.hasOwnProperty.call(obj, snake) && obj[snake] != null) return obj[snake];
  if (camel && Object.prototype.hasOwnProperty.call(obj, camel) && obj[camel] != null) {
    return obj[camel];
  }
  return undefined;
}


export function pickExternalCustomerId(customer) {
  if (!customer || typeof customer !== 'object') return '';
  const v = sc(customer, 'external_id', 'externalId');
  if (v != null && String(v).trim()) return String(v).trim();
  return '';
}


export function pickMetadataUserId(meta) {
  // reference_id: Checkout Link URL のクエリ (?reference_id=) から metadata に入る
  const keys = ['voxera_user_id', 'user_id', 'reference_id'];
  for (const k of keys) {
    const v = meta[k];
    if (v != null && String(v).trim()) return String(v).trim();
  }
  return '';
}


export function toIsoOrNull(v) {
  if (v == null) return null;
  if (typeof v === 'string' && v.trim()) return v.trim();
  return null;
}


export function resolvePolarCustomerPortalUrl(env) {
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
export async function polarPortalSessionOutcome(env, user) {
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
export async function handlePolarPortalSession(request, env) {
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
export async function handlePolarCheckoutSession(request, env) {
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


export function clientIpFromRequest(request) {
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
export function resolvePlanFromPolarSubscription(sub, eventType) {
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


export async function getUserIdByEmail(env, email) {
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


export function utf8ToBase64(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = '';
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin);
}


export function base64ToBytes(b64) {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}


/** Polar / standardwebhooks: whsec_ または SDK 同等（平文シークレットの UTF-8 → Base64 → デコードしてキー） */
export function decodeWebhookSecret(secret) {
  const s = (secret || '').trim();
  if (!s) return null;
  if (s.startsWith('whsec_')) {
    return base64ToBytes(s.slice('whsec_'.length));
  }
  return base64ToBytes(utf8ToBase64(s));
}


export async function verifyStandardWebhookSignature(rawBody, headers, secret) {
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


export function timingSafeEqualB64(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}


export const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;


export function parsePolarCheckoutLinkIdFromBuyUrl(checkoutBase) {
  try {
    const u = new URL(checkoutBase);
    const parts = u.pathname.replace(/\/+$/, '').split('/').filter(Boolean);
    return parts.length ? parts[parts.length - 1] : '';
  } catch {
    return '';
  }
}


export function polarBuyUrlsMatch(apiUrl, configuredBuyUrl) {
  try {
    const a = new URL(apiUrl);
    const b = new URL(configuredBuyUrl);
    return a.hostname === b.hostname && a.pathname.replace(/\/$/, '') === b.pathname.replace(/\/$/, '');
  } catch {
    return false;
  }
}


export function parseEnvPolarCheckoutProductIds(env) {
  const raw = (env.POLAR_CHECKOUT_PRODUCT_ID || env.POLAR_CHECKOUT_PRODUCT_IDS || '').trim();
  if (!raw) return [];
  return raw
    .split(/[\s,]+/)
    .map((s) => s.trim())
    .filter((id) => UUID_RE.test(id));
}


export function productIdsFromCheckoutLinkRow(linkRow) {
  const productsArr = linkRow && Array.isArray(linkRow.products) ? linkRow.products : [];
  return productsArr
    .map((p) => (p && p.id != null ? String(p.id).trim() : ''))
    .filter((id) => UUID_RE.test(id));
}


export function polarOat(env) {
  return (env.POLAR_ORGANIZATION_ACCESS_TOKEN || env.POLAR_ACCESS_TOKEN || '').trim();
}


export function polarCustomerIdFromPayload(data) {
  if (!data || typeof data !== 'object') return null;
  const c =
    data.customer && typeof data.customer === 'object'
      ? data.customer
      : data;
  const id = c.id;
  return id != null && UUID_RE.test(String(id)) ? String(id) : null;
}


/** Checkout Session URL と Checkout Link（polar_cl_…）を区別 */
export function isPolarCheckoutSessionUrl(url) {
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


export async function polarGetCustomerById(env, polarCustomerId) {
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


export async function clearPolarCustomerId(env, userId) {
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


export async function polarGetCustomerByExternalId(env, externalId) {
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


export async function polarGetCustomerByEmail(env, email) {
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


export async function persistPolarCustomerIdIfEmpty(env, userId, polarCustomerId) {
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


export async function polarCreateCustomerRecord(env, user) {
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
export async function polarPatchCustomerLink(env, polarCustomerId, externalId, email) {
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
export async function ensurePolarCustomerId(env, user) {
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


export async function fetchPolarSubscriptionProductIds(env) {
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


export async function resolvePolarCheckoutProductIds(env, checkoutBase) {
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
export async function resolvePolarCheckoutSessionUrlOnly(env, user, clientIp) {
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


export async function polarPostCheckout(oat, body) {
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


export async function polarCheckoutSession(env, user, bodyBase, clientIp, options = {}) {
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


export async function polarCheckoutSessionUrl(env, user, bodyBase, clientIp) {
  return (await polarCheckoutSession(env, user, bodyBase, clientIp)).url || null;
}


/** POLAR_CHECKOUT_URL に一致する Checkout Link を一覧から取得（polar_cl_… は UUID GET 不可のため） */
export async function fetchCheckoutLinkRowByBuyUrl(env, checkoutBase) {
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


export async function fetchCheckoutLinkRowById(env, linkId) {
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


export function checkoutPostBodyFromLinkRow(linkRow, productIds) {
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
export async function resolvePolarWebCheckoutUrl(env, user, clientIp) {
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


export function buildPolarCheckoutUrlWithUser(checkoutBase, user) {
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

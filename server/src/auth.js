/** Google / Microsoft OAuth handlers. */

import {
  PATH_AUTH_GOOGLE_WEB_CALLBACK,
  PATH_AUTH_MICROSOFT_WEB_CALLBACK,
} from './constants.js';
import {
  microsoftClaimsToUserFields,
  verifyMicrosoftIdToken,
} from './microsoft_oidc.js';
import {
  json,
  escapeHtml,
} from './http.js';
import {
  createSessionToken,
  getOrCreateUser,
  getUserById,
} from './users.js';
import {
  polarPortalSessionOutcome,
  resolvePolarWebCheckoutUrl,
} from './billing.js';


// ---------------------------------------------------------------------------
// アカウント / 同期ユーティリティ
// ---------------------------------------------------------------------------

/**
 * /auth/google/start
 * - クライアントから redirect_uri（例: http://127.0.0.1:53219/callback）を受け取り
 * - PKCE チャレンジを生成、state とともに KV に保存
 * - Google の認可エンドポイントに 302 リダイレクト
 */
export async function startGoogleAuth(request, env) {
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
export async function handleGoogleIdToken(request, env) {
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
export async function exchangeGoogleCodeForSession(request, env) {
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


export function microsoftTenantSegment(env) {
  const t = (env.MICROSOFT_TENANT || 'common').trim();
  return t || 'common';
}


export function isLoopbackRedirectUri(raw) {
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
export const AZURE_APP_CLIENT_ID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;


/**
 * OAuth のクライアント ID は公開情報。Secret が壊れる事例があるため正規化して検証する。
 * @returns {{ ok: true, clientId: string } | { ok: false, reason: 'missing' | 'invalid' }}
 */
export function resolveMicrosoftClientId(env) {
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


export function jsonMicrosoftClientIdMisconfigured() {
  return json(500, {
    error: 'MICROSOFT_CLIENT_ID is missing or not a valid Azure application (client) UUID.',
    hint:
      'Public OAuth client IDs may be set in wrangler.toml [vars]. If a Workers Secret with the same name exists, it overrides [vars] — run: wrangler secret delete MICROSOFT_CLIENT_ID then redeploy, or fix the secret. Avoid pasting from rich-text editors.',
  });
}


/**
 * /auth/microsoft/start — PKCE + Microsoft 認可 URL へ 302
 */
export async function startMicrosoftAuth(request, env) {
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
export async function handleMicrosoftIdToken(request, env) {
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
export async function exchangeMicrosoftCodeForSession(request, env) {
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
export async function handleMicrosoftWebCallback(request, env) {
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


export function htmlAuthCallbackError(title, message, status = 400, env = {}) {
  const storeUrl = (env.VOXERA_STORE_WEB_URL || '').trim() || 'https://apps.microsoft.com/';
  const body = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/><title>${escapeHtml(title)}</title></head><body style="font-family:system-ui,sans-serif;max-width:36rem;margin:2rem auto;padding:0 1rem"><h1 style="font-size:1.25rem">${escapeHtml(title)}</h1><p style="white-space:pre-wrap;line-height:1.55;word-break:break-word">${escapeHtml(message)}</p><p><a href="${escapeHtml(storeUrl)}">Get Voxera (Microsoft Store)</a> · <a href="https://github.com/owaso30/Voxera-releases/releases">Release notes</a></p></body></html>`;
  return new Response(body, {
    status,
    headers: { 'Content-Type': 'text/html; charset=utf-8' },
  });
}


/**
 * GET /auth/google/web-callback
 * 公式サイト等「Upgrade to Pro」用: Google 認可後にセッションを発行。
 * plan_type が pro の場合は Polar Customer Session（アプリの Manage plan と同じ事前認証ポータル）へ 302。
 * それ以外は Polar チェックアウトへ 302。
 * start 時の redirect_uri は本 URL と完全一致させること（Google Console に登録）。
 */
export async function handleGoogleWebCallback(request, env) {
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


// ---------------------------------------------------------------------------
// 小ユーティリティ
// ---------------------------------------------------------------------------
export function base64UrlEncode(uint8) {
  let str = '';
  for (let i = 0; i < uint8.length; i++) str += String.fromCharCode(uint8[i]);
  return btoa(str).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}


export async function sha256Base64Url(text) {
  const data = new TextEncoder().encode(text);
  const digest = await crypto.subtle.digest('SHA-256', data);
  return base64UrlEncode(new Uint8Array(digest));
}

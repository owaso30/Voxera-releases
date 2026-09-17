/**
 * Microsoft identity platform (v2) — ID トークン検証（JWKS / RS256）
 * tenant は authorize/token と同じ common を想定。
 */

const OPENID_DISCOVERY =
  'https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration';

/** @type {{ keys: unknown[] } | null} */
let jwksCache = null;
let jwksCacheAt = 0;
const JWKS_TTL_MS = 60 * 60 * 1000;

function base64UrlToBytes(b64url) {
  let b64 = b64url.replace(/-/g, '+').replace(/_/g, '/');
  const pad = b64.length % 4;
  if (pad) b64 += '='.repeat(4 - pad);
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

async function getJwks() {
  const now = Date.now();
  if (jwksCache && now - jwksCacheAt < JWKS_TTL_MS) return jwksCache;
  const dResp = await fetch(OPENID_DISCOVERY);
  if (!dResp.ok) throw new Error('openid discovery failed');
  const disc = await dResp.json();
  const jwksUri = disc.jwks_uri;
  if (!jwksUri) throw new Error('no jwks_uri');
  const jResp = await fetch(jwksUri);
  if (!jResp.ok) throw new Error('jwks fetch failed');
  jwksCache = await jResp.json();
  jwksCacheAt = now;
  return jwksCache;
}

/**
 * @param {string} idToken
 * @param {string} clientId
 * @returns {Promise<{ ok: true, payload: Record<string, unknown> } | { ok: false, error: string }>}
 */
export async function verifyMicrosoftIdToken(idToken, clientId) {
  const parts = idToken.split('.');
  if (parts.length !== 3) return { ok: false, error: 'malformed_jwt' };

  let header;
  let payload;
  try {
    header = JSON.parse(new TextDecoder().decode(base64UrlToBytes(parts[0])));
    payload = JSON.parse(new TextDecoder().decode(base64UrlToBytes(parts[1])));
  } catch {
    return { ok: false, error: 'invalid_jwt_encoding' };
  }

  if (header.alg !== 'RS256' || !header.kid) {
    return { ok: false, error: 'unexpected_alg_or_missing_kid' };
  }

  const now = Math.floor(Date.now() / 1000);
  if (payload.exp != null && now > Number(payload.exp) + 120) {
    return { ok: false, error: 'token_expired' };
  }
  if (payload.nbf != null && now < Number(payload.nbf) - 120) {
    return { ok: false, error: 'token_not_yet_valid' };
  }

  const aud = payload.aud;
  const audOk =
    aud === clientId ||
    (Array.isArray(aud) && aud.includes(clientId));
  if (!audOk) return { ok: false, error: 'audience_mismatch' };

  const iss = String(payload.iss || '');
  if (
    !iss.startsWith('https://login.microsoftonline.com/') ||
    !iss.includes('/v2.0')
  ) {
    return { ok: false, error: 'issuer_mismatch' };
  }

  let jwks;
  try {
    jwks = await getJwks();
  } catch (e) {
    return { ok: false, error: `jwks: ${e && e.message ? e.message : 'error'}` };
  }

  const keys = jwks && Array.isArray(jwks.keys) ? jwks.keys : [];
  const jwk = keys.find((k) => k && k.kid === header.kid && k.kty === 'RSA');
  if (!jwk || !jwk.n || !jwk.e) return { ok: false, error: 'no_matching_jwk' };

  const cryptoKey = await crypto.subtle.importKey(
    'jwk',
    {
      kty: 'RSA',
      n: jwk.n,
      e: jwk.e,
      alg: 'RS256',
      ext: true,
    },
    { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' },
    false,
    ['verify'],
  );

  const sigBytes = base64UrlToBytes(parts[2]);
  const data = new TextEncoder().encode(`${parts[0]}.${parts[1]}`);
  const valid = await crypto.subtle.verify(
    'RSASSA-PKCS1-v1_5',
    cryptoKey,
    sigBytes,
    data,
  );
  if (!valid) return { ok: false, error: 'signature_invalid' };

  return { ok: true, payload };
}

/**
 * @param {Record<string, unknown>} payload
 * @returns {{ providerUserId: string, email: string, emailVerified: boolean }}
 */
export function microsoftClaimsToUserFields(payload) {
  const sub = typeof payload.sub === 'string' ? payload.sub.trim() : '';
  let email = '';
  if (typeof payload.email === 'string' && payload.email.trim()) {
    email = payload.email.trim();
  } else if (typeof payload.preferred_username === 'string' && payload.preferred_username.trim()) {
    email = payload.preferred_username.trim();
  }
  const ev = payload.email_verified;
  const emailVerified = ev === true || ev === 'true';
  return { providerUserId: sub, email, emailVerified };
}

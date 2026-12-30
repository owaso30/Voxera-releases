/** Session tokens and D1 user records. */


/** セッショントークンから user_id を取得する。 */
export async function authenticateSession(request, env) {
  const auth = request.headers.get('Authorization') || '';
  if (!auth.startsWith('Bearer ')) return null;
  const token = auth.slice(7).trim();
  return authenticateSessionToken(token, env);
}


/** セッショントークン文字列から user_id を取得する。 */
export async function authenticateSessionToken(token, env) {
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
export async function createSessionToken(env, userId) {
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
export async function getOrCreateUser(env, { provider, providerUserId, email, emailVerified }) {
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
export async function getUserById(env, userId) {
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

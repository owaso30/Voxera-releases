/** JSON / HTML helpers shared by Worker handlers. */

import { CORS_HEADERS } from './constants.js';


// ---------------------------------------------------------------------------
// ユーティリティ
// ---------------------------------------------------------------------------

/** JSON レスポンスを CORS ヘッダー付きで返す。hdrs.RetryAfter → Retry-After */
export function json(status, body, hdrs = {}) {
  const h = { 'Content-Type': 'application/json', ...CORS_HEADERS };
  if (hdrs.RetryAfter != null) h['Retry-After'] = String(hdrs.RetryAfter);
  return new Response(JSON.stringify(body), { status, headers: h });
}


export function escapeHtmlForOps(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}


export function escapeHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

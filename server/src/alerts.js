/**
 * 運用アラート送信（Discord Incoming Webhook のみ）。
 *
 * Secret: DISCORD_ALERT_WEBHOOK_URL（推奨）または VOXERA_DISCORD_WEBHOOK_URL
 * https://discord.com/api/webhooks/... に JSON { "content": "..." } を POST。
 */

/** Discord メッセージ content は最大 2000 文字 */
const DISCORD_CONTENT_MAX = 2000;

function truncateDiscordContent(s, max = DISCORD_CONTENT_MAX) {
  const arr = Array.from(String(s));
  if (arr.length <= max) return String(s);
  return arr.slice(0, max - 3).join('') + '...';
}

function buildDiscordContent(text, meta = {}) {
  const lines = ['**Voxera**', text];
  for (const [k, v] of Object.entries(meta)) {
    if (v == null || v === '') continue;
    lines.push(`\`${k}\`: ${typeof v === 'object' ? JSON.stringify(v) : String(v)}`);
  }
  return truncateDiscordContent(lines.join('\n'));
}

async function postDiscordWebhook(webhookUrl, text, meta = {}) {
  const content = buildDiscordContent(text, meta);
  if (!content.trim()) return false;
  try {
    const r = await fetch(webhookUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'User-Agent': 'Voxera-Worker-Alert/1',
      },
      body: JSON.stringify({
        content,
        username: 'Voxera API',
      }),
    });
    return r.ok;
  } catch {
    return false;
  }
}

function discordWebhookUrl(env) {
  return (env.DISCORD_ALERT_WEBHOOK_URL || env.VOXERA_DISCORD_WEBHOOK_URL || '').trim();
}

function isAllowedDiscordWebhookUrl(url) {
  try {
    const u = new URL(url);
    if (u.protocol !== 'https:') return false;
    const h = u.hostname.toLowerCase();
    if (h !== 'discord.com' && h !== 'discordapp.com') return false;
    return u.pathname.startsWith('/api/webhooks/');
  } catch {
    return false;
  }
}

/**
 * 429 多発・月次閾値など。Discord Webhook URL 必須（未設定時は何も送らない）。
 */
export async function postOpsAlert(env, text, meta = {}) {
  const url = discordWebhookUrl(env);
  if (!url || !isAllowedDiscordWebhookUrl(url)) return false;
  return postDiscordWebhook(url, text, meta);
}

/** Discord 通知用 Webhook が設定され、許可ドメインか */
export function hasOpsAlertChannel(env) {
  const url = discordWebhookUrl(env);
  return !!url && isAllowedDiscordWebhookUrl(url);
}

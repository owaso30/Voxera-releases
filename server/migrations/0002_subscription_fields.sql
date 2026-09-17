-- D1: users にサブスク状態表示用フィールドを追加
-- wrangler d1 migrations apply voxera --remote

ALTER TABLE users ADD COLUMN subscription_status TEXT;
ALTER TABLE users ADD COLUMN subscription_variant_id TEXT;
ALTER TABLE users ADD COLUMN subscription_renews_at TEXT;
ALTER TABLE users ADD COLUMN subscription_ends_at TEXT;
ALTER TABLE users ADD COLUMN customer_portal_url TEXT;
ALTER TABLE users ADD COLUMN last_billing_event TEXT;

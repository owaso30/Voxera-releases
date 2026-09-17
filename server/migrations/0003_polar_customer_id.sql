-- Polar 顧客 UUID（Customer Session / 事前認証ポータル用）
-- Webhook の subscription.customer.id を保存する

ALTER TABLE users ADD COLUMN polar_customer_id TEXT;

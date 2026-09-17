-- Free プラン文字数クォータの「起算日」（月内の日 1–31）。未設定時は created_at から算出。
-- Pro 課金日・解約後の無料復帰時に Webhook で更新される。

ALTER TABLE users ADD COLUMN usage_quota_day_of_month INTEGER;

UPDATE users
SET usage_quota_day_of_month = CAST(strftime('%d', date(created_at)) AS INTEGER)
WHERE usage_quota_day_of_month IS NULL;

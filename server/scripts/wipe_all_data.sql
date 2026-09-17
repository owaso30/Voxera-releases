-- アプリデータのみ全削除（スキーマ・d1_migrations は維持）
-- 実行例: npx wrangler d1 execute voxera --remote --file=scripts/wipe_all_data.sql

DELETE FROM user_history;
DELETE FROM user_dictionary;
DELETE FROM user_settings;
DELETE FROM users;

-- プロキシ API 利用量（月次・課金キー単位）。課金キーはログイン時は user id、Free は free:<ip>
CREATE TABLE IF NOT EXISTS api_usage_monthly (
  billing_key TEXT NOT NULL,
  month TEXT NOT NULL,
  openai_tokens INTEGER NOT NULL DEFAULT 0,
  openai_requests INTEGER NOT NULL DEFAULT 0,
  groq_audio_seconds_est REAL NOT NULL DEFAULT 0,
  groq_requests INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (billing_key, month)
);

CREATE INDEX IF NOT EXISTS idx_api_usage_month ON api_usage_monthly (month);

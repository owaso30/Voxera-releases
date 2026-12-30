# Voxera API (Cloudflare Worker)

## ディレクトリ構成

| パス | 役割 |
|------|------|
| `src/index.js` | Worker エントリ（fetch / scheduled のルーティング） |
| `src/http.js` | JSON / HTML レスポンス補助 |
| `src/users.js` | セッションと D1 users |
| `src/auth.js` | Google / Microsoft OAuth |
| `src/billing.js` | Polar webhook / portal / checkout |
| `src/sync_handlers.js` | `/sync/*` の D1 ハンドラ |
| `src/proxy.js` | 転写・校正・chat 中継、レート制限、ops |
| `src/alerts.js` | Discord Webhook への運用通知のみ |
| `src/constants.js` | パス・CORS・レート上限・Polar イベント集合など共有定数 |
| `migrations/*.sql` | D1 スキーマ（`wrangler d1 migrations apply` で適用） |
| `scripts/wipe_all_data.sql` | 全ユーザー行のみ削除（運用用・任意実行） |
| `wrangler.toml` | Worker 名・`main`・KV / D1 バインド |
| `package.json` | `dev` / `deploy` / D1 マイグレーション用 npm スクリプト |

未使用のサブフォルダやレガシー設定ファイルは置いていません。

## Groq / OpenAI プロキシ（スケール・不正対策）

転写・パイプライン・`chat/completions` 中継は **`server/src/proxy.js`**（ルーティングは `server/src/index.js`）で次を実施します。

- **複数 API キー**: `GROQ_API_KEYS` / `OPENAI_API_KEYS` シークレット（**改行・カンマ・空白区切り**）。未設定時は従来どおり `GROQ_API_KEY` / `OPENAI_API_KEY` の単一キー。リクエストは `rateSeed`（ログイン時は user id、Free は IP）のハッシュでキーに寄せ、**429 時は別キーへ最大 1 回ローテーション**しつつ **指数バックオフで最大 5 試行**（`constants.js` の `UPSTREAM_*`）。
- **グローバル上限**: 既定は **`src/constants.js`** の `GLOBAL_*_RPM_DEFAULT`。上書きするだけ **`[vars] GLOBAL_GROQ_RPM` / `GLOBAL_OPENAI_RPM`**（**分あたり・全ユーザー合算**）。`0` 以下で無効。パイプラインは Groq は受信時、OpenAI は校正実行直前にのみ OpenAI 用カウンタを消費。
- **レート制限と KV**: 既定は constants の `RATE_LIMIT_KV_FAIL_OPEN_DEFAULT`（fail-open）。**`[vars] RATE_LIMIT_KV_FAIL_OPEN`** を **`false`** にすると、KV 障害時はレート制限を**拒否側に倒す**。
- **不正・誤送信軽減**: `Content-Length` が閾値超なら **413**（認可前に拒否）。転写・パイプラインは **multipart/form-data**、chat は **application/json** のみ。**Bearer トークン異常長**は **400**。上流 **90s** タイムアウト、**Retry-After** を可能な範囲でクライアントへ伝播。

```bash
cd server
npx wrangler secret put GROQ_API_KEYS    # 任意（複数キー）
npx wrangler secret put OPENAI_API_KEYS  # 任意
```

### 任意: 運用アラート（429 多発・月次利用閾値）→ **Discord のみ**

**Secret `DISCORD_ALERT_WEBHOOK_URL`**（[Discord サーバ設定 → 連携サービス → Webhook](https://support.discord.com/hc/ja/articles/228383668) で発行した **Incoming Webhook の URL**）を設定すると、**429 多発**と**月次閾値超え**が **Discord チャンネル**に投稿されます。本文は **2000 文字**を超える場合は切り詰めます。URL は `https://discord.com/api/webhooks/...`（または `discordapp.com`）のみ許可します。

```bash
cd server
npx wrangler secret put DISCORD_ALERT_WEBHOOK_URL
# 別名: VOXERA_DISCORD_WEBHOOK_URL でも可
```

**429（短時間に多発）**

- 対象: **Groq/OpenAI の最終 429**、**パイプライン内 OpenAI の 429**、**`GLOBAL_*_RPM` で Worker が返す 429**（**ユーザー別レートの 429 は集計に含めません**）。
- **`[vars]`**: `ALERT_429_THRESHOLD`（既定 20）、`ALERT_429_WINDOW_MINUTES`（既定 5）、`ALERT_WEBHOOK_COOLDOWN_SECONDS`（既定 3600）。

**月次（Cron で数時間おきにチェック）**

- **`[vars] USAGE_MONTHLY_TOKEN_ALERT_THRESHOLD`**: 全 `billing_key` の **openai_tokens 合計**がこの値以上なら通知（**月 1 回**／メトリクスごとに KV で抑止）。
- **`[vars] USAGE_MONTHLY_GROQ_REQUESTS_ALERT_THRESHOLD`**: **groq_requests 合計**（0 以下で無効）。
- **`[vars] USAGE_MONTHLY_GROQ_SECONDS_ALERT_THRESHOLD`**: **groq_audio_seconds_est 合計（秒）**（0 以下で無効）。

閾値を設定しても **Discord Webhook URL が無い**と通知は送られません。

### 管理: `api_usage_monthly`（課金キー別・月次利用量）

```bash
cd server
npx wrangler secret put VOXERA_OPS_API_KEY   # 長いランダム文字列を推奨
```

設定後、`GET https://<worker>/ops/usage` で **HTML 一覧**（Basic 認証: ユーザー名任意・**パスワード＝上記シークレット**、または `Authorization: Bearer …`）。`?month=YYYY-MM`、`?format=json`、`limit=`（1〜500）に対応。未設定時は **404**（URL を伏せる）。

## D1 マイグレーション（本番含む）

同期 API 用テーブル（`users`, `user_settings`, `user_dictionary`, `user_history`）は **`migrations/0001_sync_tables.sql`** で定義しています。

### 本番 DB に流す（初回・新規マシン）

`wrangler.toml` の `database_id` を本番 D1 の ID にしたうえで、**`server` ディレクトリで**:

```bash
npm run db:migrate:remote
```

またはデプロイ時に **自動で先にマイグレーションが走ります**:

```bash
npm run deploy
```

（`deploy` = `wrangler d1 migrations apply voxera --remote` のあと `wrangler deploy`）

### ローカル開発用 D1

```bash
npm run db:migrate:local
```

### 適用状況の確認

```bash
npm run db:migrations:list
```

### 注意

- `database_name` は `wrangler.toml` の `database_name = "voxera"` と一致している必要があります。名前を変えた場合は `package.json` のスクリプト内の `voxera` も合わせて変更してください。
- 既に手動で同じ `CREATE TABLE IF NOT EXISTS` を流している DB でも、初回 `migrations apply` は冪等で問題になりにくいです（未適用マイグレーションだけ `d1_migrations` に記録されます）。

### アプリデータの全削除（users / sync 行のみ）

スキーマと `d1_migrations` は残し、**全ユーザーの行だけ**空にします。

```bash
cd server
npx wrangler d1 execute voxera --remote --file=scripts/wipe_all_data.sql
```

ローカル D1 なら `--remote` を外す。

## Polar.sh Webhook（`plan_type` / サブスク情報）

`POST /billing/polar/webhook` で [Standard Webhooks](https://www.standardwebhooks.com/) 署名を検証し、**subscription.*** イベントで D1 `users` を更新します。

### 必要な Secrets / 変数

```bash
cd server
npx wrangler secret put POLAR_WEBHOOK_SECRET
# Manage plan（事前認証ポータル）— Organization Access Token、scope: customer_sessions:write
npx wrangler secret put POLAR_ORGANIZATION_ACCESS_TOKEN
# 任意 — トークン失敗時のフォールバック（メールサインインが必要な汎用ポータル）
npx wrangler secret put POLAR_ORG_SLUG          # 例: my-org → https://polar.sh/my-org/portal
# またはフル URL:
npx wrangler secret put POLAR_CUSTOMER_PORTAL_URL
```

D1 に `polar_customer_id` 列が必要です（`migrations/0003_polar_customer_id.sql`）。`npm run deploy` 前に `db:migrate:remote` が走ります。

### 任意: 認証エラー HTML の Store リンク

`/auth/google/web-callback` のエラーページに表示する「Get Voxera」のリンク先。**`VOXERA_STORE_WEB_URL`** を `wrangler.toml` の `[vars]` に設定するか、`npx wrangler secret put VOXERA_STORE_WEB_URL` で **Microsoft Store の製品ページ**（`https://apps.microsoft.com/detail/...`）を指定できます。未設定時は `https://apps.microsoft.com/` です。

### 任意: Polar ポータルの「戻る」先（製品 LP）

**`VOXERA_LANDING_URL`**（`wrangler.toml` の `[vars]`、`https://` で始まる URL）を設定すると、Customer Session 作成時に Polar へ `return_url` が渡り、**Manage plan で開くカスタマーポータルに戻るボタン**が表示されます。空のままだと Polar 側に戻り先がなく、ボタンは出ません（Polar API の仕様）。

### Polar ダッシュボード

- Webhook URL: `https://<your-worker-host>/billing/polar/webhook`
- 購読例: `subscription.created`, `subscription.active`, `subscription.updated`, `subscription.canceled`, `subscription.revoked`, `subscription.past_due` など
- アプリは Checkout Link を開くとき **ログイン済みなら** `reference_id=<Voxera user id>` と `customerEmail=` をクエリに付加するため、Webhook は `metadata.reference_id`（または同じメールの1ユーザー）で突き合わせます。

### 注意

- Cloudflare **Bot Fight Mode** / **403 の切り分け** / **`POLAR_ORG_SLUG` の入れ方**は [docs/POLAR_SH_SETUP.md の §7](../docs/POLAR_SH_SETUP.md#7-トラブルシューティング403-など) を参照。

# Polar.sh 設定ガイド（Voxera）

Voxera の **Pro 課金**を Polar.sh で扱うときの手順と前提です。Polar 側の UI 名や API は変わることがあるため、**最新仕様は [Polar ドキュメント](https://polar.sh/docs) を優先**してください。

---

## 目次

1. [全体像](#1-全体像)
2. [セットアップの推奨順序](#2-セットアップの推奨順序)
3. [Polar ダッシュボードで行うこと](#3-polar-ダッシュボードで行うこと)
4. [Worker（Secrets・エンドポイント）](#4-workersecretsエンドポイント)
5. [アプリ側の期待動作](#5-アプリ側の期待動作)
6. [Webhook の実装メモ](#6-webhook-の実装メモ)
7. [トラブルシューティング（403 など）](#7-トラブルシューティング403-など)
8. [本番前チェックリスト](#8-本番前チェックリスト)
9. [参考リンク](#9-参考リンク)

---

## 1. 全体像

| 役割 | 役割の説明 |
|------|------------|
| **Polar** | 商品・価格・チェックアウト・サブスク請求・顧客ポータル |
| **Cloudflare Worker**（`server/`） | `POST /billing/polar/webhook` で署名検証後、イベントから D1 の `users` を更新 |
| **デスクトップアプリ** | Google ログイン後、`/auth/session` で `plan_type` 等を表示。「Manage plan」は Worker 経由で Polar の **Customer Session**（事前認証 URL）を開く |

アプリが参照するのは主に D1 の `users`（`plan_type`, `subscription_*`, `customer_portal_url`, `polar_customer_id`, `last_billing_event` など）。これらは **Polar の Webhook** で更新する想定です。

---

## 2. セットアップの推奨順序

抜け漏れを減らすため、だいたい次の順がおすすめです。

| 順 | やること |
|----|----------|
| 1 | [Polar](https://polar.sh) でサインアップし **Organization** を作成する |
| 2 | **Product** を **Subscription** で作成（月額・年額など）。金額は [COMMERCIALIZATION.md](./COMMERCIALIZATION.md) と揃える |
| 3 | **Checkout Links** を作成し、発行 URL を `core/api_config.py` の **`POLAR_CHECKOUT_URL`** に設定（設定画面の「Pro にアップグレード」から開く） |
| 4 | チェックアウトに **ユーザー紐付け**（§3.3）を載せる |
| 5 | **Webhook** を登録し、Secret を `POLAR_WEBHOOK_SECRET` に `wrangler secret put` |
| 6 | **Manage plan** 用に **`POLAR_ORGANIZATION_ACCESS_TOKEN`**（scope `customer_sessions:write`）と D1 マイグレーション **`0003_polar_customer_id.sql`**。任意で `POLAR_ORG_SLUG` / `POLAR_CUSTOMER_PORTAL_URL` |
| 7 | `server` で `npm run deploy`（またはマイグレーション適用後にデプロイ） |
| 8 | テストカード等で購入 → Webhook が **2xx** になること → `/auth/session` とアプリの設定画面で反映を確認する |

**任意:** Voxera が EXE を Polar 経由で配らないなら **Benefits**（ライセンスキー等）は必須ではありません。

---

## 3. Polar ダッシュボードで行うこと

### 3.1 組織・決済まわり

1. Organization を作成する。
2. 決済・事業者情報・販売国・税は Polar のウィザード／最新ガイドに従う。

### 3.2 商品と Checkout Link

1. Product を **Subscription** で作成（例: Pro 月額・年額）。
2. 公開状態・説明・返金ポリシーはストア要件に合わせる。
3. **Checkout Links**（`Products → Checkout Links`）を用意する。
   - 月額・年額を **1 リンクにまとめる**と切り替えやすい（[variants ガイド](https://polar.sh/docs/guides/create-variants)）。
   - **Success URL**: Thanks ページやリリース URL 等。Polar のテンプレート（例: `{CHECKOUT_ID}`）があればドキュメントに従う。

### 3.3 チェックアウトとユーザー紐付け（重要）

Webhook は次の優先順でユーザーを特定します。

`metadata.voxera_user_id` → `metadata.user_id` → **`metadata.reference_id`**（URL の `?reference_id=`）→ `customer.external_id` → **Google と同じメールが D1 に 1 件だけ**のとき。

**アプリの「Pro にアップグレード」**（ログイン済み）では、Checkout Link に次をクエリで付けます。

- **`reference_id=<Voxera user id>`** … メタデータ用
- **`external_customer_id=<同じ user id>`** … Polar 顧客の **`external_id`** と揃え、**Manage plan（Customer Session）** のフォールバックに使う
- **`customerEmail=`**

未ログインでリンクだけ開いた場合は **メール一致のみ**に頼ることになるため、**購入前に Google ログインしてから**アップグレードする運用を推奨します。

### 3.4 Webhook

1. **Settings → Webhooks → Add Endpoint**
2. **URL**: `https://<your-worker>/billing/polar/webhook`
3. **Format**: 通常 **Raw**（JSON）
4. **Secret**: Polar が出す値をコピーし、Worker の **`POLAR_WEBHOOK_SECRET`** に保存（`wrangler secret put`）

**購読イベントの目安**（正式名は [Polar イベント一覧](https://polar.sh/docs/integrate/webhooks/events) で確認）:

- `subscription.created`, `subscription.active`, `subscription.updated`, `subscription.canceled`, `subscription.revoked`, `subscription.past_due` など
- 必要に応じて `order.created`（`billing_reason` 等はドキュメント参照）

不要なイベントは購読しないとノイズと再送が減ります。

### 3.5 Organization Access Token（Manage plan 向け）

**事前認証ポータル**用に、Polar の **Organization Access Token** を発行します。

- 汎用 URL（例: `https://polar.sh/<org>/portal`）だけでは、チェックアウト時のメールで **再度サインイン**が必要になり、ワンクリックで解約・支払い方法変更に入れないことがあります（[Customer Portal](https://polar.sh/docs/features/customer-portal)）。
- Voxera は Worker の `GET /billing/polar/portal-session` から Polar **`POST /v1/customer-sessions/`** を呼び、事前認証済み URL を返します。

**Secret 名:** **`POLAR_ORGANIZATION_ACCESS_TOKEN`**（互換: `POLAR_ACCESS_TOKEN`）  
**推奨 scope:** `customer_sessions:write`

---

## 4. Worker（Secrets・エンドポイント）

### 4.1 実装済みエンドポイント（`server/src/index.js`）

| メソッド | パス | 内容 |
|----------|------|------|
| POST | `/billing/polar/webhook` | Standard Webhooks 署名検証 → `subscription.*` を処理 → D1 `users` 更新（`plan_type`, `subscription_*`, `customer_portal_url`, `polar_customer_id`, `last_billing_event`） |
| GET | `/billing/polar/portal-session` | ログインセッションで Polar Customer Session を作成し、事前認証ポータル URL を JSON で返す |
| GET | `/auth/google/web-callback` | **Web 用:** Google 認可後にコードを交換し、**`POLAR_CHECKOUT_URL`**（`reference_id` / `external_customer_id` / `customerEmail` 付き）へ **302** |

**未実装（任意）:** Checkout Session API。固定 Checkout Link + `reference_id` / `customerEmail` で足りる想定。

**ランディング（`landing/`）や公式サイトの「Upgrade to Pro」** は `GET /auth/google/start?redirect_uri=<Worker の /auth/google/web-callback を URL エンコードしたもの>` を指します。**Google Cloud Console（OAuth 2.0 クライアント）の「承認済みのリダイレクト URI」** に、次を **完全一致**で追加してください（Worker をカスタムドメインにした場合はそのオリジンに読み替え）。

`https://<worker ホスト>/auth/google/web-callback`

`wrangler.toml` の **`[vars] POLAR_CHECKOUT_URL`** は `core/api_config.py` の **`POLAR_CHECKOUT_URL`** と同じ Checkout Link に揃えてください（Web コールバックが Polar へ渡す先です）。

### 4.2 Secrets / 環境変数一覧

| 名前 | 必須度 | 用途 |
|------|--------|------|
| `POLAR_CHECKOUT_URL` | Web からの Pro 購入時 | `wrangler.toml` の `[vars]`。`/auth/google/web-callback` がログイン後にリダイレクトする Polar の URL（`https://` のみ） |
| `POLAR_WEBHOOK_SECRET` | Webhook 利用時 | 署名検証（Polar の Endpoint Secret と一致させる） |
| `POLAR_ORGANIZATION_ACCESS_TOKEN` | Manage plan 推奨 | Customer Session 作成（`customer_sessions:write`） |
| `POLAR_ORG_SLUG` | 任意 | 汎用ポータル URL を `https://polar.sh/<slug>/portal` で組み立て |
| `POLAR_CUSTOMER_PORTAL_URL` | 任意 | 汎用ポータルをフル URL で指定（スラッグより優先的に使われる実装） |
| `VOXERA_LANDING_URL` | 任意 | `wrangler.toml` の `[vars]`。`https://` で始まる製品 LP。Customer Session 作成時に Polar へ `return_url` として渡し、**Manage plan ポータルに「戻る」ボタン**を表示させる（未設定・空だとボタンは出ない） |

Organization Access Token は **リポジトリにコミットしない**。`wrangler secret put` や CI のシークレットに置く。

```bash
cd server
npx wrangler secret put POLAR_WEBHOOK_SECRET
npx wrangler secret put POLAR_ORGANIZATION_ACCESS_TOKEN
npm run db:migrate:remote   # またはデプロイ前に migrations apply
```

### 4.3 D1 と `polar_customer_id`

マイグレーション **`0003_polar_customer_id.sql`** を適用してください。Webhook が `subscription.customer.id` を **`polar_customer_id`** に保存し、Customer Session 作成に利用します（無い場合は `external_customer_id = Voxera user id` で試行）。

### 4.4 汎用ポータル URL のフォールバック

トークン未設定時は、**`POLAR_ORG_SLUG` / `POLAR_CUSTOMER_PORTAL_URL`** で組み立てた汎用ポータルへフォールバックし、アプリ側で「メールでサインインが必要」と案内します。

**どちらを使うか**

- 通常は **`POLAR_ORG_SLUG`** だけで足りる（`https://polar.sh/<slug>/portal` の形式の場合）。
- ポータル URL を画面表示どおりに固定したいときは **`POLAR_CUSTOMER_PORTAL_URL`** にフル URL（Polar 画面に表示されている URL をそのまま）。

Webhook 受信時、Worker は `customer_portal_url` を **未設定なら更新しない**方針で、Secret から組み立てた URL で上書きする場合があります（実装の `COALESCE` 挙動に従う）。

```bash
cd server
npx wrangler secret put POLAR_ORG_SLUG
# または
npx wrangler secret put POLAR_CUSTOMER_PORTAL_URL
```

Secret 保存後は **再デプロイ不要**で反映（数秒〜1 分の遅延はあり得る）。

---

## 5. アプリ側の期待動作

- `**/auth/session`** に `user.plan_type` と `user.customer_portal_url` が含まれる。
- 設定の **Manage plan**（Pro 時）: **まず** `GET /billing/polar/portal-session` で事前認証 URL を取得し、失敗時は保存済みの汎用 `customer_portal_url` を開く。
- 課金完了後は **設定画面を開く／前面に戻す**とセッションが再取得され、Pro 反映が UI に出る想定。

Webhook 後に UI が自然に動く条件の例:

- 有効契約で `plan_type` がアプリが解釈する値（例: `'pro'`）に統一されている
- 汎用ポータル用に `customer_portal_url` が入っている（任意・フォールバック）
- **Manage plan** 用に `polar_customer_id` と **`POLAR_ORGANIZATION_ACCESS_TOKEN`** が揃っている（推奨）

**補足:** Webhook 未接続のまま購入しても `plan_type` は変わらない。接続後は **設定を開き直す**などで再取得する。

---

## 6. Webhook の実装メモ

- Polar は [Standard Webhooks](https://www.standardwebhooks.com/) 準拠。公式 **SDK** の `validateEvent` / `validate_event` 利用が確実（[delivery ドキュメント](https://polar.sh/docs/integrate/webhooks/delivery)）。
- 自前実装する場合: Secret の **Base64 前提**など、ドキュメントの落とし穴に注意。
- **Worker では本文を生の JSON（raw body）で検証する。** パース後に検証すると失敗しやすい。
- Polar 側は **10 秒タイムアウト・最大 10 回再送**などがあるため、重い処理はキューに載せ、**早く 2xx を返す**設計が推奨。
- Webhook パスは **認証ミドルウェアから除外**し、Polar の `POST` をそのまま受ける。
- **ローカル検証:** [Polar CLI](https://polar.sh/docs/integrate/webhooks) の `polar listen` でトンネルしローカルに転送可能。

---

## 7. トラブルシューティング（403 など）

### 7.1 403 の切り分け

Polar の **Organization → Webhooks → 配信ログ** で **HTTP ステータス**を確認します。

| 見え方 | 想定原因 | 対処 |
|--------|----------|------|
| 403、ボディがほぼ空、Cloudflare らしい | WAF / **Bot Fight** 等でブロック | §7.2 |
| 403、Worker が署名エラー（実装により空ボディ） | **`POLAR_WEBHOOK_SECRET`** が Polar の Secret と不一致 | Polar と `wrangler secret put` を **同じ値**に再設定し再配信 |
| 401 / 404 / 3xx | URL・リダイレクト | [Polar トラブルシュート](https://polar.sh/docs/integrate/webhooks/delivery) |

**ホストの注意:** `*.workers.dev` には自社ゾーンの Bot 設定が効かない場合もある。**カスタムドメイン**を Worker に割り当てていると、そのゾーンの **Security** が Webhook の `POST` に効き **403** になり得ます。

### 7.2 Bot Fight Mode（Polar 公式の注意）

- Bot Fight が有効だと、正規の Webhook も **403** になることがある。
- **Polar の送信元 IP を Allow list にしても直らない**場合がある。
- 対処例: Cloudflare **Security → Bots** で **Bot Fight Mode**（や Super Bot Fight）をオフ、またはルール調整。詳細は [HTTP 403（Troubleshooting）](https://polar.sh/docs/integrate/webhooks/delivery)。

**カスタムドメインがある場合の操作例**

1. [Cloudflare ダッシュボード](https://dash.cloudflare.com) → 該当ゾーン  
2. **Security → Bots** で Bot 対策を緩める  
3. **Security → Events** で `/billing/polar/webhook` の `POST` が **Block** されていないか確認  

`workers.dev` のみの場合は、**Polar 配信ログ**と **`wrangler tail`** で「Worker まで届いているか」を切り分けます。

```bash
cd server
npx wrangler tail voxera-api
```

**何も出ない**のに Polar だけ 403 ならエッジ側の疑い。**IP Allowlist だけでは直らない**点は [Webhook delivery](https://polar.sh/docs/integrate/webhooks/delivery) にも記載があります。

### 7.3 Manage plan / 汎用ポータルの動作確認

1. Webhook を再送するかサブスクイベントを発生させる  
2. アプリで **設定を開き直す**（前面へ）し、プラン表示を確認  
3. **Manage plan** で Polar ポータルが開けば OK  

---

## 8. 本番前チェックリスト

- [ ] 購入・解約・更新の Webhook を端到端で確認した（Polar のテストカード等で可）  
- [ ] 署名検証が本番 Secret と一致している  
- [ ] Checkout に `user_id` または確実な外部キー（`reference_id` / `external_customer_id`）が載っている  
- [ ] Cloudflare で Webhook がブロックされていない（403 切り分け済み）  
- [ ] Worker がタイムアウト内に応答する、または非同期化している  
- [ ] アプリで設定を開き直したあと Pro 表示・Manage plan が期待どおり  

---

## 9. 参考リンク

- [Polar ドキュメント](https://polar.sh/docs)
- [Setup Webhooks](https://polar.sh/docs/integrate/webhooks)
- [Webhook delivery & 署名](https://polar.sh/docs/integrate/webhooks/delivery)
- [Customer Session API](https://polar.sh/docs/api-reference/customer-portal/sessions/create)
- [Customer Portal 機能](https://polar.sh/docs/features/customer-portal)
- [Migrate to Polar](https://polar.sh/docs/migrate)（別ストアからの移行用 CLI）
- Worker デプロイ・URL: [server/README.md](../server/README.md)

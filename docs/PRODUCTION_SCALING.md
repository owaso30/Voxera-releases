# 本番向けスケールと運用ガイド

この文書は、**Voxera の API プロキシ（Cloudflare Worker）**と**デスクトップアプリ**が、負荷や悪用にどう対応しているかを説明します。リリース前の確認や、将来の拡張（ジョブキューなど）を検討するときの参照用です。

---

## この文書で分かること

1. **1 回の音声入力がサーバー上でどう流れるか**（同期パイプラインの前提）  
2. **どこで「待たせる／断る」か**（レート制限の階層）  
3. **コストや利用量がどこに記録されるか**（D1 と課金キー）  
4. **異常をどう知らせるか**（Discord）  
5. **まだやっていないこと**（ジョブキュー）と、入れるならどんな形が自然か  

コードの所在は末尾の「関連ファイル一覧」にまとめています。

---

## 全体像：誰が何を守っているか

Voxera では、大きく分けて**三つの層**が負荷とコストを抑えます。

| 層 | 役割（一言） |
|----|----------------|
| **Cloudflare Worker** | 認証のあと、**誰向けの上限か**を判定し、超えたら **HTTP 429** で応答する。Groq / OpenAI へはここから中継し、上流が混んでいれば**自動リトライ**する。 |
| **D1 データベース** | **月ごと・ユーザー（または Free 時は IP）単位**で、OpenAI トークン数や Groq 利用の推定値を積み上げる。 |
| **デスクトップアプリ** | プロキシへ送る間隔を**自分で空ける**（スロットリング）。録音が異常に長いときは**切り詰める**。パイプライン失敗時は**指数バックオフで再試行**する。 |

「キューに入れて順番に処理する」方式は**まだ入っていません**。今は**同期で処理しつつ、429 とリトライで平準化する**設計です。キューは負荷がさらに増えた段階の選択肢として後半で説明します。

---

## 1 リクエストの流れ（同期パイプライン）

対応言語で転写結果が十分な長さのとき、アプリは可能なら次の**1 本の HTTP リクエスト**にまとめます（Groq 転写 → Worker 内で OpenAI 校正。短文は校正スキップ）。

```
アプリ  →  POST /v1/pipeline/transcribe  →  Worker
                                              ↓
                                    Groq で音声転写
                                              ↓
                              （必要なら）OpenAI で校正
                                              ↓
アプリ  ←  JSON（転写テキスト ＋ 校正文）  ←  Worker
```

**メリット**: アプリとサーバの往復が 1 回で済み、体感レイテンシとクライアント側の複雑さを抑えられる。  
**デメリット**: Worker の 1 リクエストが Groq 完了までブロックする。同時アクセスが非常に多いと、タイムアウトや 429 が増えやすい（その緩和策がレート制限とリトライ、将来はキュー）。

転写だけ・校正だけを別 API で叩く経路（`/openai/v1/audio/transcriptions` や `/openai/v1/chat/completions`）も従来どおりプロキシされます。パイプラインはその「合体版」だと考えると分かりやすいです。

---

## レート制限：どの順でチェックされるか

Worker は「このリクエストを通していいか」を、**複数のルール**で見ます。イメージとしては次のような**順番のゲート**です（実装の細部は `server/src/index.js`）。

1. **グローバル上限**  
   全ユーザーの Groq / OpenAI 呼び出しを、**1 分あたりの合計**で数え、設定値を超えたら 429。  
   既定の数値は **`server/src/constants.js`**。本番だけ変える場合は `wrangler.toml` の `[vars]` 等で **同名の環境変数**（例: `GLOBAL_GROQ_RPM`）を指定。0 以下は「無効」。

2. **Free 利用者**  
   課金キーは **`free:<クライアントIP>`**。このキーについて、**1 分あたりのリクエスト数**に上限（`FREE_RATE_LIMIT`）。超えたら 429。

3. **Pro 利用者（ログイン済み）**  
   - まず **同じ IP から来る Pro リクエスト全体**に、IP 用の上限（`PRO_IP_RATE_LIMIT`）。  
   - 次に **ユーザー ID ごと**の上限（`PRO_RATE_LIMIT`）。  
   どちらかを超えても 429。  
   **意図**: アカウント共有や Bot っぽい「1 IP から大量の Pro」も抑えつつ、通常の Pro 利用はユーザー単位で公平に制限する。

**カウンタの置き場所**

- **既定**: Cloudflare **KV**（`LICENSE_CACHE`）。キーに応じて INCR し、TTL で 1 分窓を表現します。  
- **オプション**: **Upstash Redis**（`UPSTASH_REDIS_REST_URL` / `UPSTASH_REDIS_REST_TOKEN`）。設定があると、同じ制限ロジックを Redis 側の INCR＋EXPIRE で行います（複数エッジでの一貫性が欲しいとき向け）。

Worker のレート・グローバル RPM・429 既定などの**数値の単一の定義**は `server/src/constants.js` です（例: Pro 60/分、Free 15/分、Pro IP 300/分、グローバル Groq 2000/分・OpenAI 1600/分）。**デプロイ環境だけ変える**ときは `wrangler.toml` の `[vars]` に**同名の環境変数**を足します（`wrangler.toml` 先頭コメント参照）。デスクトップの `proxy_client_rpm` は `core/api_throttle.py` で Free 時は 15、Pro 時は 60 を上限としてクリップされます。

---

## 上流 API（Groq / OpenAI）へのリトライ

Worker が Groq や OpenAI を呼んだとき、**429・502・503** が返ることがあります（混雑や一時障害）。その場合 Worker は**指数バックオフ**で数回まで再試行します。試行回数や待ち時間の上限は `server/src/constants.js` の `UPSTREAM_*` で定義されています。

デスクトップ側でも、**パイプライン用の HTTP クライアント**（`core/transcriber.py`）が同様に 429 / 503 を見て再試行します。Groq のレートが厳しい前提で、「プロキシが通しても上流が落ちる」ケースを拾うための二重の安全策です。

---

## アプリ側のスロットリングと録音の上限

### プロキシへの POST を間引く

`core/api_throttle.py` が **`effective_pipeline_proxy_rpm`** で実効 RPM を決め、**プロキシへの POST の最小間隔**を空けます。`settings.json` の **`proxy_client_rpm`**（既定 60）と、ログイン中かつ Pro かどうかにより、サーバー上限（Free 15/分・Pro 60/分）を超えないようクリップします（0 は間隔なし）。連打緩和と 429 回避の両立が目的です。

**適用タイミング**: プロキシのパイプライン（`transcribe_pipeline`）を使う直前だけです。**API キーで Groq に直接繋ぐモード**には影響しません。

### 録音が長すぎる場合

**`max_recording_duration_sec`**（既定 300 秒。0 で「切り詰めなし」）を超えた分は、転写に回す前に**先頭から指定秒数だけ**使います（`engine_main.py`）。異常に長いファイルや操作ミスによるコスト増を防ぐためです。

---

## 悪用対策：リクエストサイズの上限

Worker は、本文が大きすぎるリクエストを**先に拒否**します（メモリやタイムアウトの抑制）。

| 対象 | 定数名（参考） | ざっくりした意味 |
|------|----------------|------------------|
| 音声（転写・パイプライン） | `MAX_AUDIO_BODY_BYTES` | おおむね 25MiB 前後まで |
| チャット JSON | `MAX_CHAT_BODY_BYTES` | 512KiB まで |
| Authorization ヘッダの長さ | `MAX_AUTH_TOKEN_CHARS` | 異常に長いトークンを弾く |

これより長い音声が必要な場合は、**クライアントで分割して複数回送る**、または将来**キュー＋チャンク転写**など、別設計が必要になります。

---

## 利用量の記録（D1）と課金キー

### 何が記録されるか

テーブル **`api_usage_monthly`**（マイグレーション `0004_api_usage_monthly.sql`）に、**暦月（YYYY-MM）**と**課金キー**ごとに次が加算されます。

- **OpenAI**: 応答に含まれる **`usage.total_tokens`** と、リクエスト回数。  
- **Groq**: リクエスト回数と、**音声の長さの推定（秒）**。  
  - リクエストの `Content-Length` から粗く推定し、Groq の応答に `segments` がある場合は **`end` の最大値**と比べて大きい方を採用する、というイメージです（正確な課金秒ではなく、運用・傾向把握用の近似）。

### 課金キー（`billing_key`）とは

- **Pro（ログイン）**: そのユーザーの **ユーザー ID**。  
- **Free（アプリトークンのみ）**: **`free:<IP>`**。  
  同じ月の同じキーに対して行が 1 本あり、リクエストのたびに列が増えていきます。

記録自体は **`ctx.waitUntil`** でバックグラウンド実行し、ユーザーへの応答を遅らせないようにしています（`server/src/usage.js`）。

### アプリから見える場所

**`GET /auth/session`** の JSON に、当月分のサマリ **`api_usage_this_month`** が含まれます。デスクトップは **`account_manager.api_usage_this_month`** として保持できます（表示や将来の UI 用）。

### 管理側（全 `billing_key` を画面で見る）

Secret **`VOXERA_OPS_API_KEY`** を `wrangler secret put VOXERA_OPS_API_KEY` で設定すると、次の URL が有効になります（未設定時は **404** で経路を隠します）。

- **`GET /ops/usage`** … **HTML**（当月集計＋テーブル。前月／翌月リンクあり）  
- **`GET /ops/usage?month=YYYY-MM`** … 指定月  
- **`GET /ops/usage?format=json`** … **JSON**（`summary` と `rows`。スクリプトやスプレッドシート取り込み向け）  
- **`limit=1`〜`500`** … テーブル行の上限（既定 200）。並び順は **OpenAI トークン降順**。

**ブラウザで開くとき**: 初回は **401** になり、**Basic 認証**のダイアログが出ます。**ユーザー名は任意**、**パスワードに `VOXERA_OPS_API_KEY` と同じ文字列**を入力してください（`ops` / `<キー>` の形でも可）。**curl** や監視ツールでは `Authorization: Bearer <キー>` でも可。

**CLI だけで見る場合**（キー不要・ダッシュボード権限があれば）:

```bash
cd server
npx wrangler d1 execute voxera --remote --command "SELECT * FROM api_usage_monthly WHERE month = '2026-03' ORDER BY openai_tokens DESC LIMIT 50"
```

---

## 監視とアラート（Discord のみ）

**429 の多発**も**月次の利用量閾値超え**も、`server/src/alerts.js` の **`postOpsAlert`** から **Discord Incoming Webhook**（`POST` + JSON `{"content":"…"}`）へだけ送ります。**Secret `DISCORD_ALERT_WEBHOOK_URL`**（または **`VOXERA_DISCORD_WEBHOOK_URL`**）必須。`https://discord.com/api/webhooks/...`（または `discordapp.com`）以外の URL は拒否します。本文は **最大 2000 文字**に切り詰め。

### Incoming Webhook URL の作り方（Discord 側）

Discord は「サーバー」＝あなた（またはチーム）が作った**コミュニティ単位**のスペースです。**そのサーバー内のテキストチャンネル**に Webhook をぶら下げ、そこへ Worker が投稿します。

1. **ブラウザ**で [Discord](https://discord.com/) にログインするか、**デスクトップアプリ**を開く。  
2. 左のサーバー一覧から、通知を出したい**サーバーを選択**。  
3. 投稿先にしたい**テキストチャンネル**の上で、チャンネル名をクリックするか、チャンネルを**右クリック**して **「チャンネルの編集」**（または **歯車アイコン**）を開く。  
4. 左メニューから **「連携サービス」**（英語 UI では **Integrations**）を選ぶ。  
5. **「ウェブフック」**（**Webhooks**）を開き、**「新しいウェブフック」** / **Create Webhook** を押す。  
6. **名前**（例: `Voxera Alerts`）は任意。**投稿先チャンネル**が意図したものか確認する。  
7. **「ウェブフック URL をコピー」** / **Copy Webhook URL** で `https://discord.com/api/webhooks/数字/文字列` 形式の URL をコピーする。  
8. ターミナルで `cd server` のうえ **`npx wrangler secret put DISCORD_ALERT_WEBHOOK_URL`** を実行し、貼り付けて Enter（リポジトリに書かない）。

**注意**: Webhook URL は**パスワード同然**です。公開リポジトリ・チャット・スクショに載せない。漏れたら Discord の同じ画面から **Webhook を削除**して再発行する。サーバーで **「Webhook の管理」** などの権限がない場合は、サーバー管理者にチャンネル作成と Webhook 作成を依頼する。

### A. 429 が短時間に多発したとき

- **目的**: 混雑・攻撃・上流レートで 429 が増えていることを即座に知る。  
- **動き**: 一定**時間窓**内の 429 件数が**閾値**を超えたら Discord へ通知。**クールダウン**（`ALERT_WEBHOOK_COOLDOWN_SECONDS`）で連投を抑止。  
- **集計に含まれる 429**: Groq/OpenAI 上流の最終 429、パイプライン内 OpenAI の 429、`GLOBAL_*_RPM` 由来の 429。**ユーザー別／IP 別レートで返した 429 は含めません**。  
- **調整**: `ALERT_429_THRESHOLD`, `ALERT_429_WINDOW_MINUTES`, `ALERT_WEBHOOK_COOLDOWN_SECONDS`（`wrangler.toml` コメント参照）。

### B. 月次の OpenAI / Groq が閾値を超えたとき

- **目的**: コスト・異常利用の早期検知。  
- **動き**: Cron（`[triggers] crons`）で `runUsageMonthlyAlerts` が、当月の D1 集計を見て閾値超えなら Discord へ通知。**メトリクス種別ごとに月 1 回**（KV キーで抑止）。**送信が成功したときだけ**抑止フラグを立てます。  
- **閾値（`[vars]`、0 以下は無効）**  
  - **`USAGE_MONTHLY_TOKEN_ALERT_THRESHOLD`**: 全 `billing_key` の **openai_tokens** 合計。  
  - **`USAGE_MONTHLY_GROQ_REQUESTS_ALERT_THRESHOLD`**: **groq_requests** 合計（API 呼び出し回数の目安）。  
  - **`USAGE_MONTHLY_GROQ_SECONDS_ALERT_THRESHOLD`**: **groq_audio_seconds_est** 合計（推定音声秒。課金の厳密な秒数ではない）。  

**Discord Webhook URL が無い**と、閾値を置いても通知は送られません。

---

## ジョブキュー（未実装）：なぜ検討するか、何をするか

**現状の限界**: パイプラインは「1 リクエスト＝処理が終わるまで待つ」ため、同時接続や長い音声が増えると、Worker の実行時間や Groq のキューと直結します。レート制限とリトライで**捌ける範囲**は広がりますが、**「順番待ちリスト」として明示的にキューイングする**わけではありません。

**キューを入れると変わること**:

1. アプリはまず**小さいリクエスト**で「ジョブを受け付けた」ことだけ確かめる。  
2. 音声ファイルは **R2 など**に置き、キューには**場所とメタデータ**だけ載せる。  
3. **別のワーカー**（Cloudflare Queues の Consumer、または VPS 上の Node/Python）がキューを順に取り出し、Groq → OpenAI を実行。  
4. 結果を D1 / KV / オブジェクトストレージに書き、アプリは **ジョブ ID でポーリング**するか、将来は WebSocket 等で通知。

**技術の例**:

- **Cloudflare Queues ＋ R2**: いまのインフラに近い。Consumer の CPU 時間に注意し、重い処理は外部ワーカーに逃がす構成もあり。  
- **BullMQ（Redis）**: Node でキュー処理を書きやすい。  
- **Celery**: Python 中心なら。プロキシとは別ホストで動かすイメージ。

アプリ側は「同期パイプライン」モードと「ジョブ投入＋結果取得」モードの**切り替え**が必要になります。長尺音声は**サーバ側チャンク**や**複数ジョブ**など、プロダクト要件とセットで設計します。

---

## デプロイ時の注意（D1 マイグレーション）

利用量テーブルが無い環境では、`recordApiUsageDelta` は**失敗を握りつぶして**プロキシ自体は動きますが、**集計は残りません**。本番に上げる前に、**`wrangler d1 migrations apply`（本番は `--remote`）**で `api_usage_monthly` が作られていることを確認してください。

---

## 関連ファイル一覧

| 内容 | パス |
|------|------|
| Worker のルーティング・プロキシ・パイプライン・レート制限・管理 `/ops/usage` | `server/src/index.js` |
| 利用量の加算・Upstash・月次アラート・一覧用 D1 クエリ | `server/src/usage.js` |
| Discord 運用通知 | `server/src/alerts.js` |
| 上限の数値定数 | `server/src/constants.js` |
| Cron・KV・D1・コメント付き変数 | `server/wrangler.toml` |
| プロキシ POST の間隔 | `core/api_throttle.py` |
| パイプライン HTTP とクライアント側リトライ | `core/transcriber.py` |
| `proxy_client_rpm` / `max_recording_duration_sec` の既定 | `core/settings.py` |
| 録音データの切り詰め | `engine_main.py` |
| セッションと `api_usage_this_month` | `core/account.py` |

---

## 本番前チェックリスト

- [ ] D1 に `api_usage_monthly` が存在する（マイグレーション適用済み）  
- [ ] `APP_TOKEN`、Groq / OpenAI キー、Google / Polar 関連の secret が本番用で設定されている  
- [ ] 必要なら Upstash を設定し、レート制限の挙動を確認した  
- [ ] `GLOBAL_*_RPM` が想定トラフィックに対して妥当か検討した  
- [ ] 運用通知用に `DISCORD_ALERT_WEBHOOK_URL` を設定し、429・月次の閾値（`USAGE_MONTHLY_*`）を必要に応じて設定した  
- [ ] 運用で利用量を画面確認する場合は `VOXERA_OPS_API_KEY` を設定した  
- [ ] さらにスケールが必要になったら、上記「ジョブキュー」の節をタスクに落とす  

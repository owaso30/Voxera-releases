# LP 公開（Cloudflare 王道ルート）

本番の LP トップは **`https://voxera-voiceapp.com/`**（サブパスなし）を想定。問い合わせは **メール転送のみ**（送信専用 SMTP やサーバーフォーム不要）で運用する手順。

## 前提

- ドメインの **DNS を Cloudflare に向ける**（レジストラでネームサーバーを Cloudflare に変更、または Cloudflare でドメイン取得）。
- 静的ファイルは **`landing/`** にまとまっている（HTML/CSS/JS と **`landing/assets/`** の画像・ファビコン）。PyInstaller の成果物 **`dist/`** とは無関係。

### Windows ダウンロードリンク

`landing/site-config.js` の **`VOXERA_DOWNLOAD_WIN_URL`** を設定すると、Windows ボタンはその URL を優先して開く。未設定なら GitHub Releases API から `.exe` アセットを自動選択する。

## 1. Cloudflare Pages

1. Cloudflare ダッシュボード → **Workers & Pages** → **Create** → **Pages** → Git 連携でこのリポジトリを選択。
2. プロジェクトの **Settings → Environment variables** で **ビルド時**に次を追加する（**重要**）:
   - **Variable name**: `SKIP_DEPENDENCY_INSTALL`
   - **Value**: `1`  
   このリポジトリのルートに **デスクトップアプリ用の `requirements.txt`** があるため、Pages が自動で `pip install` を走らせます（ログに sounddevice / evdev などが出る）。LP には不要で、ビルド失敗や遅延の原因になります。
3. ビルド設定:
   - **Root directory（Advanced）**: **`landing`**（リポジトリルートではなく `landing` フォルダをサイトのルートとして使う）
   - **Framework preset**: **None**
   - **Build command**: **空**（または `exit 0` のみ。コピーや結合は不要）
   - **Build output directory**: **`/`**（ルートディレクトリ直下をそのまま公開）
4. デプロイ後、`*.pages.dev` の URL で表示確認（`index.html` が `/` に出ること）。

### ビルドが「running build command」で落ちるとき

- 上記 **`SKIP_DEPENDENCY_INSTALL=1`** が入っているか確認する。
- **Root directory** が **`landing`** になっているか確認する。
- **Build command** を空にして **Retry deployment**。

### ローカル確認

`landing/` をそのまま静的サーバーのドキュメントルートにすればよい（`file://` でも `landing/assets/` への相対パスは通る）。

## 2. カスタムドメイン（apex = トップ）

1. Pages プロジェクト → **Custom domains** → ドメインを追加。
2. **ルート（`voxera-voiceapp.com`）** を選ぶ。Cloudflare が DNS（プロキシ付き）を案内するので従う。
3. `www` も使う場合は **Redirect Rules** などで `www` → apex か apex → `www` に一本化するとよい（手順は下記）。

これで **LP のトップは常にドメイン直下**（`/landing/` ではない）。

### 2.1. Redirect Rules で `www` → ルート（例: `www.voxera-voiceapp.com` → `voxera-voiceapp.com`）

1. **DNS** で `www` が Cloudflare 経由で答えられるようにする（リダイレクトをかけるには `www` への問い合わせが一度エッジに来る必要がある）。  
   - 例: **名前** `www`・**タイプ** `CNAME`・**ターゲット** `@`（または apex の Pages 用ホスト）・**プロキシ状態 ON（オレンジの雲）**。
2. Cloudflare ダッシュボードで **`voxera-voiceapp.com` ゾーン**を開く。
3. 左メニュー **Rules**（ルール）→ **Redirect Rules**（リダイレクトルール）→ **Create rule**（ルールを作成）。
4. 例:
   - **Rule name:** `www to apex`
   - **If incoming requests match…:** _Custom filter expression_ を選び、式を次にする（ドメインは自分のものに置き換え）:
     ```txt
     (http.host eq "www.voxera-voiceapp.com")
     ```
     （ビルダー式なら「Field: Hostname」「Operator: equals」「Value: www.voxera-voiceapp.com」でも可。）
   - **Then…:** _URL redirect_ を選ぶ。
   - **Type:** _Dynamic_。
   - **Expression**（リダイレクト先）:
     ```txt
     concat("https://voxera-voiceapp.com", http.request.uri.path)
     ```
   - **Status code:** _301_（恒久的な転送）。
   - **Preserve query string**（クエリ文字列を保持）を **オン** にする（ある場合）。
5. **Deploy** / 保存する。

ブラウザで `https://www.voxera-voiceapp.com/任意のパス?x=1` を開き、`https://voxera-voiceapp.com/任意のパス?x=1` に飛べば成功。

**apex → `www` に寄せたい場合**は、式のホストと `concat` の URL を入れ替える（例: 条件を `(http.host eq "voxera-voiceapp.com")`、転送先を `https://www.voxera-voiceapp.com` 基準にする）。LP をルート URL に置く運用なら **www → apex** が一般的。

公式: [Single Redirects](https://developers.cloudflare.com/rules/url-forwarding/single-redirect/)

## 3. 問い合わせ（mailto）

LP の Contact（`landing/contact.html`）は **`mailto:contact@voxera-voiceapp.com`** のボタンのみです。訪問者の **メールアプリが開き、ユーザーが送信したときだけ** 運営に届きます（サーバー側のフォーム POST やメール API は使いません）。

### Email Routing（受信）

`contact@voxera-voiceapp.com` を **Cloudflare Email Routing**（またはレジストラ／ホストの転送）で、実際に読む Gmail 等へ転送すると運用しやすいです。DNS の **MX** はメール受信用に合わせる。

## 4. 本番前チェック

- [ ] Contact のボタンでメールクライアントが開き、宛先が **contact@voxera-voiceapp.com** になっている
- [ ] （Email Routing 利用時）テストメールが受信箱に届く
- [ ] `https://voxera-voiceapp.com/` でヒーロー画像・ファビコンが表示される

## 5. Google 検索（インデックス・Search Console）

国内向けに **日本語のみ**を公開し、トップは **ルート（`/`）**で直接配信する（`/ja/` は廃止）。重複 URL（`/index.html`・旧 `/ja/…`・`http`・`www`）は **正規 URL へ 301** し、サイトマップで主要ページを明示すると、Search Console の「ページにリダイレクトがあります」「検出–インデックス未登録」の改善につながりやすいです。

### 5.1 リポジトリ側（`landing/`）

- **`_redirects`**（Cloudflare Pages がデプロイ時に解釈）で次を 301 しています:
  - 旧 `/ja`・`/ja/`・`/ja/index.html` → `/`
  - 旧 `/ja/faq.html` 等 → 拡張子なしの正規 URL（`/faq` 等）へ 301
  - **書かない:** `/index.html` → `/`（Pages が `/` と `index.html` を相互解決するため **ERR_TOO_MANY_REDIRECTS** になる）
  - **書かない:** `/faq` → `/faq.html` のような逆方向ルール（同上）
  - サイト内リンク・sitemap・canonical は **拡張子なし**（`/faq` 等）で統一する。`/index.html` 直アクセスは 200 のままでも canonical が `/` を指せば SEO 上は問題になりにくい
- **`sitemap.xml`** にルートのトップ・`faq` / `contact` / `privacy` / `upgrade` / `install-windows` を列挙
- 各 HTML の **`link rel="canonical"`** は `https://voxera-voiceapp.com/...`（**www なし**・`/ja/` を含めない）で統一

デプロイ後、Search Console で **サイトマップ** `https://voxera-voiceapp.com/sitemap.xml` を送信し直すとよいです。

### 5.3 「代替ページ（適切な canonical タグあり）」について

Search Console に `https://voxera-voiceapp.com/faq` や `https://voxera-voiceapp.com/?ref=producthunt` が出る場合の意味と対処:

| URL | 原因 | 対処 |
|-----|------|------|
| `/faq` | 本番 HTML の `canonical` がまだ `/faq.html` を指している（アクセス URL と不一致） | リポジトリどおり **拡張子なし**の canonical に揃えて **デプロイ**（`_redirects` で `.html` → 拡張子なしも 301） |
| `/?ref=producthunt` 等 | トラッキング用クエリ付き URL は正規の `/` への重複 | canonical を `/`（クエリなし）で統一済み。必要なら Cloudflare ダッシュボードの Redirect Rules で `/?ref=*` → `/` を設定（`_redirects` の `/?ref=:ref` はループの原因になりやすい） |

いずれも **正規 URL 側がインデックスされれば SEO 上は問題なし**。デプロイ後に Search Console で **修正を検証** を実行する。

### 5.2 Cloudflare ダッシュボード側（必須に近い）

次は **HTML だけでは直らない** ため、ゾーン / Pages の設定で有効にしてください。

1. **SSL/TLS** → **Edge Certificates** → **Always Use HTTPS** を **オン**（`http://` → `https://` の 301）。
2. **`www` を使う場合**は [§2.1](#21-redirect-rules-で-www--ルート例-wwwvoxera-voiceappcom--voxera-voiceappcom) の **Redirect Rules** で `www` → apex（または運用方針どおり一本化）。

## 関連ファイル

| 用途 | パス |
|------|------|
| LP 本体 | `landing/`（`index.html` 等） |
| 301 リダイレクト | `landing/_redirects`（Pages） |
| サイトマップ | `landing/sitemap.xml` |
| クローラー | `landing/robots.txt` |
| 画像・ファビコン | `landing/assets/` |
| 問い合わせ | `landing/contact.html`（mailto） |

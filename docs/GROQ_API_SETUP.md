# API設定ガイド

Voxera では2種類のAPIを使用します。

| 用途 | API | 必須/任意 |
|------|-----|----------|
| **音声転写** | Groq (Whisper Large v3 Turbo) | 必須 |
| **カスタム指示・校正** | OpenAI互換LLM | 任意 |

---

## 1. Groq API（音声転写用 - 必須）

音声をテキストに変換するために使用します。

### APIキーの取得

1. [Groq Console](https://console.groq.com/) にアクセスしてアカウントを作成
2. [API Keys](https://console.groq.com/keys) ページで「Create API Key」をクリック
3. APIキー（`gsk_` で始まる文字列）をコピーして安全に保管

**無料プランでもAPIキーを取得できます（クレジットカード不要）。**

### 設定方法

**方法1: 設定画面から（推奨）**

1. Voxera を起動
2. ⚙ ボタンで設定画面を開く
3. 「Groq API設定」セクションにAPIキーを入力して「保存」

**方法2: .envファイル**

```env
GROQ_API_KEY=gsk_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

### 料金

| プラン | 料金 |
|--------|------|
| 無料 | $0（クレジットカード不要、レート制限あり） |
| Developer | Whisper: $0.04/時間（従量課金） |

---

## 2. LLM API（カスタム指示・校正用 - 任意）

テキストの校正（句読点追加・漢字変換）やカスタム指示の実行に使用します。
未設定の場合、校正・カスタム指示はスキップされます。

### 対応サービス

OpenAI互換APIであればどのサービスでも利用可能です。

| サービス | エンドポイントURL | APIキー取得先 |
|----------|------------------|--------------|
| OpenAI | （空欄のまま） | https://platform.openai.com/api-keys |
| DeepSeek | `https://api.deepseek.com/v1` | https://platform.deepseek.com/api_keys |
| Groq (LLM) | `https://api.groq.com/openai/v1` | https://console.groq.com/keys |
| OpenRouter | `https://openrouter.ai/api/v1` | https://openrouter.ai/keys |
| Ollama (ローカル) | `http://localhost:11434/v1` | 不要（任意の文字列） |

> モデル比較の詳細は [MODEL_COMPARISON.md](MODEL_COMPARISON.md) を参照してください。

### 設定方法

設定画面の「LLM API設定」セクションで以下を入力:

1. **エンドポイントURL** — 空欄の場合は OpenAI のデフォルト
2. **モデル名** — 例: `gpt-4o-mini`, `deepseek-chat`, `llama-3.3-70b-versatile`
3. **APIキー** — 各サービスから取得したキー

「保存」を押すと接続テストが自動実行されます。

---

## 動作確認

設定画面のステータス表示で確認できます:

| 表示 | 意味 |
|------|------|
| ✅ 接続成功（モデル名） | 正常に動作 |
| ✅ Groq APIキーが設定されています | Groq API 正常 |
| ⚠️ 未設定 | APIキーが未入力 |
| ❌ 接続失敗 | キー・URL・モデル名のいずれかが不正 |

## トラブルシューティング

| 問題 | 解決策 |
|------|--------|
| APIキーが認識されない | アプリを再起動、または設定画面から再保存 |
| 接続失敗 | エンドポイントURL・モデル名・APIキーを確認 |
| Rate limit exceeded | 無料プランの制限。時間をおいて再試行 |
| 校正が効かない | ネットワーク接続、Google サインイン、月間上限（無料プラン）を確認。アプリを再起動して再試行 |

## 参考リンク

- [Groq Console](https://console.groq.com/)
- [OpenAI Platform](https://platform.openai.com/)
- [DeepSeek Platform](https://platform.deepseek.com/)
- [OpenRouter](https://openrouter.ai/)
- [Ollama](https://ollama.com/)

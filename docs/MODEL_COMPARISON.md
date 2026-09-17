# LLM設定ガイド & モデル比較

Voice Input App のカスタム指示・文章校正で使用するLLMの設定方法と、主要モデルの比較です。

## エンドポイント設定

設定画面の「LLM API設定」で、**エンドポイントURL**・**モデル名**・**APIキー** を指定できます。
OpenAI互換APIであればどのサービスでも利用可能です。

| サービス | エンドポイントURL | APIキー取得先 |
|----------|------------------|--------------|
| OpenAI | （空欄のまま） | https://platform.openai.com/api-keys |
| OpenRouter | `https://openrouter.ai/api/v1` | https://openrouter.ai/keys |
| Groq (LLM) | `https://api.groq.com/openai/v1` | https://console.groq.com/keys |
| Together AI | `https://api.together.xyz/v1` | https://api.together.xyz/settings/api-keys |
| Fireworks AI | `https://api.fireworks.ai/inference/v1` | https://fireworks.ai/account/api-keys |
| DeepSeek | `https://api.deepseek.com/v1` | https://platform.deepseek.com/api_keys |
| LM Studio (ローカル) | `http://localhost:1234/v1` | 不要（任意の文字列） |
| Ollama (ローカル) | `http://localhost:11434/v1` | 不要（任意の文字列） |

> **ヒント**: エンドポイントURLを空欄にすると OpenAI のデフォルトAPI (`https://api.openai.com/v1`) が使用されます。

## モデル比較

### クラウドモデル（推奨）

| モデル名 | サービス | 入力単価 ($/100万tok) | 出力単価 ($/100万tok) | コンテキスト | 速度 | 品質 |
|----------|---------|----------------------|----------------------|-------------|------|------|
| `gpt-4o-mini` | OpenAI | $0.15 | $0.60 | 128K | 速い | ★★★★ |
| `gpt-4o` | OpenAI | $2.50 | $10.00 | 128K | 中速 | ★★★★★ |
| `gpt-4.1-nano` | OpenAI | $0.10 | $0.40 | 1M | 最速 | ★★★★ |
| `gpt-4.1-mini` | OpenAI | $0.40 | $1.60 | 1M | 速い | ★★★★☆ |
| `claude-3-5-haiku-20241022` | OpenRouter | $0.80 | $4.00 | 200K | 速い | ★★★★ |
| `claude-sonnet-4-20250514` | OpenRouter | $3.00 | $15.00 | 200K | 中速 | ★★★★★ |
| `deepseek-chat` | DeepSeek | $0.14 | $0.28 | 64K | 速い | ★★★★ |
| `deepseek-reasoner` | DeepSeek | $0.55 | $2.19 | 64K | 中速 | ★★★★☆ |
| `gemini-2.5-flash` | OpenRouter | $0.15 | $0.60 | 1M | 最速 | ★★★★ |
| `llama-3.3-70b-versatile` | Groq | $0.59 | $0.79 | 128K | 超高速 | ★★★☆ |
| `llama-3.1-8b-instant` | Groq | $0.05 | $0.08 | 128K | 超高速 | ★★★ |
| `mistral-small-latest` | Together AI | $0.10 | $0.30 | 32K | 速い | ★★★☆ |
| `Qwen/Qwen2.5-72B-Instruct-Turbo` | Together AI | $0.12 | $0.18 | 128K | 速い | ★★★★ |

### ローカルモデル（無料・プライバシー重視）

| モデル名 | 推奨ツール | VRAM目安 | 品質 | 備考 |
|----------|-----------|---------|------|------|
| `llama3.2:3b` | Ollama | 4GB | ★★☆ | 軽量、応答速い |
| `llama3.1:8b` | Ollama | 8GB | ★★★ | バランス型 |
| `gemma2:9b` | Ollama | 8GB | ★★★☆ | 日本語に強い |
| `qwen2.5:14b` | Ollama | 12GB | ★★★★ | 日本語に最適 |
| `任意のGGUFモデル` | LM Studio | - | - | GUIで簡単管理 |

## 用途別おすすめ

### コスパ重視
- **`gpt-4.1-nano`** (OpenAI) — 最安クラスで十分な品質
- **`deepseek-chat`** (DeepSeek) — 安くて日本語が得意
- **`llama-3.1-8b-instant`** (Groq) — 超高速＆最安

### 品質重視
- **`gpt-4o`** (OpenAI) — 最高精度
- **`claude-sonnet-4-20250514`** (OpenRouter) — 文脈理解に優れる

### 速度重視
- **`gpt-4.1-nano`** (OpenAI) — 高速かつ低コスト
- **Groq系モデル** — LPUによる超高速推論
- **`gemini-2.5-flash`** (OpenRouter) — Google最速モデル

### プライバシー重視（ローカル）
- **`qwen2.5:14b`** (Ollama) — データがPCから出ない、日本語対応良好

## 設定例

### OpenAI（デフォルト）
| 項目 | 値 |
|------|---|
| エンドポイントURL | （空欄） |
| モデル名 | `gpt-4o-mini` |
| APIキー | `sk-...` |

### DeepSeek（低コスト）
| 項目 | 値 |
|------|---|
| エンドポイントURL | `https://api.deepseek.com/v1` |
| モデル名 | `deepseek-chat` |
| APIキー | `sk-...` |

### Groq（超高速）
| 項目 | 値 |
|------|---|
| エンドポイントURL | `https://api.groq.com/openai/v1` |
| モデル名 | `llama-3.3-70b-versatile` |
| APIキー | `gsk_...` |

### Ollama（ローカル・無料）
| 項目 | 値 |
|------|---|
| エンドポイントURL | `http://localhost:11434/v1` |
| モデル名 | `qwen2.5:14b` |
| APIキー | `dummy`（任意の文字列） |

## 現在の動作

1. 設定画面で保存時に **接続テスト** を自動実行（モデル名やURLのミスを即座に検知）
2. カスタム指示の実行中にAPI呼び出しが失敗した場合は **トースト通知** でユーザーに通知
3. API未設定時は校正・カスタム指示をスキップ（転写テキストをそのまま使用）

## 参考リンク

- [OpenAI Pricing](https://platform.openai.com/docs/pricing)
- [Groq Pricing](https://console.groq.com/docs/pricing)
- [DeepSeek Pricing](https://platform.deepseek.com/api-docs/pricing)
- [OpenRouter Models](https://openrouter.ai/models)
- [Together AI Models](https://docs.together.ai/docs/inference-models)
- [Ollama Library](https://ollama.com/library)
- [LM Studio](https://lmstudio.ai/)

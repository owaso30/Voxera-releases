/** UI strings (Japanese; mirrors core/i18n.py keys used in web UI) */
export const S = {
  appName: "Voxera",
  /** 設定シェル初回描画前のスプラッシュ */
  settingsBootLoading: "読み込み中…",
  settingsBootLoadingLead: "設定を準備しています。少々お待ちください。",
  /** サイドメニュー・一般設定パネル */
  navGeneral: "一般",
  /** General パネル h1 直下 */
  settingsGeneralPanelLead:
    "サインイン、話す言語の選択、録音の開始／停止に使うキーの設定ができます。",
  /** General 内各カードタイトル */
  settingsGeneralCardApp: "言語",
  settingsGeneralCardHotkey: "録音ショートカット",
  settingsGeneralCardPrivacy: "履歴とデータ",
  navDictionary: "辞書",
  navHistory: "履歴",
  /** サイドメニュー・更新パネル（コロンなし） */
  navUpdates: "アップデート",
  trayToggle: "バーの表示／非表示",
  traySettings: "設定",
  trayQuit: "終了",
  settingsAccount: "アカウント:",
  settingsUsageTitle: "文字起こしの利用量",
  settingsUsageFree: "今期 {used} / {limit} ワード",
  /** Free plan: ワード数カウンタが 0 に戻る日（次クォータの開始日） */
  settingsUsageFreeReset: "ワード数のリセット: {date}",
  settingsUsagePeriod: "期間: {start} – {end}",
  settingsUsageUnlimited: "今期の文字起こしは無制限です",
  settingsUsageLoading: "利用量を読み込み中…",
  settingsStartup: "起動:",
  settingsHotkey: "ホットキー:",
  /** Label beside the key badge row */
  settingsHotkeyCurrent: "割り当て",
  settingsHotkeyRecord: "通常録音",
  settingsHotkeyPaste: "IME を使わず録音",
  settingsHotkeyUnset: "未設定",
  settingsHotkeyClear: "解除",
  settingsHotkeyConflict: "録音ショートカットと重なる組み合わせは使えません。",
  settingsHotkeySaveFailed: "ショートカットを保存できませんでした。",
  settingsHotkeyCapture: "ショートカットを設定",
  settingsHotkeyListening: "キーを押してください… Esc でキャンセル",
  settingsHotkeyChordNext:
    "そのキーを押したまま、2つ目のキーを押してください（離すとキャンセル）。",
  settingsHotkeyCancel: "キャンセル",
  settingsHotkeyUnknown: "対応していないキーです — F キー、英字、または 修飾キー＋キー を試してください。",
  settingsMultilingualHub: "多言語ハブ",
  /** パネル h1 直下の導入（1 段落） */
  settingsMultilingualPanelLead:
    "何も選択していないときに話すと、下で設定した言語・トーンで Voxera が書き起こします。音声を認識する言語は「一般 → 言語」で選べます。",
  /** 上位カードの小見出し（settings-card-title 用） */
  settingsMultilingualCardFeature: "音声からテキストへ",
  /** 下段カードの小見出し */
  settingsMultilingualFormatCard: "書式とスタイル",
  settingsMultilingualHubEnable: "音声を書き言葉に変換する（出力言語とスタイル）",
  settingsMultilingualTarget: "出力言語:",
  settingsMultilingualRegister: "スタイル:",
  settingsMultilingualHint:
    "テキストを選択しているときはハブは使われず、通常どおり編集します。",
  settingsRegisterNeutral: "標準",
  settingsRegisterCasual: "カジュアル",
  settingsRegisterAcademic: "学術・レビュー",
  settingsRegisterBullets: "箇条書き",
  settingsSpecialCommands: "特殊コマンド",
  /** Special commands パネル先頭（h1 直下） */
  settingsSpecialCommandsPanelLead:
    "フレーズを話すと、Voxera が対応するキーを押したように送信します。1つのキーに複数のトリガーを設定する場合はカンマで区切ってください。",
  /** 上段カードの小見出し */
  settingsSpecialCommandsCardTitle: "フレーズ → キー",
  /** Shown under Special commands and Custom instructions when plan is Free */
  settingsProFeatureLocked:
    "Pro 機能です。アップグレード後も、保存した項目はアカウントに残ります。",
  cmdKey: "キー操作",
  cmdTriggers: "トリガー語（カンマ区切り）",
  cmdTriggerPlaceholderEnter: "例: エンターキー, return",
  cmdTriggerPlaceholderTab: "例: タブキー, タブ",
  cmdTriggerPlaceholderBackspace: "例: バックキー, バックスペース",
  cmdAdd: "追加",
  cmdRemove: "削除",
  cmdReset: "リセット",
  settingsPrivacy: "プライバシー:",
  settingsPrivacyMode: "プライバシーモード（履歴を保存しない）",
  settingsInstructions: "カスタム指示",
  settingsInstructionsHint:
    "任意: 文字起こし後（何も選択していないとき）や選択範囲の編集時に、LLM へ追加の指示を与えます。",
  settingsActivePreset: "使用中のプリセット",
  settingsSelectInstruction: "録音ごとに適用する、保存済みの指示を選びます。",
  settingsInstructionPreview: "プレビュー",
  settingsNewInstructionCard: "指示を追加",
  /** モーダルを開くメインボタン */
  settingsNewInstructionCta: "新しい指示を追加",
  /** 新規カスタム指示モーダルの見出し */
  settingsInstructionModalTitle: "新しいカスタム指示",
  settingsNewInstructionHelp:
    "短い名前と、モデルに従わせたいテキストを入力してください。",
  settingsInstructionFieldName: "名前",
  settingsInstructionFieldBody: "指示",
  settingsInstructionTitlePh: "短いラベル",
  settingsInstructionBodyPh: "モデルへのルールやスタイル…",
  settingsDeleteHint: "上のドロップダウンで現在選択しているプリセットを削除します。",
  settingsNoInstruction: "（なし）",
  settingsInstructionTitle: "タイトル:",
  settingsInstructionContent: "内容:",
  settingsAdd: "追加",
  settingsDelete: "削除",
  settingsUpdate: "アップデート:",
  settingsAutoUpdate: "起動時に自動で確認する",
  settingsCheckUpdate: "アップデートを確認",
  /** Update check / silent install workflow (Windows only). */
  settingsCheckUpdateChecking: "確認中…",
  settingsCheckUpdateFail: "アップデートの確認に失敗しました",
  settingsCheckUpdateUpToDate: "最新です（v{version}）",
  settingsUpdatePreparing: "アップデートを準備中…",
  settingsUpdateStarting: "アップデートをダウンロード中…",
  settingsUpdateDownloading: "アップデートをダウンロード中… {pct}%（{mb} / {tmb} MB）",
  settingsUpdateDownloadingNoTotal: "アップデートをダウンロード中… {mb} MB",
  settingsUpdateVerifying: "署名を検証中…",
  settingsUpdateLaunching: "インストールを準備中…（完了後に自動で再起動します）",
  settingsUpdateRestarting: "再起動の準備中…（完了後に自動で再起動します）",
  settingsUpdateCompleted: "アップデートが完了しました",
  settingsUpdateFailed: "アップデートに失敗しました",
  settingsSave: "保存",
  /** OAuth 行の先頭（ボタン外・共通） */
  accountSignInWithPrefix: "次のアカウントでサインイン",
  accountSignInGoogle: "Google",
  accountSignInMicrosoft: "Microsoft",
  accountUpgrade: "Pro にアップグレード",
  accountManage: "プランを管理",
  accountSignOut: "サインアウト",
  /** Shown before email when plan is Pro (uppercase label in UI) */
  accountProBadge: "PRO",
  /** Shown before email when plan is Free */
  accountFreeBadge: "Free",
  /** Shown above locked settings when not signed in */
  settingsLockedHint: "これらの設定を変更するにはサインインしてください。",
  /** Title on disabled nav items that require sign-in (incl. Dictionary, History, hub settings) */
  navSignInRequired: "このセクションを開くにはサインインしてください",
  /** Dictionary 上段カード（h1 直下のリードは dictIntro） */
  settingsDictionaryCardTitle: "登録語",
  /** History パネル h1 直下 */
  settingsHistoryPanelLead:
    "新しい順に表示します。まっさらにしたいときは、ここからすべて消去できます。",
  settingsHistoryCardTitle: "セッションログ",
  historySafetyLead: "不適切な AI 出力は「出力を報告」から報告できます。",
  historyReportOutput: "出力を報告",
  historyNoEntries: "まだ履歴はありません。",
  /** Updates パネル h1 直下 */
  settingsUpdatesPanelLead:
    "ビルド情報の確認、新しいリリースのチェック、起動時に自動で確認するかどうかを選べます。",
  settingsUpdatesCardTitle: "アプリのバージョンと確認",
  dictIntro:
    "追加した語は認識時に優先されます。発音の登録は不要です。登録できるのは最大\u00a0{max}\u00a0語です。現状、日本語の通常入力では OS 標準 IME 変換が優先されます。カスタム辞書は IME が働かない場合（長文・改行あり・非日本語など）に有効になります。",
  dictFreeBanner:
    "Free: 同時に認識へ「使用中」にできるのは最大 {n} 語です。すべての語は保存・同期されたまま残ります。",
  dictActiveLimit:
    "Free プランでは同時に有効化できるのは最大5語です。別の語を選ぶには、いずれかのチェックを外してください。",
  dictSavedShort: "{total} 語を保存済み",
  dictActiveMeterLabel: "認識スロット {active} / {max}",
  dictActiveLabel: "認識に使用",
  dictRemoveWord: "語を削除",
  dictPlaceholder: "語を追加…",
  dictAdd: "語を追加",
  dictCount: "ライブラリ {count} / {max} 語",
  dictEmpty: "まだ語がありません。上から追加してください。",
  historyTitle: "履歴",
  historyClear: "すべて消去",
  historyConfirmClear: "すべての履歴を削除しますか？",
  listening: "認識中...",
  /** After the selection-instruction cap while editing a selection (second line on float bar) */
  floatSelectionTruncated: "超過した音声は破棄しました",
  processing: "処理中",
  ready: "準備完了（{hotkey}）",
} as const;

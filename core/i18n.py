"""
UI string catalog (Japanese).

tr(key) returns the localized string. 国内向けに日本語のみを提供する。
"""
import logging

logger = logging.getLogger(__name__)

_UI_STRINGS = {
    'app.name': 'Voxera',
    'app.ready': '準備完了（{hotkey}）',
    'app.listening': '認識中...',
    'app.processing': '処理中',

    'bar.settings': '⚙',
    'bar.dict': '📖',
    'bar.history': '📋',
    'bar.exit': '×',

    'tray.toggle': 'バーの表示／非表示',
    'tray.settings': '設定',
    'tray.quit': '終了',

    'settings.title': '一般',
    'settings.language': '言語:',
    'settings.groq_api': 'Groq API（音声認識）:',
    'settings.groq_placeholder': 'Groq API キーを入力',
    'settings.llm_api': 'LLM API（カスタム指示 / 校正）:',
    'settings.llm_key_placeholder': 'API キーを入力',
    'settings.llm_base_url': 'エンドポイント URL（OpenAI の場合は空欄）:',
    'settings.llm_base_url_ph': '例: https://api.openai.com/v1',
    'settings.llm_model': 'モデル名:',
    'settings.llm_model_ph': '例: gpt-4o-mini',
    'settings.show': '表示',
    'settings.hide': '非表示',
    'settings.save': '保存',
    'settings.special_commands': '特殊コマンド（話したフレーズをキー入力として実行）:',
    'settings.cmd_key': 'キー操作',
    'settings.cmd_triggers': 'トリガー語（カンマ区切り）',
    'settings.cmd_add': '追加',
    'settings.cmd_remove': '削除',
    'settings.cmd_reset': 'リセット',
    'settings.privacy': 'プライバシー:',
    'settings.privacy_mode': 'プライバシーモード（履歴を保存しない）',
    'settings.hotkey': 'ホットキー:',
    'settings.hotkey_behavior': (
        '押すたびに録音を切り替えます。1回目で録音開始、2回目で停止し、'
        '話した内容を文字起こし（および処理）するか、音声コマンドのフレーズを実行して、'
        '結果を反映します。'
    ),
    'settings.hotkey_hint': 'ボタンを押してからショートカットを入力してください（例: Win+Shift などの組み合わせ、または F9 などの単独キー）',
    'settings.hotkey_press': 'ショートカットを入力...',
    'settings.instructions': 'カスタム指示:',
    'settings.select_instruction': '適用する指示を選択:',
    'settings.no_instruction': '（なし）',
    'settings.instruction_title': 'タイトル:',
    'settings.instruction_title_ph': '例: 小文字への変換',
    'settings.instruction_content': '内容:',
    'settings.instruction_content_ph': '例: 常に小文字、英国式スペル、句読点なし',
    'settings.add': '追加',
    'settings.delete': '削除',
    'settings.ui_language': '表示言語:',
    'settings.update': 'アップデート:',
    'settings.check_update': 'アップデートを確認',
    'settings.auto_update_check': '起動時に自動で確認する',
    'settings.account_portal_missing': 'Polar のカスタマーポータル URL がまだありません。\nWebhook でアカウントが更新されたら、設定を開き直す（またはこのウィンドウを再フォーカスする）と同期されます。',
    'settings.manage_plan_generic_portal_hint': '汎用の Polar ポータルを開きました。チェックアウト時に使用したメールアドレスでサインインし、サブスクリプションや支払い方法を管理してください。',
    'settings.manage_plan_portal_failed': 'カスタマーポータルを開けませんでした。\n\n• Worker のシークレット POLAR_ORGANIZATION_ACCESS_TOKEN（customer_sessions:write 権限を持つ Polar Organization Token）を設定してください。\n• サブスクリプションの Webhook 後に設定を開き直すと polar_customer_id が同期されます。\n• 設定済みであれば、Polar の組織ポータル URL を使用してください。',
    'settings.account_signed_in': 'サインインしました。\n\n{detail}',
    'settings.account_plan_updated': 'プラン情報を更新しました。\n\n{detail}',
    'settings.polar_checkout_empty': 'チェックアウト URL が設定されていません。`core/api_config.py` の `POLAR_CHECKOUT_URL` を設定してください。',
    'settings.polar_checkout_bad_url': '`POLAR_CHECKOUT_URL` は http:// または https:// で始まる必要があります',

    'settings.groq_ok': '✅ Groq API キーが設定されています',
    'settings.groq_missing': '⚠️  Groq API キーが設定されていません',
    'settings.llm_ok': '✅ LLM は利用可能です',
    'settings.llm_no_key': '⚠️  LLM が未設定です（API キーを設定してください）',
    'settings.llm_init_fail': '⚠️  LLM の初期化に失敗しました（API キーは設定済み）',
    'settings.llm_testing': '⏳ 接続をテスト中...',
    'settings.llm_test_ok': '✅ 接続しました（{model}）',
    'settings.llm_test_fail': '❌ 接続に失敗しました: {error}',

    'msg.save_done': '保存しました',
    'msg.key_saved': '{key} を保存しました。',
    'msg.error': 'エラー',
    'msg.title_required': 'タイトルは必須です。',
    'msg.instruction_required': '指示の内容は必須です。',
    'msg.confirm': '確認',
    'msg.done': '完了',

    'dict.title': '辞書',
    'dict.info': '追加した語は音声認識時に優先されます。\n発音の登録は不要です。（最大 {max} 語）',
    'dict.placeholder': '語を入力（例: GPT-4o, kubectl）',
    'dict.count': '語数: {count} / {max}',
    'dict.col_word': '優先語',
    'dict.col_action': '操作',
    'dict.error_empty': '語を入力してください',
    'dict.error_max': '最大 {max} 語に達しました。\n使っていない語を先に削除してください。',
    'dict.error_add': '語の追加に失敗しました（上限を超えています）',

    'history.title': '履歴',
    'history.tab_all': 'すべて',
    'history.tab_transcription': '文字起こし',
    'history.tab_instruction': '指示',
    'history.clear_all': 'すべて消去',
    'history.detail': '詳細:',
    'history.col_datetime': '日時',
    'history.col_type': '種類',
    'history.col_output': '出力',
    'history.type_transcription': '文字起こし',
    'history.type_instruction': '指示',
    'history.confirm_clear': 'すべての履歴を削除しますか？',
    'history.cleared': '履歴を消去しました',
    'history.copied': 'クリップボードにコピーしました',
    'history.copy_fail': 'コピーに失敗しました: {error}',
    'history.lbl_datetime': '日時:',
    'history.lbl_type': '種類:',
    'history.lbl_selected': '選択テキスト:',
    'history.lbl_voice': '音声入力:',
    'history.lbl_output': '出力テキスト:',

    'notify.error_title': 'エラー',
    'notify.transcribe_fail': '文字起こしに失敗しました',
    'notify.multilingual_hub_fail': '多言語ハブを適用できませんでした（LLM が利用できません）',
    'notify.api_not_ready': '⚠ API キーが未設定です（設定で入力してください）',
    'notify.no_audio': '音声が検出されませんでした',
    'notify.no_voice': '声が検出されませんでした',
    'notify.api_error': 'API 呼び出しに失敗しました: {error}',
    'notify.processing_error': '処理中にエラーが発生しました',
    'notify.inject_failed': (
        '貼り付けまたはキー送信ができませんでした。別のアプリが擬似入力をブロックしている可能性があります。'
        '貼り付け前に対象ウィンドウをフォーカスして、もう一度お試しください。'
    ),
    'notify.mic_open_failed': 'マイクを開けませんでした。もう一度お試しください。',

    'update.available': '新しいバージョンがあります: v{version}',
    'update.available_tray': '新しいバージョン v{version} があります。設定 → アップデートを確認 を開いてください。',
    'update.up_to_date': '最新です（v{version}）',
    'update.check_fail': 'アップデートの確認に失敗しました',
    'update.title': 'アップデートの確認',
    'update.prompt_store': 'バージョン v{version} が利用可能です。\n\nWindows（Microsoft Store）: ストアからアップデートをインストールしてください（ライブラリ → 更新の取得、またはアプリページ）。',
    'update.prompt_github': 'バージョン v{version} が利用可能です。\n\nリリースページを開くと、変更内容とダウンロード方法を確認できます。',
    'update.open_store': 'Microsoft Store を開く',
    'update.view_on_github': 'GitHub でリリースを見る',
    'update.release_notes': 'リリースノート:',

    'license.title': 'ライセンス:',
    'license.plan_label': 'プラン:',
    'license.plan_free': 'Free',
    'license.plan_pro': 'Pro',
    'license.key_placeholder': 'ライセンスキーを入力',
    'license.activate': '有効化',
    'license.deactivate': '無効化',
    'license.validating': '検証中...',
    'license.active': '✅ ライセンス有効（{plan}）',
    'license.active_detail': '{plan} — {email}',
    'license.inactive': 'ライセンスなし（Free プラン）',
    'license.activate_success': 'ライセンスを有効化しました！\nプラン: {plan}',
    'license.activate_fail': 'ライセンスの有効化に失敗しました:\n{error}',
    'license.deactivate_confirm': 'ライセンスを無効化しますか？\nFree プランに戻ります。',
    'license.deactivate_success': 'ライセンスを無効化しました。',
    'license.deactivate_fail': 'ライセンスの無効化に失敗しました:\n{error}',
    'license.upgrade_hint': 'Pro にアップグレードすると毎月の利用が無制限になります',
    'license.upgrade_btn': 'Pro にアップグレード',
    'license.usage': '利用量: {used} / {limit} ワード（今月）',
    'license.usage_unlimited': '利用量: {used} ワード（無制限）',
    'license.feature_locked': 'この機能は Pro プランが必要です',
    'license.words_exceeded': '今月の無料ワード上限（{limit} ワード）を超えました。\nPro にアップグレードしてください。',
}

_current_locale = 'en'

UI_LANGUAGES = {
    'en': 'English',
}


def set_locale(locale: str):
    """Set UI locale. 文言は日本語固定。locale は記録のみ。"""
    global _current_locale
    if locale in UI_LANGUAGES:
        _current_locale = locale
        logger.info("UI locale set to: %s", locale)
    else:
        logger.warning("Unknown locale '%s', using default", locale)
        _current_locale = 'en'


def get_locale() -> str:
    return _current_locale


def tr(msg_key: str, **kwargs) -> str:
    """
    Return the UI string for msg_key. Keyword arguments replace {placeholders}.
    """
    text = _UI_STRINGS.get(msg_key)
    if text is None:
        text = msg_key
    if kwargs:
        try:
            text = text.format(**kwargs)
        except KeyError:
            pass
    return text

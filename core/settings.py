"""
設定管理モジュール

アプリケーション設定（言語、モデルサイズ、LLM設定など）を管理する。
永続化はクラウド同期のみ（ローカル JSON は使わない）。
"""
import logging
import os

from core.app_paths import get_data_dir

logger = logging.getLogger(__name__)

def get_settings_file_path():
    """後方互換・テスト用。本番では設定ファイルを読み書きしない。"""
    return os.path.join(get_data_dir(), 'settings.json')

SETTINGS_FILE = get_settings_file_path()

# 転写・校正まわりでテスト済みの言語のみ（設定 UI のプルダウンと一致）
# 順序は表示順
SUPPORTED_LANGUAGES = {
    'ja': ('日本語', 'ja'),
    'en': ('英語', 'en'),
    'zh': ('中国語', 'zh'),
    'ko': ('韓国語', 'ko'),
    'de': ('ドイツ語', 'de'),
    'fr': ('フランス語', 'fr'),
    'es': ('スペイン語', 'es'),
    'pt': ('ポルトガル語', 'pt'),
    'ru': ('ロシア語', 'ru'),
}

class SettingsManager:
    """
    設定マネージャー

    メモリ上の設定を管理し、保存時はログイン済みならクラウドへプッシュする。
    """
    
    # デフォルト設定値
    # 注意: APIキーは.envファイルで管理します（settings.jsonには保存しません）
    DEFAULT_SETTINGS = {
        'language': 'ja',
        'privacy_mode': False,
        'llm_model': 'gpt-4o-mini',
        'llm_base_url': '',
        'selected_custom_instruction': None,  # 選択されたカスタム指示（Noneの場合は適用しない）
        'hotkey_modifier': 'left alt',
        'hotkey_key': 'left shift',
        'hotkey_paste_modifier': '',
        'hotkey_paste_key': '',
        'ui_language': 'en',
        'auto_update_check': True,
        # パイプライン POST の目標 RPM（0=クライアント側で間隔なし＝サーバーレートのみ）。>0 のとき実効値は Free で 15、Pro で 60 までにクリップ
        'proxy_client_rpm': 0,
        'max_recording_duration_sec': 0,
        # 選択なし録音時のライブペースト（UI なし・固定）
        'live_transcribe_interval_sec': 15,
        'live_transcribe_max_window_sec': 45,
        'special_commands': {
            'enter': ['エンターキー'],
            'tab': ['タブキー'],
            'backspace': ['バックキー'],
        },
        # 多言語ハブ: カーソル挿入時のみ（選択編集時は通常フロー）。認識言語は language を母語に合わせること。
        'multilingual_hub_enabled': False,
        'multilingual_target_language': 'en',
        'multilingual_register': 'neutral',
    }
    
    def __init__(self):
        self.settings = self.DEFAULT_SETTINGS.copy()
        self.load()

    def load(self):
        """メモリをデフォルトに戻す（ローカルファイルは読まない）。"""
        self.settings = self.DEFAULT_SETTINGS.copy()
        self._normalize_hotkeys()
        self._enforce_fixed_settings()

    def _normalize_hotkeys(self) -> None:
        from core.hotkey_bind import hotkeys_conflict, normalize_hotkey_part

        rec_mod = normalize_hotkey_part(self.settings.get('hotkey_modifier', 'left alt'))
        rec_key = normalize_hotkey_part(self.settings.get('hotkey_key', 'left shift'))
        if not rec_key:
            rec_mod = 'left alt'
            rec_key = 'left shift'
        paste_mod = normalize_hotkey_part(self.settings.get('hotkey_paste_modifier', ''))
        paste_key = normalize_hotkey_part(self.settings.get('hotkey_paste_key', ''))
        if not paste_key or hotkeys_conflict(rec_mod, rec_key, paste_mod, paste_key):
            paste_mod = ''
            paste_key = ''
        self.settings['hotkey_modifier'] = rec_mod
        self.settings['hotkey_key'] = rec_key
        self.settings['hotkey_paste_modifier'] = paste_mod
        self.settings['hotkey_paste_key'] = paste_key

    def _normalize_language(self) -> None:
        _lang = self.settings.get('language')
        if _lang == 'auto':
            self.settings['language'] = 'ja'
            _lang = 'ja'
        if _lang not in SUPPORTED_LANGUAGES:
            logger.info(
                "Unsupported language %r removed from UI — reset to ja",
                _lang,
            )
            self.settings['language'] = 'ja'

    # 設定画面から除外した項目（クラウド同期でも常に上書き）
    _FIXED_SETTINGS_KEYS = {
        'live_transcribe_interval_sec': 15,
        'live_transcribe_max_window_sec': 45,
        # 旧 auto_proofread: 常にオフ（カーソル挿入はローカル後処理のみ）
        'auto_proofread': False,
    }

    def _enforce_fixed_settings(self) -> None:
        for k, v in self._FIXED_SETTINGS_KEYS.items():
            self.settings[k] = v

    def apply_import_dict(self, loaded: dict) -> None:
        """UI / クラウド / IPC から受け取った dict をマージして反映する。"""
        merged = self.DEFAULT_SETTINGS.copy()
        merged.update(loaded)
        merged.pop('auto_rewrite', None)
        merged.pop('sentence_break_on_punct', None)
        merged.pop('streaming_chunk_duration_sec', None)
        self.settings = merged
        self._normalize_language()
        self._normalize_hotkeys()
        self._enforce_fixed_settings()

    def save(self, sync_cloud: bool = True):
        """
        クラウドへプッシュ（ログイン時）。ローカルファイルは書かない。
        sync_cloud=False のときはプッシュしない（起動時プル直後など）。
        """
        if not sync_cloud:
            return

        try:
            from core.account import account_manager  # 遅延インポートで循環依存を回避
            if account_manager.is_logged_in:
                from core.sync import sync_manager  # type: ignore
                ok, msg = sync_manager.push_settings(dict(self.settings))
                if not ok:
                    logger.debug("Failed to sync settings to cloud: %s", msg)
        except Exception as e:  # noqa: BLE001
            logger.debug("Unexpected error during settings sync: %s", e)

    def get(self, key: str, default=None):
        """
        設定値を取得
        
        Args:
            key: 設定キー
            default: キーが存在しない場合のデフォルト値
        
        Returns:
            設定値
        """
        return self.settings.get(key, default)

    def set(self, key: str, value):
        """
        設定値を設定して保存
        
        Args:
            key: 設定キー
            value: 設定値
        """
        if key in self._FIXED_SETTINGS_KEYS:
            value = self._FIXED_SETTINGS_KEYS[key]
        self.settings[key] = value
        self.save()

    def get_language_code(self) -> str:
        """
        現在の言語コードを取得（Whisper用）
        
        Returns:
            言語コード（フォールバックは 'ja'）
        """
        lang_key = self.settings.get('language', 'ja')
        if lang_key == 'auto':
            return 'ja'
        if lang_key in SUPPORTED_LANGUAGES:
            return SUPPORTED_LANGUAGES[lang_key][1]
        return 'ja'

    def get_language_name(self, lang_key: str = None) -> str:
        """
        言語名を取得
        
        Args:
            lang_key: 言語キー（Noneの場合は現在の設定から取得）
        
        Returns:
            言語名（表示用）
        """
        if lang_key is None:
            lang_key = self.settings.get('language', 'ja')
        if lang_key in SUPPORTED_LANGUAGES:
            return SUPPORTED_LANGUAGES[lang_key][0]
        return '不明'

# Global instance
settings_manager = SettingsManager()

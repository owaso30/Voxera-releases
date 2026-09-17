"""
履歴管理モジュール

音声転写と選択テキスト操作の履歴を管理します。
"""
import logging
import os
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from core.app_paths import get_data_dir

logger = logging.getLogger(__name__)


def get_history_file_path():
    """履歴ファイルのパスを取得"""
    return os.path.join(get_data_dir(), 'history.json')


HISTORY_FILE = get_history_file_path()


class HistoryManager:
    """
    履歴マネージャー
    
    音声転写と選択テキスト操作の履歴を管理します。
    privacy_mode が有効な場合、履歴の保存をスキップします。
    """

    def __init__(self, max_entries: int = 1000):
        """
        Args:
            max_entries: 保存する最大履歴数（デフォルト: 1000）
        """
        self.max_entries = max_entries
        self.history: List[Dict[str, Any]] = []
        self._on_history_changed: list[Callable[[], None]] = []
        self.load()

    def add_history_changed_listener(self, fn: Callable[[], None]) -> None:
        """履歴が更新されたときに呼ぶコールバックを登録する。"""
        if fn not in self._on_history_changed:
            self._on_history_changed.append(fn)
    
    def _is_privacy_mode(self) -> bool:
        """プライバシーモードが有効かどうかを返す"""
        from core.settings import settings_manager
        return settings_manager.get('privacy_mode', False)
    
    def load(self):
        """メモリを空にする（ローカルファイルは読まない）。"""
        self.history = []

    def hydrate_from_cloud(self, hdata: List[Dict[str, Any]]) -> None:
        """クラウドプル結果をメモリにだけ反映する。"""
        if not isinstance(hdata, list):
            self.history = []
            return
        if len(hdata) > self.max_entries:
            self.history = hdata[-self.max_entries :]
        else:
            self.history = list(hdata)

    def save(self, sync_cloud: bool = True):
        """ログイン時はクラウドへプッシュ。sync_cloud=False はプル直後など。"""
        if not sync_cloud:
            return

        try:
            from core.account import account_manager
            if account_manager.is_logged_in:
                from core.sync import sync_manager  # type: ignore
                ok, msg = sync_manager.push_history(self.history)
                if not ok:
                    logger.debug("History cloud sync failed: %s", msg)
        except Exception as e:  # noqa: BLE001
            logger.debug("History cloud sync error: %s", e)
    
    def add_transcription(self, voice_input: str, output_text: str):
        """
        通常の音声転写履歴を追加
        
        Args:
            voice_input: 音声から転写されたテキスト
            output_text: 実際に出力されたテキスト（処理後）
        """
        if self._is_privacy_mode():
            logger.debug("Privacy mode enabled, skipping history save")
            return
        
        entry = {
            'type': 'transcription',
            'timestamp': datetime.now().isoformat(),
            'voice_input': voice_input,
            'output_text': output_text
        }
        self._append_and_save(entry)
    
    def add_instruction(self, selected_text: str, voice_input: str, output_text: str):
        """
        選択テキスト操作履歴を追加
        
        Args:
            selected_text: 選択されていたテキスト
            voice_input: 音声から転写された指示テキスト
            output_text: 処理後の出力テキスト
        """
        if self._is_privacy_mode():
            logger.debug("Privacy mode enabled, skipping history save")
            return
        
        entry = {
            'type': 'instruction',
            'timestamp': datetime.now().isoformat(),
            'selected_text': selected_text,
            'voice_input': voice_input,
            'output_text': output_text
        }
        self._append_and_save(entry)
    
    def _append_and_save(self, entry: Dict[str, Any]):
        """エントリを追加して保存（共通処理）"""
        self.history.append(entry)
        if len(self.history) > self.max_entries:
            self.history = self.history[-self.max_entries:]
        self.save()
        for cb in list(self._on_history_changed):
            try:
                cb()
            except Exception:  # noqa: BLE001
                logger.debug("history listener failed", exc_info=True)
    
    def get_history(self, limit: Optional[int] = None, entry_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        履歴を取得
        
        Args:
            limit: 取得する最大件数（Noneの場合は全て）
            entry_type: 履歴タイプでフィルタ（'transcription' または 'instruction'、Noneの場合は全て）
        
        Returns:
            履歴のリスト（新しい順）
        """
        history = self.history.copy()
        
        # タイプでフィルタ
        if entry_type:
            history = [entry for entry in history if entry.get('type') == entry_type]
        
        # 新しい順にソート
        history.reverse()
        
        # 件数制限
        if limit:
            history = history[:limit]
        
        return history
    
    def clear(self):
        """履歴を全て削除"""
        self.history = []
        self.save()
        for cb in list(self._on_history_changed):
            try:
                cb()
            except Exception:  # noqa: BLE001
                logger.debug("history listener failed", exc_info=True)
    
    def get_count(self, entry_type: Optional[str] = None) -> int:
        """
        履歴の件数を取得
        
        Args:
            entry_type: 履歴タイプでフィルタ（'transcription' または 'instruction'、Noneの場合は全て）
        
        Returns:
            履歴の件数
        """
        if entry_type:
            return len([entry for entry in self.history if entry.get('type') == entry_type])
        return len(self.history)

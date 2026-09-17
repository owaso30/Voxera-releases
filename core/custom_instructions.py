"""
カスタム指示管理モジュール

ユーザー定義のカスタム指示を管理します。
永続化はクラウド同期のみ（ローカル JSON は使わない）。
"""
import logging
import os
import re
import core.llm_client as llm_module

from core.app_paths import get_data_dir

logger = logging.getLogger(__name__)


def get_instructions_file_path():
    """
    カスタム指示ファイルのパスを取得
    
    Returns:
        str: カスタム指示ファイルのパス
    """
    return os.path.join(get_data_dir(), 'custom_instructions.json')


INSTRUCTIONS_FILE = get_instructions_file_path()

class CustomInstructionsManager:
    """
    カスタム指示マネージャー
    
    ユーザー定義のカスタム指示を管理します。
    グローバル指示とアプリ別指示（将来の拡張用）をサポートします。
    """
    
    def __init__(self):
        """
        カスタム指示マネージャーを初期化
        
        指示データ構造:
        - 'global': グローバル指示のリスト（タイトルと指示内容の辞書）
        - 'app_specific': アプリ別指示（将来の拡張用）
        """
        self.instructions = {
            'global': [],  # グローバル指示のリスト
            'app_specific': {}  # アプリ別指示（将来の拡張用）
        }
        self.load()

    def load(self):
        """メモリを空にする（ローカルファイルは読まない）。"""
        self.instructions = {
            'global': [],
            'app_specific': {},
        }

    def apply_import_dict(self, data: dict) -> None:
        """クラウド / IPC からのオブジェクトを反映する。"""
        if not isinstance(data, dict):
            self.load()
            return
        g = data.get('global')
        a = data.get('app_specific')
        self.instructions = {
            'global': list(g) if isinstance(g, list) else [],
            'app_specific': dict(a) if isinstance(a, dict) else {},
        }

    def to_export_dict(self) -> dict:
        """同期・IPC 用の辞書。"""
        return {
            'global': list(self.instructions.get('global', [])),
            'app_specific': dict(self.instructions.get('app_specific', {})),
        }

    def save(self):
        """ログイン時はクラウドへプッシュ。"""
        try:
            from core.account import account_manager
            if account_manager.is_logged_in:
                from core.sync import sync_manager  # type: ignore

                ok, msg = sync_manager.push_custom_instructions(self.to_export_dict())
                if not ok:
                    logger.debug('Custom instructions cloud sync failed: %s', msg)
        except Exception as e:  # noqa: BLE001
            logger.debug('Custom instructions cloud sync error: %s', e)

    def add_global_instruction(self, title: str, instruction: str):
        """
        グローバル指示を追加（タイトル付き）
        
        Args:
            title: 指示のタイトル（必須）
            instruction: 指示内容（必須）
        
        Raises:
            ValueError: タイトルまたは指示内容が空の場合、またはタイトルが重複している場合
        """
        if not title or not title.strip():
            raise ValueError("タイトルは必須です")
        if not instruction or not instruction.strip():
            raise ValueError("指示内容は必須です")
        
        # 既存の指示を確認（タイトルで重複チェック）
        for item in self.instructions['global']:
            if isinstance(item, dict) and item.get('title') == title.strip():
                raise ValueError(f"タイトル「{title}」は既に存在します")
            elif isinstance(item, str) and item == title.strip():
                raise ValueError(f"タイトル「{title}」は既に存在します")
        
        new_instruction = {
            'title': title.strip(),
            'instruction': instruction.strip()
        }
        self.instructions['global'].append(new_instruction)
        self.save()

    def remove_global_instruction(self, title: str):
        """
        グローバル指示を削除（タイトルで指定）
        
        Args:
            title: 削除する指示のタイトル
        """
        for i, item in enumerate(self.instructions['global']):
            if isinstance(item, dict) and item.get('title') == title:
                self.instructions['global'].pop(i)
                self.save()
                return
            elif isinstance(item, str) and item == title:
                # 後方互換性：文字列形式の指示も削除可能
                self.instructions['global'].pop(i)
                self.save()
                return

    def get_global_instructions(self):
        """
        グローバル指示のリストを取得
        
        後方互換性のため、辞書または文字列のリストを返します。
        
        Returns:
            list: グローバル指示のリスト
        """
        return self.instructions.get('global', [])
    
    def get_instruction_by_title(self, title: str) -> str:
        """
        タイトルから指示内容を取得
        
        Args:
            title: 指示のタイトル
        
        Returns:
            str: 指示内容、またはNone（見つからない場合）
        """
        for item in self.instructions['global']:
            if isinstance(item, dict) and item.get('title') == title:
                return item.get('instruction', '')
            elif isinstance(item, str) and item == title:
                # 後方互換性：文字列の場合はそのまま返す
                return item
        return None

    def apply_instructions(self, text: str, selected_instruction: str = None) -> str:
        """
        カスタム指示をテキストに適用
        
        Args:
            text: 元のテキスト
            selected_instruction: 選択されたカスタム指示のタイトル（Noneの場合は適用しない）
        
        Returns:
            指示が適用されたテキスト
        """
        if not text:
            return text
        
        # 選択された指示が指定されている場合は、その指示のみを適用
        if selected_instruction:
            # タイトルから実際の指示内容を取得
            instruction_content = self.get_instruction_by_title(selected_instruction)
            if instruction_content:
                return self._apply_single_instruction(text, instruction_content)
            else:
                # 後方互換性：タイトルが見つからない場合は、そのまま指示として扱う
                return self._apply_single_instruction(text, selected_instruction)
        
        # 選択された指示が指定されていない場合は、元のテキストをそのまま返す
        return text

    def _apply_single_instruction(self, text: str, instruction: str) -> str:
        """
        単一の指示をテキストに適用
        
        ルールベースの処理を優先し、対応できない場合はLLMで処理します。
        
        サポートする指示形式:
        - "常に小文字" / "always lowercase" → すべて小文字に
        - "常に大文字" / "always uppercase" → すべて大文字に
        - "UKスペル" / "UK spelling" → アメリカ英語をイギリス英語に変換
        - "句読点なし" / "no punctuation" → 句読点を削除
        - "文頭大文字" / "capitalize sentences" → 文の最初を大文字に
        - その他の指示（削除、修正、変換など）→ LLMで処理
        
        Args:
            text: 処理するテキスト
            instruction: 適用する指示
        
        Returns:
            str: 指示が適用されたテキスト
        """
        instruction_lower = instruction.lower().strip()
        
        # 常に小文字
        if '小文字' in instruction or 'lowercase' in instruction_lower:
            return text.lower()
        
        # 常に大文字
        if '大文字' in instruction or 'uppercase' in instruction_lower:
            return text.upper()
        
        # UKスペル（アメリカ英語 → イギリス英語）
        if 'uk' in instruction_lower or 'イギリス' in instruction or 'british' in instruction_lower:
            result = text
            # 一般的な変換例
            replacements = {
                'color': 'colour',
                'center': 'centre',
                'organize': 'organise',
                'recognize': 'recognise',
                'analyze': 'analyse',
            }
            for us, uk in replacements.items():
                result = re.sub(r'\b' + us + r'\b', uk, result, flags=re.IGNORECASE)
            return result
        
        # 句読点なし
        if '句読点' in instruction or 'punctuation' in instruction_lower:
            # 句読点を削除（スペースに置換）
            punctuation = '、。，．！？：；'
            result = text
            for p in punctuation:
                result = result.replace(p, ' ')
            return result.strip()
        
        # 文頭大文字
        if '文頭' in instruction or 'capitalize' in instruction_lower or 'sentence' in instruction_lower:
            # 文の最初の文字を大文字に（簡易実装）
            sentences = re.split(r'([。！？\.!?])', text)
            result = []
            for i, part in enumerate(sentences):
                if part and part[0].isalpha():
                    if i == 0 or (i > 0 and sentences[i-1] in '。！？.!?'):
                        result.append(part[0].upper() + part[1:] if len(part) > 1 else part.upper())
                    else:
                        result.append(part)
                else:
                    result.append(part)
            return ''.join(result)
        
        # LLMを使用するカスタム指示
        # ルールベースで処理できない指示（削除、修正、変換など）はLLMが文脈を理解して処理
        if llm_module.llm_client.is_available():
            return llm_module.llm_client.process_custom_instruction(text, instruction)
        
        # その他の指示はそのまま返す（将来の拡張用）
        return text

# Global instance
custom_instructions_manager = CustomInstructionsManager()

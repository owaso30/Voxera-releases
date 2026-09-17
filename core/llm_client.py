"""カスタム指示用 LLM（OpenAI 互換 API）。"""
import logging
import re
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# engine_main で IPC 経由の show_warning 等を登録（カスタム指示 LLM 失敗時に UI へ伝える）
_custom_instruction_error_notify: Optional[Callable[[str], None]] = None


def set_custom_instruction_error_notify(fn: Optional[Callable[[str], None]]) -> None:
    global _custom_instruction_error_notify
    _custom_instruction_error_notify = fn

LLM_TIMEOUT = 30.0


class LLMClient:
    def __init__(self, api_key: Optional[str] = None, model: str = "gpt-4o-mini",
                 base_url: Optional[str] = None, silent: bool = False):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url or None
        self._client = None
        self._client_type = None
        self._silent = silent
        
        if self.api_key:
            self._init_openai()
    
    def _init_openai(self) -> None:
        try:
            import openai
            kwargs = {
                'api_key': self.api_key,
                'timeout': LLM_TIMEOUT,
            }
            if self.base_url:
                kwargs['base_url'] = self.base_url
            self._client = openai.OpenAI(**kwargs)
            self._client_type = 'openai'
            if not self._silent:
                endpoint = self.base_url or 'https://api.openai.com'
                logger.info("LLM client initialized (model: %s, endpoint: %s)", self.model, endpoint)
        except ImportError:
            if not self._silent:
                logger.warning("OpenAI package not installed. Install with: pip install openai")
            self._client = None
        except Exception as e:
            if not self._silent:
                logger.warning("Failed to initialize OpenAI client: %s", e)
            self._client = None
    
    def is_available(self) -> bool:
        """LLMが利用可能かどうかをチェック"""
        return self._client_type is not None

    def test_connection(self) -> tuple:
        """
        APIへの疎通テストを実行する。

        Returns:
            (success: bool, message: str)
        """
        if not self._client:
            return False, "Client not initialized"
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": "hi"}],
                max_tokens=1,
            )
            return True, "OK"
        except Exception as e:
            return False, str(e)

    def process_custom_instruction(self, text: str, instruction: str) -> str:
        if not self.is_available() or not text or not instruction:
            return text
        
        try:
            if self._client_type == 'openai':
                return self._process_with_openai(text, instruction)
            else:
                return text
        except Exception as e:
            logger.warning("LLM custom instruction processing failed: %s", e)
            if _custom_instruction_error_notify:
                try:
                    from core.i18n import tr

                    _custom_instruction_error_notify(
                        tr('notify.api_error', error=str(e)[:60]),
                    )
                except Exception:
                    logger.debug("custom instruction error UI notify failed", exc_info=True)
            return text
    
    def _process_with_openai(self, text: str, instruction: str) -> str:
        prompt = f"{instruction}\n---\n{text}"
        system_message = "Obey the user; output only. Del→empty. No preface/labels."
        
        from core.retry import call_with_retry
        response = call_with_retry(
            self._client.chat.completions.create,
            model=self.model,
            messages=[
                {"role": "system", "content": system_message},
                {"role": "user", "content": prompt}
            ],
            temperature=0.1,
            max_tokens=min(max(len(text) * 3, 64), 2000),
            max_retries=2, base_delay=0.5,
        )
        
        result = response.choices[0].message.content.strip()
        result = self._remove_labels_from_response(result)
        
        # 削除指示の場合、空文字列または削除を意味する応答の場合は空文字列を返す
        if self._is_delete_instruction(instruction):
            if self._is_delete_response(result):
                return ''
        
        return result if result else text
    
    def _remove_labels_from_response(self, result: str) -> str:
        label_patterns = [
            r'^[^:：\n]+[:：]\s*',  # 「任意の文字列:」または「任意の文字列：」
        ]
        
        for pattern in label_patterns:
            result = re.sub(pattern, '', result, count=1)
            result = result.strip()
        
        # パターン2: 特定のラベルを削除
        specific_labels = [
            "指示を適用したテキスト:", "指示を適用したテキスト：",
            "適用したテキスト:", "適用したテキスト：",
            "校正した文章:", "校正した文章：",
            "校正したテキスト:", "校正したテキスト：",
            "処理した文章:", "処理した文章：",
            "処理したテキスト:", "処理したテキスト：",
            "変換した文章:", "変換した文章：",
            "変換したテキスト:", "変換したテキスト：",
            "結果:", "結果：",
            "処理結果:", "処理結果：",
            "削除しました:", "削除しました：",
            "削除:", "削除：",
            "以下が", "以下が結果", "以下が処理結果", "以下が校正した文章",
        ]
        
        for label in specific_labels:
            if result.startswith(label):
                result = result[len(label):].strip()
            # 改行の後のラベルも削除
            if '\n' + label in result:
                result = result.replace('\n' + label, '', 1).strip()
            if '\r\n' + label in result:
                result = result.replace('\r\n' + label, '', 1).strip()
        
        return result
    
    def _is_delete_instruction(self, instruction: str) -> bool:
        instruction_lower = instruction.lower().strip()
        return '削除' in instruction or 'delete' in instruction_lower or 'remove' in instruction_lower
    
    def _is_delete_response(self, result: str) -> bool:
        delete_patterns = [
            "削除しました", "削除", "deleted", "removed", "削除されました",
        ]
        
        for pattern in delete_patterns:
            if result.lower() == pattern.lower() or result.lower().startswith(pattern.lower()):
                return True
        
        # 空文字列または非常に短い応答の場合は削除とみなす
        if not result or len(result) < 3:
            return True
        
        return False

llm_client = LLMClient(api_key=None, silent=True)

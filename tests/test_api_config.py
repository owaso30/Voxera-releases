from unittest.mock import patch


class TestGetGroqConfig:
    def test_always_returns_proxy_config(self):
        from core.api_config import get_groq_config
        api_key, base_url = get_groq_config()
        assert api_key is not None
        assert base_url is not None
        # Groq SDK は base_url に /openai/v1/audio/... を付加するため、ドメインルートを返す
        assert base_url.startswith('http')

    def test_logged_in_user_uses_session_token(self):
        from core.api_config import get_groq_config
        from core.account import account_manager, AccountInfo

        prev_token = getattr(account_manager, "_session_token", "")
        prev_account = getattr(account_manager, "_account", None)
        try:
            account_manager._session_token = "sess-token-123"  # type: ignore[attr-defined]
            account_manager._account = AccountInfo(user_id="u", email="e", plan_type="free")
            api_key, _ = get_groq_config()
            assert api_key == 'sess-token-123'
        finally:
            account_manager._session_token = prev_token  # type: ignore[attr-defined]
            account_manager._account = prev_account  # type: ignore[attr-defined]


class TestGetLlmConfig:
    def test_always_returns_proxy_config(self):
        from core.api_config import get_llm_config
        api_key, model, base_url = get_llm_config()
        assert api_key is not None
        assert model is not None
        assert base_url is not None
        assert '/openai/v1' in base_url

    def test_uses_groq_llm_model(self):
        from core.api_config import get_llm_config, PROXY_LLM_MODEL
        _, model, _ = get_llm_config()
        assert model == PROXY_LLM_MODEL

    def test_logged_in_user_uses_session_token(self):
        from core.api_config import get_llm_config
        from core.account import account_manager, AccountInfo

        prev_token = getattr(account_manager, "_session_token", "")
        prev_account = getattr(account_manager, "_account", None)
        try:
            account_manager._session_token = "sess-token-abc"  # type: ignore[attr-defined]
            account_manager._account = AccountInfo(user_id="u", email="e", plan_type="free")
            api_key, _, _ = get_llm_config()
            assert api_key == 'sess-token-abc'
        finally:
            account_manager._session_token = prev_token  # type: ignore[attr-defined]
            account_manager._account = prev_account  # type: ignore[attr-defined]


class TestGetAuthToken:
    def test_default_returns_app_token(self):
        from core.api_config import _get_auth_token, APP_TOKEN
        assert _get_auth_token() == APP_TOKEN

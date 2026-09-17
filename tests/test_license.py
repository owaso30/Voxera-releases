import pytest

from core.license import LicenseManager, PLAN_FREE, PLAN_PRO, PLAN_FEATURES
from core.account import account_manager, AccountInfo


@pytest.fixture(autouse=True)
def _license_tests_use_free_account(monkeypatch):
    """実環境の account が Pro でもライセンス初期化テストは Free 前提にする。"""
    acc = AccountInfo(user_id="test-u", email="test@example.com", plan_type="free")
    monkeypatch.setattr(account_manager, "_account", acc, raising=False)
    monkeypatch.setattr(account_manager, "_session_token", "", raising=False)


@pytest.fixture
def fresh_manager():
    return LicenseManager()


class TestLicenseManagerInit:
    def test_default_state_is_free(self, fresh_manager):
        assert fresh_manager.plan == PLAN_FREE
        assert fresh_manager.is_free is True
        assert fresh_manager.is_active is False

    def test_free_plan_has_word_limit(self, fresh_manager):
        limit = fresh_manager.words_limit
        assert limit == 1500

    def test_free_plan_features_match_pro_except_quota(self, fresh_manager):
        assert fresh_manager.get_feature('proofreading') is True
        assert fresh_manager.get_feature('custom_instructions') is True
        assert fresh_manager.get_feature('selection_edit') is True
        assert fresh_manager.get_feature('special_commands') is True
        assert fresh_manager.get_feature('max_dictionary_words') == 800


class TestPlanFeatures:
    def test_pro_plan_has_unlimited_words(self):
        assert PLAN_FEATURES[PLAN_PRO]['max_words_per_month'] == -1

    def test_pro_plan_features(self):
        assert PLAN_FEATURES[PLAN_PRO]['proofreading'] is True
        assert PLAN_FEATURES[PLAN_PRO]['custom_instructions'] is True
        assert PLAN_FEATURES[PLAN_PRO]['selection_edit'] is True
        assert PLAN_FEATURES[PLAN_PRO]['special_commands'] is True
        assert PLAN_FEATURES[PLAN_PRO]['max_dictionary_words'] == 800

    def test_all_plans_defined(self):
        assert PLAN_FREE in PLAN_FEATURES
        assert PLAN_PRO in PLAN_FEATURES

    def test_free_plan_includes_proofreading_in_matrix(self):
        assert PLAN_FEATURES[PLAN_FREE]['proofreading'] is True


class TestUsageTracking:
    def test_can_use_words_within_limit(self, fresh_manager):
        assert fresh_manager.can_use_words(100) is True

    def test_can_use_words_at_limit(self, fresh_manager):
        assert fresh_manager.can_use_words(1500) is True

    def test_cannot_use_words_over_limit(self, fresh_manager):
        assert fresh_manager.can_use_words(1501) is False

    def test_record_usage_words_increments(self, fresh_manager):
        fresh_manager.record_usage_words(1000)
        assert fresh_manager.words_used == 1000
        fresh_manager.record_usage_words(500)
        assert fresh_manager.words_used == 1500

    def test_usage_reduces_remaining_capacity(self, fresh_manager):
        fresh_manager.record_usage_words(1000)
        assert fresh_manager.can_use_words(500) is True
        assert fresh_manager.can_use_words(501) is False


class TestPlanResolutionFromAccount:
    def test_plan_reflects_account_manager(self, fresh_manager):
        prev_token = getattr(account_manager, "_session_token", "")
        prev_account = getattr(account_manager, "_account", None)
        try:
            account_manager._session_token = "sess"  # type: ignore[attr-defined]
            account_manager._account = AccountInfo(user_id="u", email="e", plan_type="pro")
            fresh_manager._refresh_plan_from_account()
            assert fresh_manager.plan == PLAN_PRO
            assert fresh_manager.is_active is True
        finally:
            account_manager._session_token = prev_token  # type: ignore[attr-defined]
            account_manager._account = prev_account  # type: ignore[attr-defined]

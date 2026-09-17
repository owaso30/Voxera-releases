"""account_manager の Polar / Lemon 移行フィルター"""

from core.account import _polar_only_account_fields_from_server


def test_polar_webhook_pro_not_blocked_by_lemon_portal_url():
    user = {
        "plan_type": "pro",
        "subscription_status": "active",
        "subscription_variant_id": "price-1",
        "subscription_renews_at": "2026-06-01T00:00:00Z",
        "subscription_ends_at": "",
        "customer_portal_url": "https://store.lemonsqueezy.com/billing",
        "last_billing_event": "subscription.active",
    }
    plan, status, *_ = _polar_only_account_fields_from_server(user)
    assert plan == "pro"
    assert status == "active"


def test_lemon_billing_event_forces_free():
    user = {
        "plan_type": "pro",
        "customer_portal_url": "",
        "last_billing_event": "subscription_created",
    }
    plan, *_ = _polar_only_account_fields_from_server(user)
    assert plan == "free"


def test_lemon_portal_without_polar_event_forces_free():
    user = {
        "plan_type": "pro",
        "customer_portal_url": "https://store.lemonsqueezy.com/billing",
        "last_billing_event": "",
    }
    plan, *_ = _polar_only_account_fields_from_server(user)
    assert plan == "free"

"""起算日ベースのクォータ期間計算。"""
from datetime import date

from core.billing_period import current_quota_period, nth_day_in_month


def test_nth_day_in_month_clamps_february():
    assert nth_day_in_month(2025, 2, 31) == date(2025, 2, 28)


def test_period_anchor_15_mid_month():
    ps, pe = current_quota_period(15, date(2026, 2, 10))
    assert ps == date(2026, 1, 15)
    assert pe == date(2026, 2, 14)


def test_period_anchor_15_late_month():
    ps, pe = current_quota_period(15, date(2026, 2, 20))
    assert ps == date(2026, 2, 15)
    assert pe == date(2026, 3, 14)


def test_period_anchor_on_day():
    ps, pe = current_quota_period(15, date(2026, 2, 15))
    assert ps == date(2026, 2, 15)
    assert pe == date(2026, 3, 14)

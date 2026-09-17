"""
Free プラン文字数クォータ用の「起算日」に基づく請求期間（約 1 ヶ月）の計算。

サーバーが返す usage_quota_day_of_month（1–31）を、アプリのローカル日付で解釈する。
（例: 起算日 15 日なら、期間は毎月 15 日 0:00（ローカル）から次の起算日の前日まで）
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta


def nth_day_in_month(year: int, month: int, day_of_month: int) -> date:
    """その月に存在する日付にクランプ（31 日指定で 2 月は 28/29 日）。"""
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(max(1, day_of_month), last))


def _add_one_month(y: int, m: int) -> tuple[int, int]:
    if m == 12:
        return y + 1, 1
    return y, m + 1


def _prev_month(y: int, m: int) -> tuple[int, int]:
    if m == 1:
        return y - 1, 12
    return y, m - 1


def current_quota_period(anchor_day: int, today: date) -> tuple[date, date]:
    """
    ローカル日 `today` が含まれるクォータ期間 [start, end]（両端含む）。

    anchor_day: 毎月の区切り日（1–31）。サインアップ日・課金日・解約日などから決まる。
    """
    ad = max(1, min(31, int(anchor_day)))
    y, m, d = today.year, today.month, today.day
    candidate = nth_day_in_month(y, m, ad)
    if today >= candidate:
        period_start = candidate
        ny, nm = _add_one_month(y, m)
        next_start = nth_day_in_month(ny, nm, ad)
    else:
        py, pm = _prev_month(y, m)
        period_start = nth_day_in_month(py, pm, ad)
        next_start = candidate
    period_end = next_start - timedelta(days=1)
    return period_start, period_end


def period_id_string(period_start: date) -> str:
    """使用量カウンタがどの期間に紐づくかを示すキー。"""
    return period_start.isoformat()

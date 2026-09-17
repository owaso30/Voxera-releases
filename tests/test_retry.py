from unittest.mock import patch, MagicMock

import pytest

from core.retry import call_with_retry


def test_succeeds_on_first_try():
    func = MagicMock(return_value=42)
    with patch('core.retry.time.sleep'):
        result = call_with_retry(func)
    assert result == 42
    assert func.call_count == 1


def test_fails_then_succeeds_retries_correctly():
    func = MagicMock(side_effect=[ValueError("fail"), 42])
    with patch('core.retry.time.sleep') as mock_sleep:
        result = call_with_retry(func)
    assert result == 42
    assert func.call_count == 2
    mock_sleep.assert_called_once()
    assert mock_sleep.call_args[0][0] == 0.5


def test_fails_all_attempts_raises_last_exception():
    func = MagicMock(side_effect=ValueError("always fails"))
    with patch('core.retry.time.sleep'):
        with pytest.raises(ValueError, match="always fails"):
            call_with_retry(func, max_retries=2)
    assert func.call_count == 3


def test_exponential_backoff_timing():
    func = MagicMock(side_effect=[ValueError(), ValueError(), 42])
    with patch('core.retry.time.sleep') as mock_sleep:
        call_with_retry(func, max_retries=2, base_delay=1.0, max_delay=100.0)
    assert mock_sleep.call_count == 2
    assert mock_sleep.call_args_list[0][0][0] == 1.0
    assert mock_sleep.call_args_list[1][0][0] == 2.0

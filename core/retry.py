"""
APIリトライユーティリティ

指数バックオフ付きのリトライデコレータを提供します。
"""
import logging
import time
import functools

logger = logging.getLogger(__name__)

DEFAULT_MAX_RETRIES = 3
DEFAULT_BASE_DELAY = 0.5
DEFAULT_MAX_DELAY = 10.0


def retry_api_call(max_retries=DEFAULT_MAX_RETRIES, base_delay=DEFAULT_BASE_DELAY,
                   max_delay=DEFAULT_MAX_DELAY, retryable_exceptions=None):
    """
    指数バックオフ付きリトライデコレータ。

    Args:
        max_retries: 最大リトライ回数
        base_delay: 初回待機秒数
        max_delay: 最大待機秒数
        retryable_exceptions: リトライ対象の例外タプル（Noneの場合は全Exception）
    """
    if retryable_exceptions is None:
        retryable_exceptions = (Exception,)

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except retryable_exceptions as e:
                    last_exception = e
                    if attempt < max_retries:
                        delay = min(base_delay * (2 ** attempt), max_delay)
                        logger.warning(
                            "API call %s failed (attempt %d/%d): %s — retrying in %.1fs",
                            func.__name__, attempt + 1, max_retries + 1, e, delay,
                        )
                        time.sleep(delay)
                    else:
                        logger.error(
                            "API call %s failed after %d attempts: %s",
                            func.__name__, max_retries + 1, e,
                        )
            raise last_exception
        return wrapper
    return decorator


def call_with_retry(func, *args, max_retries=DEFAULT_MAX_RETRIES,
                    base_delay=DEFAULT_BASE_DELAY, max_delay=DEFAULT_MAX_DELAY,
                    retryable_exceptions=None, **kwargs):
    """
    任意の呼び出しを指数バックオフ付きでリトライする関数版。

    Args:
        func: 呼び出す関数
        max_retries: 最大リトライ回数
        base_delay: 初回待機秒数
        max_delay: 最大待機秒数
        retryable_exceptions: リトライ対象の例外タプル
    """
    if retryable_exceptions is None:
        retryable_exceptions = (Exception,)

    last_exception = None
    for attempt in range(max_retries + 1):
        try:
            return func(*args, **kwargs)
        except retryable_exceptions as e:
            last_exception = e
            if attempt < max_retries:
                delay = min(base_delay * (2 ** attempt), max_delay)
                logger.warning(
                    "API call failed (attempt %d/%d): %s — retrying in %.1fs",
                    attempt + 1, max_retries + 1, e, delay,
                )
                time.sleep(delay)
            else:
                logger.error("API call failed after %d attempts: %s", max_retries + 1, e)
    raise last_exception

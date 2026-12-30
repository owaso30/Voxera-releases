"""独立した処理をスレッドで並列実行する小さなヘルパ。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from typing import Any, Callable, TypeVar

T = TypeVar("T")


def run_parallel(
    jobs: dict[str, Callable[[], Any]],
    *,
    timeout_sec: float | None = None,
) -> dict[str, Any]:
    """名前付きジョブを並列実行し、結果辞書を返す。

    いずれかが例外を出した場合はその例外を伝播する。
    timeout_sec 指定時は待ち切れなければ TimeoutError。
    """
    if not jobs:
        return {}
    if len(jobs) == 1:
        name, fn = next(iter(jobs.items()))
        return {name: fn()}

    workers = min(4, len(jobs))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {name: pool.submit(fn) for name, fn in jobs.items()}
        out: dict[str, Any] = {}
        for name, fut in futures.items():
            try:
                out[name] = fut.result(timeout=timeout_sec)
            except FuturesTimeout as e:
                raise TimeoutError(f"parallel job timed out: {name}") from e
        return out

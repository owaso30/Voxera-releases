import time

import pytest

from core.engine_parallel import run_parallel


def test_run_parallel_collects_named_results():
    out = run_parallel(
        {
            "a": lambda: 1,
            "b": lambda: 2,
        }
    )
    assert out == {"a": 1, "b": 2}


def test_run_parallel_propagates_failure():
    def boom():
        raise RuntimeError("nope")

    with pytest.raises(RuntimeError, match="nope"):
        run_parallel({"ok": lambda: 1, "bad": boom})


def test_run_parallel_timeout():
    def slow():
        time.sleep(0.4)
        return 1

    with pytest.raises(TimeoutError):
        run_parallel({"slow": slow, "fast": lambda: 2}, timeout_sec=0.05)

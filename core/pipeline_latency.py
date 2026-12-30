"""匿名のステージ別レイテンシ計測。

発話内容・ユーザー識別子・API キーは一切持たない。
モード種別と各ステージの所要ミリ秒だけを 1 行で残す。
"""
from __future__ import annotations

import logging
import time
from typing import Iterable

logger = logging.getLogger(__name__)

STAGE_ORDER: tuple[str, ...] = (
    "record_stop",
    "vad_trim",
    "stt",
    "proofread",
    "llm_edit",
    "dictionary",
    "inject",
)


class PipelineLatency:
    """録音停止からのステージ所要時間を積む。"""

    def __init__(self, mode: str) -> None:
        self.mode = str(mode or "unknown")
        self._ms: dict[str, int] = {}
        self._t0 = time.perf_counter()

    def add_ms(self, stage: str, elapsed_ms: int) -> None:
        self._ms[stage] = max(0, int(elapsed_ms))

    def span(self, stage: str) -> "_StageSpan":
        return _StageSpan(self, stage)

    def total_e2e_ms(self) -> int:
        return int((time.perf_counter() - self._t0) * 1000)

    def summary_line(self, stages: Iterable[str] = STAGE_ORDER) -> str:
        parts = [f"{name}={self._ms.get(name, 0)}" for name in stages]
        parts.append(f"total_e2e={self.total_e2e_ms()}")
        return f"latency mode={self.mode} " + " ".join(parts)

    def log_summary(self) -> None:
        logger.info("%s", self.summary_line())


class _StageSpan:
    def __init__(self, owner: PipelineLatency, stage: str) -> None:
        self._owner = owner
        self._stage = stage
        self._started = 0.0

    def __enter__(self) -> "_StageSpan":
        self._started = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        elapsed = int((time.perf_counter() - self._started) * 1000)
        prev = self._owner._ms.get(self._stage, 0)
        self._owner.add_ms(self._stage, prev + elapsed)

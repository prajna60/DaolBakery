"""PLC 읽기값(제품번호, 커터 사이클 카운트)을 작업 액션으로 바꾸는 순수 상태 머신."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PlcReading:
    product_no: int
    count: int


@dataclass
class OpenRunState:
    run_id: int
    product_no: int
    baseline: int
    last_count: int
    pieces_per_cycle: int


@dataclass(frozen=True)
class ClosedRunState:
    product_no: int
    last_count: int


@dataclass(frozen=True)
class OpenRun:
    product_no: int
    baseline: int


@dataclass(frozen=True)
class UpdateRun:
    run_id: int
    last_count: int
    cycles: int
    qty: int


@dataclass(frozen=True)
class MarkUnclosed:
    run_id: int


@dataclass(frozen=True)
class LogEvent:
    level: str
    message: str


Action = OpenRun | UpdateRun | MarkUnclosed | LogEvent


class RunTracker:
    def __init__(self, open_run: OpenRunState | None, last_closed: ClosedRunState | None):
        self._open = open_run
        self._last_closed = last_closed
        self._pending = False

    @property
    def open_run_id(self) -> int | None:
        return self._open.run_id if self._open is not None else None

    def on_reading(self, r: PlcReading) -> list[Action]:
        if self._pending:
            return []
        actions: list[Action] = []
        o = self._open
        if o is not None:
            if r.product_no == o.product_no and r.count >= o.last_count:
                if r.count == o.last_count:
                    return []
                o.last_count = r.count
                cycles = r.count - o.baseline
                return [UpdateRun(o.run_id, r.count, cycles, cycles * o.pieces_per_cycle)]
            actions.append(MarkUnclosed(o.run_id))
            if r.product_no == o.product_no and 0 < r.count < o.last_count:
                actions.append(LogEvent(
                    "warning",
                    f"카운트 감소 감지 (제품 {r.product_no}: {o.last_count} → {r.count})",
                ))
            self._open = None
            self._last_closed = None
        if r.count <= 0:
            return actions
        c = self._last_closed
        baseline = 0
        if c is not None and c.product_no == r.product_no:
            if r.count == c.last_count:
                return actions
            if r.count > c.last_count:
                baseline = c.last_count
        actions.append(OpenRun(r.product_no, baseline))
        self._pending = True
        return actions

    def on_run_opened(self, state: OpenRunState) -> None:
        self._open = state
        self._last_closed = None
        self._pending = False

    def on_run_closed_externally(self) -> None:
        if self._open is None:
            return
        self._last_closed = ClosedRunState(self._open.product_no, self._open.last_count)
        self._open = None

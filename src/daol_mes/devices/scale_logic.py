"""저울 출력 줄 파싱과 누적 계량(하나씩 올려 쌓기) 판정 순수 로직."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Union

from daol_mes.config import WeighingSettings

DEFAULT_SCALE_REGEX = r'^(?P<state>ST|US),(?P<kind>GS|NT),(?P<value>[+-]?\s*[\d.]+)\s*(?P<unit>kg|g)'


@dataclass(frozen=True)
class ScaleReading:
    stable: bool
    grams: float


def parse_scale_line(line: str, pattern: re.Pattern) -> ScaleReading | None:
    m = pattern.match(line.strip())
    if m is None:
        return None
    try:
        value = float("".join(m.group("value").split()))
    except ValueError:
        return None
    if m.group("unit") == "kg":
        value *= 1000
    return ScaleReading(m.group("state") == "ST", round(value, 1))


def judge(
    weight_g: float, std_g: float, tol_lower_g: float, tol_upper_g: float
) -> Literal["pass", "under", "over"]:
    w = round(weight_g, 1)
    if w < round(std_g - tol_lower_g, 1):
        return "under"
    if w > round(std_g + tol_upper_g, 1):
        return "over"
    return "pass"


@dataclass(frozen=True)
class Sample:
    weight_g: float
    cumulative_g: float


@dataclass(frozen=True)
class Suspect:
    weight_g: float
    cumulative_g: float
    flag: Literal["double", "abnormal"]


@dataclass(frozen=True)
class Removed:
    cumulative_g: float


@dataclass(frozen=True)
class OverloadWarning:
    cumulative_g: float


Event = Union[Sample, Suspect, Removed, OverloadWarning]


class StackWeigher:
    def __init__(self, std_g: float, s: WeighingSettings, baseline: float = 0.0):
        """baseline: 이미 계량대에 올라가 있는 누적 무게(g). 재시작 시 마지막 기록에서 이어 간다."""
        self._noise = round(s.noise_ratio * std_g, 1)
        self._double_low = round(s.double_low * std_g, 1)
        self._double_high = round(s.double_high * std_g, 1)
        self._zero_band = s.zero_band_g
        self._overload = s.overload_warn_g
        self._baseline = round(float(baseline), 1)
        self._overload_armed = True

    @property
    def baseline(self) -> float:
        return self._baseline

    def feed(self, r: ScaleReading) -> list[Event]:
        if not r.stable:
            return []
        v = r.grams
        if abs(v) <= self._zero_band:
            self._overload_armed = True
            if self._baseline == 0:
                return []
            self._baseline = 0.0
            return [Removed(v)]
        delta = round(v - self._baseline, 1)
        events: list[Event] = []
        if delta < 0:
            self._baseline = v
            events.append(Removed(v))
        elif delta < self._noise:
            pass
        elif delta < self._double_low:
            self._baseline = v
            events.append(Sample(delta, v))
        elif delta <= self._double_high:
            self._baseline = v
            events.append(Suspect(delta, v, "double"))
        else:
            self._baseline = v
            events.append(Suspect(delta, v, "abnormal"))
        if v > self._overload:
            if self._overload_armed:
                self._overload_armed = False
                events.append(OverloadWarning(v))
        else:
            self._overload_armed = True
        return events

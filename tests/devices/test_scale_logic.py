import re
from pathlib import Path

import pytest

from daol_mes.config import WeighingSettings, load_settings
from daol_mes.devices.scale_logic import (
    DEFAULT_SCALE_REGEX,
    OverloadWarning,
    Removed,
    Sample,
    ScaleReading,
    StackWeigher,
    Suspect,
    judge,
    parse_scale_line,
)

P = re.compile(DEFAULT_SCALE_REGEX)
WS = WeighingSettings(0.3, 1.6, 2.4, 1.0, 2500.0)


def feed_all(w, values, stable=True):
    return [e for v in values for e in w.feed(ScaleReading(stable, v))]


def test_default_regex_matches_example_config():
    root = Path(__file__).resolve().parents[2]
    s = load_settings(root / "config.example.toml")
    assert DEFAULT_SCALE_REGEX == s.scale.line_regex


def test_parse_stable_kg():
    assert parse_scale_line("ST,GS,+0.0321kg", P) == ScaleReading(True, 32.1)


def test_parse_unstable_g():
    assert parse_scale_line("US,GS,+  32.1 g", P) == ScaleReading(False, 32.1)


def test_parse_strips_crlf():
    assert parse_scale_line("ST,NT,-5.2 g\r\n", P) == ScaleReading(True, -5.2)


@pytest.mark.parametrize(
    "line",
    ["", "ST,GS", "garbage\x00\xff", "ST,GS,+abc kg", "ST,GS,+0.03", "ST,GS,+.g", "ST,GS,+1.2.3g"],
)
def test_parse_garbage_returns_none(line):
    assert parse_scale_line(line, P) is None


def test_judge_boundaries():
    assert judge(30.0, 32.0, 2.0, 2.0) == "pass"
    assert judge(34.0, 32.0, 2.0, 2.0) == "pass"
    assert judge(29.9, 32.0, 2.0, 2.0) == "under"
    assert judge(34.1, 32.0, 2.0, 2.0) == "over"


def test_stack_sequence_from_spec():
    w = StackWeigher(32.0, WS)
    out = feed_all(w, [32.1, 64.5, 96.4, 128.9])
    assert [e.weight_g for e in out] == [32.1, 32.4, 31.9, 32.5]
    assert w.baseline == 128.9


def test_unstable_ignored():
    w = StackWeigher(32.0, WS)
    assert feed_all(w, [32.1, 64.0], stable=False) == []
    assert w.baseline == 0.0


def test_double_load_suspect():
    w = StackWeigher(32.0, WS)
    assert feed_all(w, [64.0]) == [Suspect(64.0, 64.0, "double")]


def test_abnormal_jump():
    w = StackWeigher(32.0, WS)
    assert feed_all(w, [100.0]) == [Suspect(100.0, 100.0, "abnormal")]


def test_noise_ignored():
    w = StackWeigher(32.0, WS)
    assert feed_all(w, [32.1, 32.5]) == [Sample(32.1, 32.1)]
    assert w.baseline == 32.1


def test_negative_delta_removed():
    w = StackWeigher(32.0, WS)
    assert feed_all(w, [64.5, 32.0]) == [Suspect(64.5, 64.5, "double"), Removed(32.0)]
    assert w.baseline == 32.0


def test_clear_to_zero_then_continue():
    w = StackWeigher(32.0, WS)
    out = feed_all(w, [64.5, 0.4, 32.0])
    assert out[1:] == [Removed(0.4), Sample(32.0, 32.0)]
    assert w.baseline == 32.0


def test_zero_band_with_zero_baseline_is_silent():
    w = StackWeigher(32.0, WS)
    assert feed_all(w, [0.0, 0.8, -0.5]) == []


def test_overload_warn_once_and_rearm():
    w = StackWeigher(32.0, WS)
    out = feed_all(w, [2499.0, 2501.0, 2503.0])
    assert [e for e in out if isinstance(e, OverloadWarning)] == [OverloadWarning(2501.0)]
    feed_all(w, [0.0])
    again = feed_all(w, [2501.0])
    assert again[-1] == OverloadWarning(2501.0)
    assert isinstance(again[0], Suspect)


def test_seeded_baseline_continues_stack():
    # 재시작 후: 이미 32.1 g 가 올라가 있으면 같은 값은 무시되고 다음 투입만 기록
    w = StackWeigher(32.0, WS, baseline=32.1)
    assert w.baseline == 32.1
    out = feed_all(w, [32.1, 64.5])
    assert out == [Sample(32.4, 64.5)]


def test_seeded_baseline_then_cleared():
    w = StackWeigher(32.0, WS, baseline=64.5)
    assert feed_all(w, [0.0]) == [Removed(0.0)]
    assert w.baseline == 0.0

from datetime import timedelta
from pathlib import Path

import pytest

from daol_mes.config import load_settings
from daol_mes.timeutil import now_kst


def test_load_example_config():
    s = load_settings(Path("config.example.toml"))
    assert s.plc.product_register == 1000 and s.plc.count_register == 1002
    assert s.plc.framer == "ascii" and s.plc.baudrate == 9600 and s.plc.parity == "E" and s.plc.bytesize == 7
    assert s.plc.poll_interval_s == 0.5
    assert s.weighing.double_low == 1.6 and s.weighing.overload_warn_g == 2500


def test_env_var_path(tmp_path, monkeypatch):
    p = tmp_path / "c.toml"
    p.write_text(Path("config.example.toml").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("DAOL_MES_CONFIG", str(p))
    assert load_settings().web.port == 8000


def test_now_kst_is_aware():
    assert now_kst().utcoffset() == timedelta(hours=9)


def _write(tmp_path, old, new):
    text = Path("config.example.toml").read_text(encoding="utf-8")
    assert old in text
    p = tmp_path / "c.toml"
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    return p


REGEX_LINE = "line_regex = '^(?P<state>ST|US),(?P<kind>GS|NT),(?P<value>[+-]?\\s*[\\d.]+)\\s*(?P<unit>kg|g)'"


def test_invalid_regex_rejected(tmp_path):
    p = _write(tmp_path, REGEX_LINE, "line_regex = '^(?P<state>ST'")
    with pytest.raises(ValueError, match=r"scale\.line_regex 정규식이 올바르지 않습니다"):
        load_settings(p)


def test_regex_missing_named_groups_rejected(tmp_path):
    p = _write(tmp_path, REGEX_LINE, "line_regex = '^(?P<state>ST|US),(\\S+)'")
    with pytest.raises(ValueError, match=r"scale\.line_regex.*\(\?P<value>\.\.\.\), \(\?P<unit>\.\.\.\)"):
        load_settings(p)


def test_count_register_below_product_register_rejected(tmp_path):
    p = _write(tmp_path, "count_register = 1002", "count_register = 999")
    with pytest.raises(ValueError, match=r"plc\.count_register\(999\) 는 plc\.product_register\(1000\) 이상"):
        load_settings(p)


def test_invalid_transport_rejected(tmp_path):
    p = _write(tmp_path, 'transport = "serial"', 'transport = "udp"')
    with pytest.raises(ValueError, match=r'plc\.transport 는 "serial" 또는 "tcp"'):
        load_settings(p)


def test_invalid_framer_rejected(tmp_path):
    p = _write(tmp_path, 'framer = "ascii"', 'framer = "binary"')
    with pytest.raises(ValueError, match=r'plc\.framer 는 "ascii" 또는 "rtu"'):
        load_settings(p)


def test_collector_fails_fast_on_bad_config(tmp_path, monkeypatch, caplog):
    from daol_mes.collector import __main__ as collector_main

    p = _write(tmp_path, 'framer = "ascii"', 'framer = "binary"')
    monkeypatch.setenv("DAOL_MES_CONFIG", str(p))
    monkeypatch.setattr(collector_main, "make_engine",
                        lambda url: pytest.fail("설정 오류인데 DB 에 접속하면 안 됨"))
    assert collector_main.main() == 2
    assert any("plc.framer" in r.getMessage() for r in caplog.records)

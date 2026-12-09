from datetime import timedelta
from pathlib import Path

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

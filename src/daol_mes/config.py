import os
import re
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class DbSettings:
    url: str


@dataclass(frozen=True)
class WebSettings:
    host: str
    port: int
    secret_key: str


@dataclass(frozen=True)
class PlcSettings:
    enabled: bool
    transport: Literal["serial", "tcp"]
    port: str
    host: str
    tcp_port: int
    framer: Literal["ascii", "rtu"]
    baudrate: int
    bytesize: int
    parity: str
    stopbits: int
    slave: int
    product_register: int
    count_register: int
    poll_interval_s: float


@dataclass(frozen=True)
class ScaleSettings:
    enabled: bool
    url: str
    baudrate: int
    bytesize: int
    parity: str
    stopbits: int
    line_regex: str


@dataclass(frozen=True)
class WeighingSettings:
    noise_ratio: float
    double_low: float
    double_high: float
    zero_band_g: float
    overload_warn_g: float


@dataclass(frozen=True)
class Settings:
    db: DbSettings
    web: WebSettings
    plc: PlcSettings
    scale: ScaleSettings
    weighing: WeighingSettings


def _build(cls, data: dict):
    kwargs = {f.name: data[f.name] for f in fields(cls)}
    if cls is WeighingSettings:
        kwargs = {k: float(v) for k, v in kwargs.items()}
    if cls is PlcSettings:
        kwargs["poll_interval_s"] = float(kwargs["poll_interval_s"])
    return cls(**kwargs)


def _validate(s: Settings) -> None:
    """설정값 점검. 잘못되면 어떤 키가 문제인지 한글로 알려 준다 (수집기가 시작 즉시 멈추도록)."""
    try:
        pattern = re.compile(s.scale.line_regex)
    except re.error as e:
        raise ValueError(f"설정 오류: scale.line_regex 정규식이 올바르지 않습니다 ({e})") from None
    missing = [g for g in ("state", "value", "unit") if g not in pattern.groupindex]
    if missing:
        raise ValueError("설정 오류: scale.line_regex 에 이름 있는 그룹 "
                         + ", ".join(f"(?P<{g}>...)" for g in missing) + " 이(가) 없습니다")
    if s.plc.count_register < s.plc.product_register:
        raise ValueError(f"설정 오류: plc.count_register({s.plc.count_register}) 는 "
                         f"plc.product_register({s.plc.product_register}) 이상이어야 합니다")
    if s.plc.transport not in ("serial", "tcp"):
        raise ValueError(f"설정 오류: plc.transport 는 \"serial\" 또는 \"tcp\" 이어야 합니다 (현재: {s.plc.transport!r})")
    if s.plc.framer not in ("ascii", "rtu"):
        raise ValueError(f"설정 오류: plc.framer 는 \"ascii\" 또는 \"rtu\" 이어야 합니다 (현재: {s.plc.framer!r})")


def load_settings(path: Path | None = None) -> Settings:
    if path is None:
        path = Path(os.environ.get("DAOL_MES_CONFIG") or "config.toml")
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    settings = Settings(
        db=_build(DbSettings, raw["db"]),
        web=_build(WebSettings, raw["web"]),
        plc=_build(PlcSettings, raw["plc"]),
        scale=_build(ScaleSettings, raw["scale"]),
        weighing=_build(WeighingSettings, raw["weighing"]),
    )
    _validate(settings)
    return settings

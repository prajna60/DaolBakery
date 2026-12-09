import os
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


def load_settings(path: Path | None = None) -> Settings:
    if path is None:
        path = Path(os.environ.get("DAOL_MES_CONFIG") or "config.toml")
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    return Settings(
        db=_build(DbSettings, raw["db"]),
        web=_build(WebSettings, raw["web"]),
        plc=_build(PlcSettings, raw["plc"]),
        scale=_build(ScaleSettings, raw["scale"]),
        weighing=_build(WeighingSettings, raw["weighing"]),
    )

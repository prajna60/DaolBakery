"""저울 시리얼/소켓 줄 읽기."""
from __future__ import annotations

from typing import Protocol

import serial

from daol_mes.config import ScaleSettings
from daol_mes.devices.plc_reader import DeviceError


class ScaleReader(Protocol):
    def readline(self) -> str | None: ...

    def close(self) -> None: ...


class SerialScaleReader:
    def __init__(self, s: ScaleSettings):
        try:
            self._ser = serial.serial_for_url(
                s.url, baudrate=s.baudrate, bytesize=s.bytesize, parity=s.parity,
                stopbits=s.stopbits, timeout=1)
        except (serial.SerialException, OSError, ValueError) as e:
            raise DeviceError(str(e)) from e

    def readline(self) -> str | None:
        try:
            raw = self._ser.readline()
        except (serial.SerialException, OSError) as e:
            raise DeviceError(str(e)) from e
        if not raw:
            return None
        return raw.decode("ascii", errors="replace")

    def close(self) -> None:
        self._ser.close()

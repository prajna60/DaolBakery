"""PLC(Modbus) 읽기. 라이브러리 예외는 모두 DeviceError로 바꾼다."""
from __future__ import annotations

from typing import Protocol

from pymodbus import FramerType
from pymodbus.client import ModbusSerialClient, ModbusTcpClient
from pymodbus.exceptions import ModbusException

from daol_mes.config import PlcSettings
from daol_mes.devices.plc_logic import PlcReading


class DeviceError(Exception):
    """장비 통신 오류 (연결 실패, 읽기 실패, 오류 응답)."""


class PlcReader(Protocol):
    def read(self) -> PlcReading: ...

    def close(self) -> None: ...


class ModbusPlcReader:
    def __init__(self, s: PlcSettings):
        self._s = s
        framer = FramerType(s.framer)
        if s.transport == "serial":
            self._client = ModbusSerialClient(
                s.port, framer=framer, baudrate=s.baudrate, bytesize=s.bytesize,
                parity=s.parity, stopbits=s.stopbits, timeout=1, retries=1)
        else:
            self._client = ModbusTcpClient(s.host, port=s.tcp_port, framer=framer, timeout=1, retries=1)
        try:
            if not self._client.connect():
                raise DeviceError(f"PLC 연결 실패 ({s.port if s.transport == 'serial' else s.host})")
        except (ModbusException, OSError) as e:
            raise DeviceError(str(e)) from e

    def read(self) -> PlcReading:
        s = self._s
        try:
            rr = self._client.read_holding_registers(
                0x1000 + s.product_register, count=s.count_register - s.product_register + 1,
                device_id=s.slave)
        except (ModbusException, OSError) as e:
            raise DeviceError(str(e)) from e
        if rr.isError():
            raise DeviceError(f"Modbus 오류 응답: {rr}")
        regs = rr.registers
        return PlcReading(product_no=regs[0], count=regs[s.count_register - s.product_register])

    def close(self) -> None:
        self._client.close()

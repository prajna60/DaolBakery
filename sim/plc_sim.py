"""PLC 시뮬레이터 (Modbus 슬레이브). D1000/D1001/D1002 = 주소 0x13E8/0x13E9/0x13EA.

사용: python sim/plc_sim.py --port 5020 --framer ascii [--script "p 1203; go 5"]
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import threading

from pymodbus import FramerType
from pymodbus.simulator import DataType, SimData, SimDevice
from pymodbus.server import ModbusTcpServer

BASE = 0x1000
PRODUCT_ADDR = BASE + 1000   # D1000
COUNT_ADDR = BASE + 1002     # D1002
HR_FUNC = 3

HELP = """\
PLC 시뮬레이터 명령:
  p <번호>      제품 번호(D1000) 설정
  go [초당횟수]  카운트(D1002)를 초당 횟수만큼 1씩 자동 증가 (기본 1.0)
  stop          자동 증가 중지
  r             카운트를 0으로
  set <값>      카운트를 값으로 설정
  help          도움말
  quit          종료 (Ctrl+C 도 가능)
"""


class PlcState:
    """레지스터 값은 내부에 보관하고, 변경 시 서버 데이터스토어로 밀어 넣는다."""

    def __init__(self, server: ModbusTcpServer, loop: asyncio.AbstractEventLoop, device_id: int = 1) -> None:
        self._server, self._loop, self._dev = server, loop, device_id
        self._vals = {PRODUCT_ADDR: 0, COUNT_ADDR: 0}
        self._lock = threading.Lock()
        self._go_stop: threading.Event | None = None

    def get(self, addr: int) -> int:
        return self._vals[addr]

    def put(self, addr: int, v: int) -> None:
        v &= 0xFFFF
        self._vals[addr] = v
        asyncio.run_coroutine_threadsafe(
            self._server.async_setValues(self._dev, HR_FUNC, addr, [v]), self._loop).result(timeout=5)

    def inc(self) -> None:
        with self._lock:
            self.put(COUNT_ADDR, (self.get(COUNT_ADDR) + 1) % 65536)

    def go(self, rate: float) -> None:
        self.stop_go()
        ev = threading.Event()
        self._go_stop = ev

        def loop() -> None:
            while not ev.wait(1.0 / rate):
                self.inc()

        threading.Thread(target=loop, daemon=True).start()

    def stop_go(self) -> None:
        if self._go_stop:
            self._go_stop.set()
            self._go_stop = None

    def set_product(self, n: int) -> None:
        self.put(PRODUCT_ADDR, n)

    def set_count(self, n: int) -> None:
        self.put(COUNT_ADDR, n)

    def inc(self) -> None:
        with self._lock:
            self.put(COUNT_ADDR, (self.get(COUNT_ADDR) + 1) % 65536)

    def go(self, rate: float) -> None:
        self.stop_go()
        ev = threading.Event()
        self._go_stop = ev

        def loop() -> None:
            while not ev.wait(1.0 / rate):
                self.inc()

        threading.Thread(target=loop, daemon=True).start()

    def stop_go(self) -> None:
        if self._go_stop:
            self._go_stop.set()
            self._go_stop = None


def run_command(st: PlcState, line: str) -> bool:
    """명령 1개 실행. 종료 명령이면 False."""
    parts = line.split()
    if not parts:
        return True
    cmd, args = parts[0].lower(), parts[1:]
    try:
        if cmd == "p":
            st.set_product(int(args[0]))
        elif cmd == "go":
            rate = float(args[0]) if args else 1.0
            if rate <= 0:
                raise ValueError("속도는 0보다 커야 합니다")
            st.go(rate)
        elif cmd == "stop":
            st.stop_go()
        elif cmd == "r":
            st.set_count(0)
        elif cmd == "set":
            st.set_count(int(args[0]))
        elif cmd == "help":
            print(HELP, flush=True)
        elif cmd in ("quit", "exit"):
            return False
        else:
            print(f"알 수 없는 명령: {line}", flush=True)
            return True
    except (IndexError, ValueError) as e:
        print(f"명령 오류 ({line}): {e}", flush=True)
        return True
    print(f"제품={st.get(PRODUCT_ADDR)} 수량={st.get(COUNT_ADDR)}", flush=True)
    return True


def stdin_loop(st: PlcState, script: str | None, stop_server) -> None:
    if script:
        for c in script.split(";"):
            if not run_command(st, c.strip()):
                stop_server()
                return
    for line in sys.stdin:
        if not run_command(st, line.strip()):
            break
    # stdin 이 닫혀도(EOF) 서버는 계속 동작한다. quit 일 때만 종료.
    else:
        return
    stop_server()


async def serve(args) -> None:
    # D1000..D1002 = 0x13E8..0x13EA 만 제공하는 희소 블록
    device = SimDevice(id=args.slave, simdata=[
        SimData(address=PRODUCT_ADDR, count=3, values=0, datatype=DataType.REGISTERS)])
    server = ModbusTcpServer(device, framer=FramerType(args.framer), address=(args.host, args.port))
    loop = asyncio.get_running_loop()
    st = PlcState(server, loop, args.slave)
    print(f"PLC 시뮬레이터 시작: {args.host}:{args.port} framer={args.framer}", flush=True)
    print(HELP, flush=True)
    threading.Thread(
        target=stdin_loop,
        args=(st, args.script, lambda: loop.call_soon_threadsafe(lambda: asyncio.ensure_future(server.shutdown()))),
        daemon=True,
    ).start()
    await server.serve_forever()


def main() -> None:
    ap = argparse.ArgumentParser(description="PLC(Modbus) 시뮬레이터")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5020)
    ap.add_argument("--framer", default="ascii", choices=["ascii", "rtu", "socket"])
    ap.add_argument("--slave", type=int, default=1)
    ap.add_argument("--script", help='시작 시 실행할 명령 (세미콜론 구분). 예: "p 1203; set 10"')
    args = ap.parse_args()
    try:
        asyncio.run(serve(args))
    except KeyboardInterrupt:
        print("종료합니다.", flush=True)


if __name__ == "__main__":
    main()

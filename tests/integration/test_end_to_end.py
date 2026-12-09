"""시뮬레이터(서브프로세스) + 실제 리더 + collector worker 스레드 + DB 통합 시험.

실행: pytest -m integration -v
"""
import socket
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import select

from daol_mes.collector.plc_worker import run_plc_worker
from daol_mes.collector.scale_worker import run_scale_worker
from daol_mes.db import make_session_factory
from daol_mes.devices.plc_reader import ModbusPlcReader
from daol_mes.devices.scale_reader import SerialScaleReader
from daol_mes.models import Item, ProductionRun, User, WeighSample
from daol_mes.services.quality import start_session
from daol_mes.timeutil import now_kst

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_port(port: int, timeout: float = 10.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            return
        except OSError:
            time.sleep(0.1)
    raise TimeoutError(f"포트 {port} 가 열리지 않음")


def poll(fn, timeout: float = 10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("시간 내에 조건이 만족되지 않음")


def spawn(script: str, *args: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, str(ROOT / "sim" / script), *args],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        text=True, cwd=ROOT)


def send(p: subprocess.Popen, cmd: str) -> None:
    p.stdin.write(cmd + "\n")
    p.stdin.flush()


def test_plc_and_scale_end_to_end(db_session, _test_engine, settings):
    sf = make_session_factory(_test_engine)
    plc_port, scale_port = free_port(), free_port()
    plc_s = replace(settings.plc, transport="tcp", host="127.0.0.1", tcp_port=plc_port,
                    framer="ascii", poll_interval_s=0.1)
    scale_s = replace(settings.scale, url=f"socket://127.0.0.1:{scale_port}")

    item = Item(code="P1", name="단팥빵", item_type="product", unit="EA", plc_product_no=1203,
                std_weight_g=32, tol_lower_g=2, tol_upper_g=2)
    user = User(login_id="u", password_hash="x", name="u", role="operator", active=True)
    db_session.add_all([item, user])
    db_session.commit()

    stop = threading.Event()
    procs: list[subprocess.Popen] = []
    threads: list[threading.Thread] = []
    try:
        plc = spawn("plc_sim.py", "--port", str(plc_port), "--framer", "ascii")
        scale = spawn("scale_sim.py", "--port", str(scale_port))
        procs += [plc, scale]
        wait_port(plc_port)
        wait_port(scale_port)

        send(plc, "p 1203")
        threads.append(threading.Thread(target=run_plc_worker, daemon=True, args=(
            sf, lambda: ModbusPlcReader(plc_s), plc_s, stop)))
        threads.append(threading.Thread(target=run_scale_worker, daemon=True, args=(
            sf, lambda: SerialScaleReader(scale_s), scale_s, settings.weighing, stop)))
        for t in threads:
            t.start()

        # PLC: 카운트가 0보다 커지면 런이 열리고 수량이 쌓인다
        send(plc, "set 10")

        def run_qty():
            with sf() as db:
                r = db.scalar(select(ProductionRun))
                return r is not None and r.qty == 10
        poll(run_qty, timeout=5)  # 2초 이내가 기준이지만 느린 CI 를 감안해 여유

        # 저울: 세션 시작 후 두 개 올림
        with sf() as db:
            start_session(db, item.id, now_kst().date(), user.id, now_kst())
            db.commit()
        time.sleep(0.6)

        def weights():
            with sf() as db:
                return [float(x) for x in db.scalars(select(WeighSample.weight_g).order_by(WeighSample.seq))]
        send(scale, "add 32.0")
        poll(lambda: len(weights()) >= 1, timeout=5)
        send(scale, "add 32.4")
        poll(lambda: len(weights()) >= 2, timeout=5)
        assert weights() == [32.0, 32.4]
    finally:
        stop.set()
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        for t in threads:
            t.join(timeout=5)

"""python -m daol_mes.collector — PLC/저울 수집 프로세스."""
from __future__ import annotations

import logging
import signal
import sys
import threading

from daol_mes.collector.plc_worker import log_event, run_plc_worker
from daol_mes.collector.scale_worker import run_scale_worker
from daol_mes.config import load_settings
from daol_mes.db import make_engine, make_session_factory
from daol_mes.devices.plc_reader import ModbusPlcReader
from daol_mes.devices.scale_reader import SerialScaleReader

log = logging.getLogger("daol_mes.collector")


def main() -> int:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        settings = load_settings()
    except ValueError as e:  # 설정 오류(정규식·레지스터·통신 방식 등)는 즉시 알리고 멈춘다
        log.error("%s", e)
        return 2
    sf = make_session_factory(make_engine(settings.db.url))
    stop = threading.Event()

    def handler(signum, frame):
        stop.set()

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):  # SIGBREAK: Windows Ctrl+Break
        sig = getattr(signal, name, None)
        if sig is not None:
            signal.signal(sig, handler)

    threads: list[threading.Thread] = []
    if settings.plc.enabled:
        threads.append(threading.Thread(
            target=run_plc_worker, name="plc", daemon=True,
            args=(sf, lambda: ModbusPlcReader(settings.plc), settings.plc, stop)))
    if settings.scale.enabled:
        threads.append(threading.Thread(
            target=run_scale_worker, name="scale", daemon=True,
            args=(sf, lambda: SerialScaleReader(settings.scale), settings.scale,
                  settings.weighing, stop)))

    log_event(sf, "collector", "info", "수집 프로세스 시작")
    log.info("collector 시작 (workers: %s)", [t.name for t in threads])
    for t in threads:
        t.start()
    reported: set[str] = set()
    while not stop.wait(0.5):
        for t in threads:
            if not t.is_alive() and t.name not in reported:
                reported.add(t.name)
                log.error("%s worker 스레드가 종료되었습니다", t.name)
                log_event(sf, "collector", "error", f"{t.name} worker 스레드 종료")
    for t in threads:
        t.join(timeout=10)
    log_event(sf, "collector", "info", "수집 프로세스 종료")
    log.info("collector 종료")
    return 0


if __name__ == "__main__":
    sys.exit(main())

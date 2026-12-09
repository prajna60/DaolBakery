"""저울 수집 루프. 장비/DB 오류로 죽지 않는다."""
from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import Session

from daol_mes.collector.plc_worker import (
    RETRY_DB_S, RETRY_DEVICE_S, STATUS_INTERVAL_S, log_event, set_device_status,
)
from daol_mes.config import ScaleSettings, WeighingSettings
from daol_mes.devices.scale_logic import StackWeigher, parse_scale_line
from daol_mes.devices.scale_reader import ScaleReader
from daol_mes.models import EventLog
from daol_mes.services import notify
from daol_mes.services.quality import apply_events, last_cumulative_g, open_session
from daol_mes.timeutil import now_kst

log = logging.getLogger(__name__)

LIVE_INTERVAL_S = 0.25
NO_DATA_TIMEOUT_S = 5.0


def run_scale_worker(
    session_factory: Callable[[], Session],
    reader_factory: Callable[[], ScaleReader],
    s: ScaleSettings,
    w: WeighingSettings,
    stop: threading.Event,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = now_kst,
) -> None:
    pattern = re.compile(s.line_regex)
    reader: ScaleReader | None = None
    weigher: tuple[int, StackWeigher] | None = None   # (session_id, weigher)
    connected: bool | None = None
    status_at: datetime | None = None
    live_at: datetime | None = None
    last_data_at = now()

    def record_down(msg: str) -> None:
        nonlocal connected
        try:
            with session_factory() as db:
                t = now()
                set_device_status(db, "scale", False, t, msg)
                if connected is not False:
                    db.add(EventLog(at=t, source="scale", level="warning", message=f"저울 연결 끊김: {msg}"))
                    notify.send(db, "scale", {"type": "device", "connected": False})
                db.commit()
            connected = False
        except Exception:
            log.exception("저울 상태 기록 실패")

    def device_failed(e: Exception) -> None:
        nonlocal reader
        if reader is not None:
            try:
                reader.close()
            except Exception:
                pass
            reader = None
        log.warning("저울 오류: %s", e)
        record_down(str(e))
        sleep(RETRY_DEVICE_S)

    def process(line: str) -> None:
        nonlocal weigher, connected, status_at, live_at
        t = now()
        reading = parse_scale_line(line, pattern)
        status_due = (connected is not True or status_at is None
                      or (t - status_at).total_seconds() >= STATUS_INTERVAL_S)
        live_due = reading is not None and (
            live_at is None or (t - live_at).total_seconds() >= LIVE_INTERVAL_S)
        new_status_at, new_live_at = status_at, live_at
        was_connected = connected
        with session_factory() as db:
            try:
                if status_due:
                    set_device_status(db, "scale", True, t)
                    new_status_at = t
                    if was_connected is not True:
                        db.add(EventLog(at=t, source="scale", level="info", message="저울 연결됨"))
                        notify.send(db, "scale", {"type": "device", "connected": True})
                if reading is not None:
                    if live_due:
                        notify.send(db, "scale", {"type": "live", "grams": reading.grams,
                                                  "stable": reading.stable})
                        new_live_at = t
                    session = open_session(db)
                    if session is None:
                        weigher = None
                    else:
                        if weigher is None or weigher[0] != session.id:
                            # 재시작/DB 오류 뒤에는 이미 올라간 무게를 다시 기록하지 않도록 마지막 누적값에서 시작
                            weigher = (session.id, StackWeigher(float(session.std_weight_g), w,
                                                                last_cumulative_g(db, session.id)))
                        if reading.stable:
                            events = weigher[1].feed(reading)
                            if events:
                                apply_events(db, session, events, t)
                db.commit()
            except Exception as e:
                db.rollback()
                weigher = None
                log.exception("저울 DB 처리 오류")
                log_event(session_factory, "scale", "error", f"저울 처리 오류: {e}", now)
                sleep(RETRY_DB_S)
                return
        connected, status_at, live_at = True, new_status_at, new_live_at

    while not stop.is_set():
        try:
            if reader is None:
                try:
                    reader = reader_factory()
                except Exception as e:
                    device_failed(e)
                    continue
                last_data_at = now()
            try:
                line = reader.readline()
            except Exception as e:
                device_failed(e)
                continue
            if not line:
                if connected is not False and (now() - last_data_at).total_seconds() >= NO_DATA_TIMEOUT_S:
                    record_down("저울 응답 없음")  # 포트는 열어 둔 채 계속 읽는다
                continue
            last_data_at = now()
            process(line)
        except Exception:  # 최후 보호: 어떤 오류도 스레드를 죽이지 않는다
            log.exception("저울 루프 예상치 못한 오류")
            weigher = None
            sleep(RETRY_DB_S)
    if reader is not None:
        try:
            reader.close()
        except Exception:
            pass

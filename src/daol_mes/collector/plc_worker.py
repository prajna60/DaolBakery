"""PLC 수집 루프. 장비/DB 오류로 죽지 않는다."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import Session

from daol_mes.config import PlcSettings
from daol_mes.devices.plc_logic import PlcReading, RunTracker
from daol_mes.devices.plc_reader import PlcReader
from daol_mes.models import DeviceStatus, EventLog
from daol_mes.services import notify
from daol_mes.services.production import apply_actions, is_still_running, load_tracker_state
from daol_mes.timeutil import now_kst

log = logging.getLogger(__name__)

RETRY_DEVICE_S = 5
RETRY_DB_S = 2
STATUS_INTERVAL_S = 1.0


def set_device_status(db: Session, device: str, connected: bool, now: datetime,
                      error: str | None = None) -> None:
    st = db.get(DeviceStatus, device)
    if st is None:
        st = DeviceStatus(device=device)
        db.add(st)
    st.connected, st.updated_at = connected, now
    if connected:
        st.last_seen_at, st.last_error = now, None
    else:
        st.last_error = error


def log_event(session_factory: Callable[[], Session], source: str, level: str, message: str,
              now: Callable[[], datetime] = now_kst) -> None:
    """별도 세션으로 EventLog를 남긴다. 실패는 무시한다."""
    try:
        with session_factory() as db:
            db.add(EventLog(at=now(), source=source, level=level, message=message))
            db.commit()
    except Exception:
        log.exception("EventLog 기록 실패")


def run_plc_worker(
    session_factory: Callable[[], Session],
    reader_factory: Callable[[], PlcReader],
    s: PlcSettings,
    stop: threading.Event,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = now_kst,
) -> None:
    reader: PlcReader | None = None
    tracker: RunTracker | None = None
    connected: bool | None = None          # DB에 반영된 연결 상태
    status_at: datetime | None = None      # device_status 마지막 기록 시각
    last_notified: tuple | None = None

    def device_failed(e: Exception) -> None:
        nonlocal reader, connected, last_notified
        if reader is not None:
            try:
                reader.close()
            except Exception:
                pass
            reader = None
        log.warning("PLC 오류: %s", e)
        try:
            with session_factory() as db:
                t = now()
                set_device_status(db, "plc", False, t, str(e))
                if connected is not False:
                    db.add(EventLog(at=t, source="plc", level="warning", message=f"PLC 연결 끊김: {e}"))
                key = (False, None, None)
                if last_notified != key:
                    notify.send(db, "plc", {"connected": False, "product_no": None, "count": None})
                db.commit()
            connected, last_notified = False, key
        except Exception:
            log.exception("PLC 상태 기록 실패")
        sleep(RETRY_DEVICE_S)

    def process(reading: PlcReading) -> None:
        nonlocal tracker, connected, status_at, last_notified
        t = now()
        new_connected, new_status_at, new_notified = connected, status_at, last_notified
        with session_factory() as db:
            try:
                if tracker is None:
                    tracker = RunTracker(*load_tracker_state(db))
                rid = tracker.open_run_id
                if rid is not None and not is_still_running(db, rid):
                    tracker.on_run_closed_externally()
                actions = tracker.on_reading(reading)
                opened = apply_actions(db, actions, t)
                if opened:
                    for st in opened:
                        tracker.on_run_opened(st)
                    apply_actions(db, tracker.on_reading(reading), t)
                if (connected is not True or status_at is None
                        or (t - status_at).total_seconds() >= STATUS_INTERVAL_S):
                    set_device_status(db, "plc", True, t)
                    new_status_at = t
                if connected is not True:
                    db.add(EventLog(at=t, source="plc", level="info", message="PLC 연결됨"))
                key = (True, reading.product_no, reading.count)
                if last_notified != key:
                    notify.send(db, "plc", {"connected": True, "product_no": reading.product_no,
                                            "count": reading.count})
                    new_notified = key
                db.commit()
                new_connected = True
            except Exception as e:
                db.rollback()
                tracker = None  # 커밋 전에 상태가 바뀌었으므로 DB 기준으로 재구성
                log.exception("PLC DB 처리 오류")
                log_event(session_factory, "plc", "error", f"PLC 처리 오류: {e}", now)
                sleep(RETRY_DB_S)
                return
        connected, status_at, last_notified = new_connected, new_status_at, new_notified

    while not stop.is_set():
        try:
            if reader is None:
                try:
                    reader = reader_factory()
                except Exception as e:
                    device_failed(e)
                    continue
            try:
                reading = reader.read()
            except Exception as e:
                device_failed(e)
                continue
            process(reading)
            sleep(s.poll_interval_s)
        except Exception:  # 최후 보호: 어떤 오류도 스레드를 죽이지 않는다
            log.exception("PLC 루프 예상치 못한 오류")
            tracker = None
            sleep(RETRY_DB_S)
    if reader is not None:
        try:
            reader.close()
        except Exception:
            pass

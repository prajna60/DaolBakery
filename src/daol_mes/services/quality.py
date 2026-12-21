import statistics
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from daol_mes.devices.scale_logic import Event, OverloadWarning, Removed, Sample, Suspect, judge
from daol_mes.models import Item, WeighSample, WeighSession
from daol_mes.services import notify
from daol_mes.sorting import natural_key


@dataclass
class QualityStat:
    item_id: int
    item_code: str
    item_name: str
    n: int
    mean: float
    stdev: float | None
    under: int
    over: int
    defect_rate: float


def open_session(db: Session) -> WeighSession | None:
    return db.scalar(select(WeighSession).where(WeighSession.status == "open"))


def start_session(db: Session, item_id: int, production_date: date, user_id: int, now: datetime) -> WeighSession:
    item = db.get(Item, item_id)
    if item is None or item.std_weight_g is None or item.tol_lower_g is None or item.tol_upper_g is None:
        raise ValueError("표준중량이 등록되지 않은 제품입니다")
    if open_session(db) is not None:
        raise ValueError("진행 중인 계량이 있습니다")
    s = WeighSession(item_id=item_id, production_date=production_date, started_at=now, status="open",
                     std_weight_g=item.std_weight_g, tol_lower_g=item.tol_lower_g,
                     tol_upper_g=item.tol_upper_g, user_id=user_id)
    db.add(s)
    db.flush()
    notify.send(db, "scale", {"type": "session", "event": "started", "session_id": s.id})
    return s


def end_session(db: Session, session_id: int, memo: str | None, now: datetime) -> None:
    s = db.get(WeighSession, session_id)
    if s is None or s.status != "open":
        raise ValueError("진행 중인 계량이 아닙니다")
    s.status, s.ended_at, s.memo = "closed", now, (memo or "").strip() or None
    db.flush()
    notify.send(db, "scale", {"type": "session", "event": "ended", "session_id": s.id})


def _judge(s: WeighSession, weight: float) -> str:
    return judge(weight, float(s.std_weight_g), float(s.tol_lower_g), float(s.tol_upper_g))


def _max_seq(db: Session, session_id: int) -> int:
    rows = db.scalars(select(WeighSample.seq).where(WeighSample.session_id == session_id))
    return max(rows, default=0)


def last_cumulative_g(db: Session, session_id: int) -> float:
    """세션의 마지막 기록/확인대기 샘플 누적 무게. 없으면 0 (저울 worker 재시작 시 기준값)."""
    v = db.scalar(select(WeighSample.cumulative_g)
                  .where(WeighSample.session_id == session_id,
                         WeighSample.state.in_(("recorded", "pending")))
                  .order_by(WeighSample.seq.desc(), WeighSample.id.desc()).limit(1))
    return float(v) if v is not None else 0.0


def overload_g(db: Session, session: WeighSession | None, limit_g: float) -> float | None:
    """마지막 누적 무게가 과부하 경고 기준을 넘으면 그 값을, 아니면 None (화면 경고 표시용)."""
    if session is None:
        return None
    cum = last_cumulative_g(db, session.id)
    return cum if cum > limit_g else None


def apply_events(db: Session, session: WeighSession, events: list[Event], now: datetime) -> None:
    seq = _max_seq(db, session.id)
    for e in events:
        if isinstance(e, (Removed, OverloadWarning)):
            kind = "removed" if isinstance(e, Removed) else "overload"
            notify.send(db, "scale", {"type": kind, "session_id": session.id, "cumulative_g": e.cumulative_g})
            continue
        seq += 1
        if isinstance(e, Sample):
            result = _judge(session, e.weight_g)
            row = WeighSample(session_id=session.id, seq=seq, measured_at=now, cumulative_g=e.cumulative_g,
                              weight_g=e.weight_g, result=result, discarded=result != "pass",
                              flag="normal", state="recorded")
        else:
            row = WeighSample(session_id=session.id, seq=seq, measured_at=now, cumulative_g=e.cumulative_g,
                              weight_g=e.weight_g, result=None, discarded=False, flag=e.flag, state="pending")
        db.add(row)
        db.flush()
        notify.send(db, "scale", {"type": "sample", "session_id": session.id, "sample_id": row.id,
                                  "seq": row.seq, "weight_g": float(row.weight_g), "result": row.result,
                                  "state": row.state, "flag": row.flag})


def resolve_pending(db: Session, sample_id: int, action: Literal["ignore", "as_one", "split_two"]) -> None:
    row = db.get(WeighSample, sample_id)
    if row is None or row.state != "pending":
        raise ValueError("확인 대상이 아닙니다")
    session = db.get(WeighSession, row.session_id)
    weight = float(row.weight_g)
    if action == "ignore":
        row.state = "ignored"
    elif action == "as_one":
        _record(session, row, weight)
    elif action == "split_two":
        half = round(weight / 2, 1)
        later = db.scalars(select(WeighSample).where(
            WeighSample.session_id == row.session_id, WeighSample.seq > row.seq)
            .order_by(WeighSample.seq.desc())).all()
        for r in later:  # 큰 순번부터 올려 중복을 피한다
            r.seq += 1
        _record(session, row, half)
        db.add(WeighSample(session_id=row.session_id, seq=row.seq + 1, measured_at=row.measured_at,
                           cumulative_g=row.cumulative_g, weight_g=Decimal(str(half)), result=row.result,
                           discarded=row.discarded, flag=row.flag, state="recorded"))
    else:
        raise ValueError("알 수 없는 처리입니다")
    db.flush()
    notify.send(db, "scale", {"type": "resolved", "session_id": row.session_id, "sample_id": row.id,
                              "action": action})


def _record(session: WeighSession, row: WeighSample, weight: float) -> None:
    row.weight_g = Decimal(str(weight))
    row.result = _judge(session, weight)
    row.discarded = row.result != "pass"
    row.state = "recorded"


def _recorded(db: Session, start: date, end: date, item_id: int | None):
    stmt = (select(WeighSession, WeighSample).join(WeighSample, WeighSample.session_id == WeighSession.id)
            .where(WeighSample.state == "recorded", WeighSession.production_date >= start,
                   WeighSession.production_date <= end))
    if item_id is not None:
        stmt = stmt.where(WeighSession.item_id == item_id)
    return db.execute(stmt).all()


def stats(db: Session, start: date, end: date, item_id: int | None) -> list[QualityStat]:
    groups: dict[int, list[WeighSample]] = {}
    for sess, smp in _recorded(db, start, end, item_id):
        groups.setdefault(sess.item_id, []).append(smp)
    items = {i.id: i for i in db.scalars(select(Item).where(Item.id.in_(groups)))}
    out = []
    for iid, rows in groups.items():
        w = [float(r.weight_g) for r in rows]
        under = sum(r.result == "under" for r in rows)
        over = sum(r.result == "over" for r in rows)
        out.append(QualityStat(iid, items[iid].code, items[iid].name, len(w), statistics.fmean(w),
                               statistics.stdev(w) if len(w) >= 2 else None, under, over,
                               (under + over) / len(w)))
    out.sort(key=lambda s: natural_key(s.item_code))
    return out


def daily_trend(db: Session, start: date, end: date, item_id: int) -> list[tuple[date, float, float, float]]:
    days: dict[date, list[float]] = {}
    for sess, smp in _recorded(db, start, end, item_id):
        days.setdefault(sess.production_date, []).append(float(smp.weight_g))
    return [(d, statistics.fmean(w), min(w), max(w)) for d, w in sorted(days.items())]

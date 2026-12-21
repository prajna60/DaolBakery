from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from daol_mes.devices.plc_logic import (
    Action, ClosedRunState, LogEvent, MarkUnclosed, OpenRun, OpenRunState, UpdateRun,
)
from daol_mes.models import EventLog, Item, ProductionPlan, ProductionRun
from daol_mes.services import audit, notify
from daol_mes.sorting import natural_key


@dataclass
class DailyRow:
    work_date: date
    item_id: int
    item_code: str
    item_name: str
    plan_qty: int | None
    actual_qty: int
    rate: float | None


def _item_by_plc(db: Session, product_no: int) -> Item | None:
    return db.scalar(select(Item).where(Item.plc_product_no == product_no))


def load_tracker_state(db: Session) -> tuple[OpenRunState | None, ClosedRunState | None]:
    run = db.scalar(select(ProductionRun).where(ProductionRun.status == "running")
                    .order_by(ProductionRun.started_at.desc(), ProductionRun.id.desc()).limit(1))
    if run is not None:
        item = db.get(Item, run.item_id) if run.item_id else None
        return OpenRunState(run.id, run.plc_product_no, run.baseline_count, run.last_count,
                            item.pieces_per_cycle if item else 1), None
    last = db.scalar(select(ProductionRun)
                     .where(ProductionRun.source == "plc", ProductionRun.status != "running")
                     .order_by(ProductionRun.started_at.desc(), ProductionRun.id.desc()).limit(1))
    if last is not None and last.status == "done":
        return None, ClosedRunState(last.plc_product_no, last.last_count)
    return None, None


def _log(db: Session, now: datetime, level: str, message: str) -> None:
    db.add(EventLog(at=now, source="plc", level=level, message=message))


def apply_actions(db: Session, actions: list[Action], now: datetime) -> list[OpenRunState]:
    """PLC 액션을 DB에 반영한다 (commit은 호출자가 한다, flush만 한다).

    새로 연 작업마다 OpenRunState를 돌려준다. 이때 last_count는 판독값이 아니라
    baseline과 같다. 호출자는 같은 판독값을 트래커에 다시 넣어 UpdateRun을 얻어야 한다.
    """
    opened: list[OpenRunState] = []
    for a in actions:
        if isinstance(a, OpenRun):
            item = _item_by_plc(db, a.product_no)
            if item is None:
                _log(db, now, "warning", f"미등록 PLC 제품번호 {a.product_no}")
            run = ProductionRun(
                item_id=item.id if item else None, plc_product_no=a.product_no, work_date=now.date(),
                started_at=now, status="running", baseline_count=a.baseline, last_count=a.baseline,
                cycles=0, qty=0, source="plc", hand_modified=False)
            db.add(run)
            db.flush()
            opened.append(OpenRunState(run.id, a.product_no, a.baseline, a.baseline,
                                       item.pieces_per_cycle if item else 1))
            notify.send(db, "runs", {"event": "opened", "run_id": run.id})
        elif isinstance(a, UpdateRun):
            # 행 잠금 후 최신 상태로 다시 읽는다: 웹 "작업 종료"와 동시에 와도 종료된 작업을 덮지 않는다
            run = db.get(ProductionRun, a.run_id, with_for_update=True, populate_existing=True)
            if run is None:
                _log(db, now, "warning", f"작업 {a.run_id}을(를) 찾을 수 없어 갱신을 건너뜁니다")
                continue
            if run.status != "running":
                continue  # 이미 종료/미종료 처리된 작업은 수량을 바꾸지 않는다
            item = db.get(Item, run.item_id) if run.item_id else None
            # DB가 기준: 품목 연결/1회당 개수 변경이 트래커의 오래된 값에 덮이지 않게 한다
            run.last_count, run.cycles = a.last_count, a.cycles
            run.qty = a.cycles * (item.pieces_per_cycle if item else 1)
            db.flush()
            notify.send(db, "runs", {"event": "updated", "run_id": run.id, "qty": run.qty})
        elif isinstance(a, MarkUnclosed):
            run = db.get(ProductionRun, a.run_id, with_for_update=True, populate_existing=True)
            if run is None:
                _log(db, now, "warning", f"작업 {a.run_id}을(를) 찾을 수 없어 미종료 표시를 건너뜁니다")
                continue
            if run.status != "running":
                continue  # 웹에서 먼저 종료된 작업을 미종료로 되돌리지 않는다
            run.status, run.ended_at = "unclosed", now
            _log(db, now, "warning", f"작업 {run.id}이(가) 종료 신호 없이 중단되어 미종료로 표시했습니다")
            db.flush()
            notify.send(db, "runs", {"event": "unclosed", "run_id": run.id})
        elif isinstance(a, LogEvent):
            _log(db, now, a.level, a.message)
    db.flush()
    return opened


def is_still_running(db: Session, run_id: int) -> bool:
    return db.scalar(select(ProductionRun.status).where(ProductionRun.id == run_id)) == "running"


def end_run(db: Session, run_id: int, user_id: int, now: datetime) -> None:
    run = db.get(ProductionRun, run_id)
    if run is None or run.status not in ("running", "unclosed"):
        raise ValueError("이미 종료된 작업입니다")
    before = {"status": run.status, "ended_at": run.ended_at and run.ended_at.isoformat()}
    if run.status == "running":
        run.ended_at = now  # 미종료 작업은 실제 중단 시각을 유지한다
    run.status = "done"
    audit.record(db, user_id, "production_runs", run.id, "update", before,
                 {"status": "done", "ended_at": run.ended_at.isoformat()})
    db.flush()
    notify.send(db, "runs", {"event": "ended", "run_id": run.id})


def link_unregistered(db: Session, item: Item) -> int:
    if item.plc_product_no is None:
        return 0
    runs = db.scalars(select(ProductionRun).where(
        ProductionRun.item_id.is_(None), ProductionRun.plc_product_no == item.plc_product_no)).all()
    for r in runs:
        r.item_id = item.id
        r.qty = r.cycles * item.pieces_per_cycle
    db.flush()
    return len(runs)


def daily_summary(db: Session, start: date, end: date, item_id: int | None) -> list[DailyRow]:
    actual: dict[tuple[date, int], int] = {}
    runs = select(ProductionRun).where(
        ProductionRun.work_date >= start, ProductionRun.work_date <= end,
        ProductionRun.item_id.is_not(None))
    plans = select(ProductionPlan).where(ProductionPlan.plan_date >= start, ProductionPlan.plan_date <= end)
    if item_id is not None:
        runs = runs.where(ProductionRun.item_id == item_id)
        plans = plans.where(ProductionPlan.item_id == item_id)
    for r in db.scalars(runs):
        k = (r.work_date, r.item_id)
        actual[k] = actual.get(k, 0) + r.qty
    plan_qty = {(p.plan_date, p.item_id): p.plan_qty for p in db.scalars(plans)}
    keys = sorted(set(actual) | set(plan_qty))
    items = {i.id: i for i in db.scalars(select(Item).where(Item.id.in_({k[1] for k in keys})))}
    rows = []
    for d, iid in keys:
        a, p = actual.get((d, iid), 0), plan_qty.get((d, iid))
        rows.append(DailyRow(d, iid, items[iid].code, items[iid].name, p, a, a / p if p else None))
    rows.sort(key=lambda r: (r.work_date, natural_key(r.item_code)))
    return rows

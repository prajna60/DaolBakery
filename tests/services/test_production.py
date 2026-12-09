from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from daol_mes.devices.plc_logic import (
    LogEvent, MarkUnclosed, OpenRun, PlcReading, RunTracker, UpdateRun,
)
from daol_mes.models import EventLog, Item, ProductionPlan, ProductionRun
from daol_mes.services.production import (
    apply_actions, daily_summary, end_run, is_still_running, link_unregistered, load_tracker_state,
)
from daol_mes.timeutil import now_kst


@pytest.fixture
def item_1203(db_session):
    it = Item(code="P1", name="단팥빵", item_type="product", unit="EA", plc_product_no=1203,
              pieces_per_cycle=2)
    db_session.add(it)
    db_session.commit()
    return it


def test_open_run_links_registered_item(db_session, item_1203):
    now = now_kst()
    opened = apply_actions(db_session, [OpenRun(1203, 5)], now)
    run = db_session.scalar(select(ProductionRun))
    assert run.item_id == item_1203.id and run.status == "running" and run.work_date == now.date()
    assert run.baseline_count == run.last_count == 5 and run.source == "plc"
    assert (opened[0].run_id, opened[0].last_count, opened[0].pieces_per_cycle) == (run.id, 5, 2)


def test_unregistered_product_opens_run_without_item_and_logs_warning(db_session):
    opened = apply_actions(db_session, [OpenRun(9999, 0)], now_kst())
    run = db_session.scalar(select(ProductionRun))
    assert run.item_id is None and run.plc_product_no == 9999 and opened[0].pieces_per_cycle == 1
    assert "미등록 PLC 제품번호 9999" in db_session.scalar(select(EventLog.message))


def test_update_unclosed_and_log_event(db_session, item_1203):
    now = now_kst()
    opened = apply_actions(db_session, [OpenRun(1203, 0)], now)
    rid = opened[0].run_id
    apply_actions(db_session, [UpdateRun(rid, 10, 10, 20), LogEvent("error", "읽기 실패")], now)
    run = db_session.get(ProductionRun, rid)
    assert (run.last_count, run.cycles, run.qty) == (10, 10, 20)
    ev = db_session.scalars(select(EventLog).where(EventLog.message == "읽기 실패")).one()
    assert ev.source == "plc" and ev.level == "error"
    apply_actions(db_session, [MarkUnclosed(rid)], now)
    db_session.refresh(run)
    assert run.status == "unclosed" and run.ended_at == now
    assert not is_still_running(db_session, rid)


def test_registering_item_links_unregistered_runs(db_session):
    apply_actions(db_session, [OpenRun(1203, 0)], now_kst())
    run = db_session.scalar(select(ProductionRun))
    run.cycles = 10
    it = Item(code="P1", name="단팥빵", item_type="product", unit="EA", plc_product_no=1203,
              pieces_per_cycle=3)
    db_session.add(it)
    db_session.flush()
    assert link_unregistered(db_session, it) == 1
    assert run.item_id == it.id and run.qty == 30
    assert link_unregistered(db_session, it) == 0


def test_restart_resumes_running_run_without_new_row(db_session, item_1203):
    now = now_kst()
    opened = apply_actions(db_session, [OpenRun(1203, 0)], now)
    apply_actions(db_session, [UpdateRun(opened[0].run_id, 40, 40, 40)], now)
    tracker = RunTracker(*load_tracker_state(db_session))
    assert tracker.on_reading(PlcReading(1203, 40)) == []
    assert db_session.scalar(select(func.count()).select_from(ProductionRun)) == 1


def test_load_state_closed_after_end(db_session, item_1203):
    now = now_kst()
    opened = apply_actions(db_session, [OpenRun(1203, 0)], now)
    apply_actions(db_session, [UpdateRun(opened[0].run_id, 7, 7, 14)], now)
    end_run(db_session, opened[0].run_id, None, now)
    open_, closed = load_tracker_state(db_session)
    assert open_ is None and (closed.product_no, closed.last_count) == (1203, 7)
    with pytest.raises(ValueError, match="이미 종료된 작업입니다"):
        end_run(db_session, opened[0].run_id, None, now)


def _run(db, item, d, qty, hour=9):
    started = datetime(d.year, d.month, d.day, hour, tzinfo=now_kst().tzinfo)
    r = ProductionRun(item_id=item.id, plc_product_no=1203, work_date=d, started_at=started,
                      status="done", baseline_count=0, last_count=0, cycles=qty, qty=qty, source="plc")
    db.add(r)
    return r


def test_daily_summary_sums_runs_against_plan(db_session, item_1203):
    d = date(2026, 12, 1)
    db_session.add(ProductionPlan(plan_date=d, item_id=item_1203.id, plan_qty=2000))
    _run(db_session, item_1203, d, 1200)
    _run(db_session, item_1203, d, 300)
    db_session.flush()
    (row,) = daily_summary(db_session, d, d, None)
    assert (row.actual_qty, row.plan_qty, row.rate) == (1500, 2000, 0.75)
    assert row.item_code == "P1"


def test_daily_summary_plan_without_runs_and_no_plan(db_session, item_1203):
    d = date(2026, 12, 1)
    db_session.add(ProductionPlan(plan_date=d, item_id=item_1203.id, plan_qty=100))
    _run(db_session, item_1203, d + timedelta(days=1), 50)
    db_session.flush()
    a, b = daily_summary(db_session, d, d + timedelta(days=1), item_1203.id)
    assert (a.actual_qty, a.rate) == (0, 0.0)
    assert (b.plan_qty, b.actual_qty, b.rate) == (None, 50, None)


def test_daily_summary_run_across_midnight_counts_on_start_date(db_session, item_1203):
    d = date(2026, 12, 1)
    r = _run(db_session, item_1203, d, 500, hour=23)
    r.ended_at = r.started_at + timedelta(hours=2)
    db_session.flush()
    rows = daily_summary(db_session, d, d + timedelta(days=1), None)
    assert [(x.work_date, x.actual_qty) for x in rows] == [(d, 500)]


def _plc_run(db, no, status, base, last, started_offset, ended=None):
    t = now_kst() + timedelta(minutes=started_offset)
    r = ProductionRun(plc_product_no=no, work_date=t.date(), started_at=t, ended_at=ended, status=status,
                      baseline_count=base, last_count=last, cycles=last - base, qty=last - base, source="plc")
    db.add(r)
    db.flush()
    return r


def test_restart_after_late_end_of_unclosed_run_does_not_double_count(db_session):
    now = now_kst()
    a = _plc_run(db_session, 1203, "unclosed", 0, 50, 0, ended=now)
    _plc_run(db_session, 1500, "done", 0, 30, 10, ended=now + timedelta(minutes=20))
    end_run(db_session, a.id, None, now + timedelta(minutes=60))  # A을 나중에 종료
    assert a.ended_at == now  # 실제 중단 시각 유지
    tracker = RunTracker(*load_tracker_state(db_session))
    assert tracker.on_reading(PlcReading(1500, 30)) == []
    assert db_session.scalar(select(func.count()).select_from(ProductionRun)) == 2


def test_restart_with_newer_unclosed_run_ignores_older_done(db_session):
    now = now_kst()
    _plc_run(db_session, 1203, "done", 0, 100, 0, ended=now)
    _plc_run(db_session, 1203, "unclosed", 100, 100, 10, ended=now)
    assert load_tracker_state(db_session) == (None, None)


def test_update_and_unclosed_skip_run_already_ended_by_web(db_session, item_1203):
    now = now_kst()
    rid = apply_actions(db_session, [OpenRun(1203, 0)], now)[0].run_id
    apply_actions(db_session, [UpdateRun(rid, 5, 5, 10)], now)
    end_run(db_session, rid, None, now)  # 웹에서 작업 종료
    apply_actions(db_session, [UpdateRun(rid, 9, 9, 18), MarkUnclosed(rid)], now)
    run = db_session.get(ProductionRun, rid)
    assert (run.status, run.last_count, run.cycles, run.qty) == ("done", 5, 5, 10)


def test_update_and_unclosed_on_missing_run_are_skipped(db_session):
    apply_actions(db_session, [UpdateRun(999, 1, 1, 1), MarkUnclosed(998)], now_kst())
    msgs = [m for m in db_session.scalars(select(EventLog.message))]
    assert any("999" in m for m in msgs) and any("998" in m for m in msgs)


def test_update_uses_db_pieces_per_cycle_after_link(db_session):
    now = now_kst()
    (o,) = apply_actions(db_session, [OpenRun(1203, 0)], now)
    apply_actions(db_session, [UpdateRun(o.run_id, 10, 10, 10)], now)
    it = Item(code="P1", name="단팥빵", item_type="product", unit="EA", plc_product_no=1203,
              pieces_per_cycle=2)
    db_session.add(it)
    db_session.flush()
    link_unregistered(db_session, it)
    apply_actions(db_session, [UpdateRun(o.run_id, 12, 12, 12)], now)
    assert db_session.get(ProductionRun, o.run_id).qty == 24

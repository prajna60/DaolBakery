from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError

from daol_mes.labels import label
from daol_mes.models import Item, ProductionPlan, ProductionRun, User, WeighSession
from daol_mes.timeutil import now_kst


def _run(status):
    return ProductionRun(plc_product_no=1, work_date=date(2026, 12, 9), started_at=now_kst(),
                         status=status, baseline_count=0, last_count=0, cycles=0, qty=0, source="plc")


def test_plc_product_no_unique(db_session):
    db_session.add_all([Item(code="P1", name="a", item_type="product", unit="ea", plc_product_no=1203),
                        Item(code="P2", name="b", item_type="product", unit="ea", plc_product_no=1203)])
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_only_one_running_run(db_session):
    db_session.add_all([_run("running"), _run("running")])
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_many_done_runs_allowed(db_session):
    db_session.add_all([_run("done"), _run("done"), _run("running")])
    db_session.flush()


def test_only_one_open_weigh_session(db_session):
    user = User(login_id="u", password_hash="x", name="u", role="operator")
    item = Item(code="P1", name="a", item_type="product", unit="ea")
    db_session.add_all([user, item])
    db_session.flush()
    for _ in range(2):
        db_session.add(WeighSession(item_id=item.id, production_date=date(2026, 12, 9), started_at=now_kst(),
                                    status="open", std_weight_g=50, tol_lower_g=1, tol_upper_g=1, user_id=user.id))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_plan_unique_per_day_item(db_session):
    item = Item(code="P1", name="a", item_type="product", unit="ea")
    db_session.add(item)
    db_session.flush()
    for _ in range(2):
        db_session.add(ProductionPlan(plan_date=date(2026, 12, 9), item_id=item.id, plan_qty=10))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_invalid_code_rejected(db_session):
    db_session.add(User(login_id="u", password_hash="x", name="u", role="boss"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_labels():
    assert label("run_status", "unclosed") == "미종료"
    assert label("result", "over") == "초과"
    assert label("device", "plc") == "PLC"
    assert label("result", "zzz") == "zzz"

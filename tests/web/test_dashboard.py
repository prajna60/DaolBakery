import pytest

from daol_mes.models import DeviceStatus, EventLog, Item, ProductionPlan, ProductionRun
from daol_mes.timeutil import now_kst


@pytest.fixture
def item(db_session):
    it = Item(code="P1", name="단팥빵", item_type="product", unit="EA", plc_product_no=1203)
    db_session.add(it)
    db_session.commit()
    return it


def _run(db, item, status, qty):
    now = now_kst()
    r = ProductionRun(item_id=item.id if item else None, plc_product_no=1203, work_date=now.date(),
                      started_at=now, status=status, baseline_count=0, last_count=0, cycles=qty,
                      qty=qty, source="plc")
    db.add(r)
    db.commit()
    return r


@pytest.fixture
def running_run_with_plan(db_session, item):
    db_session.add(ProductionPlan(plan_date=now_kst().date(), item_id=item.id, plan_qty=100))
    db_session.commit()
    return _run(db_session, item, "running", 62)


def test_dashboard_shows_running_run_and_rate(login_as, running_run_with_plan):
    r = login_as("operator").get("/")
    assert "단팥빵" in r.text and "62%" in r.text and "작업 종료" in r.text


def test_dashboard_without_plan(login_as, db_session, item):
    _run(db_session, item, "running", 5)
    assert "계획 없음" in login_as("operator").get("/").text


def test_dashboard_unregistered_item(login_as, db_session):
    _run(db_session, None, "running", 5)
    assert "미등록 (1203)" in login_as("operator").get("/").text


def test_dashboard_shows_unclosed_banner(login_as, db_session, item):
    _run(db_session, item, "unclosed", 5)
    r = login_as("operator").get("/")
    assert "종료되지 않은 작업이 있습니다" in r.text and "/runs?status=unclosed" in r.text


def test_dashboard_no_banner_and_device_status(login_as, db_session):
    db_session.add(DeviceStatus(device="plc", connected=True))
    db_session.add(DeviceStatus(device="scale", connected=False, last_error="포트 없음"))
    db_session.commit()
    r = login_as("operator").get("/")
    assert "종료되지 않은 작업이 있습니다" not in r.text
    assert "포트 없음" in r.text and 'data-device="plc"' in r.text


def test_dashboard_partial(login_as, running_run_with_plan):
    r = login_as("operator").get("/dashboard/run")
    assert "62%" in r.text and "<html" not in r.text


def test_events_requires_login(client):
    assert client.get("/events", follow_redirects=False).status_code == 303


def test_events_list_and_filter(login_as, db_session):
    now = now_kst()
    db_session.add_all([EventLog(at=now, source="plc", level="info", message="연결됨"),
                        EventLog(at=now, source="scale", level="error", message="끊김")])
    db_session.commit()
    c = login_as("operator")
    r = c.get("/events")
    assert "연결됨" in r.text and "끊김" in r.text
    r = c.get("/events?level=error")
    assert "끊김" in r.text and "연결됨" not in r.text


def test_run_qty_not_bound_to_raw_plc_count(login_as, db_session, item):
    import re
    r = _run(db_session, item, "running", 62)
    r.last_count = 1234
    db_session.commit()
    text = login_as("operator").get("/dashboard/run").text
    qty = re.search(r'<span class="run-qty"([^>]*)>(\d+)</span>', text)
    assert qty and qty.group(2) == "62" and "data-live" not in qty.group(1)
    assert re.search(r'PLC 카운트 <span data-live="plc.count">1234</span>', text)

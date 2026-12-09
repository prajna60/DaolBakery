from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from daol_mes.models import AuditLog, Item, ProductionRun
from daol_mes.timeutil import now_kst


@pytest.fixture
def item(db_session):
    it = Item(code="P1", name="단팥빵", item_type="product", unit="EA", plc_product_no=1203)
    db_session.add(it)
    db_session.commit()
    return it


def _mk(db, item, status, qty=10, **kw):
    now = now_kst()
    r = ProductionRun(item_id=item.id if item else None, plc_product_no=1203, work_date=now.date(),
                      started_at=now, status=status, baseline_count=0, last_count=0, cycles=qty,
                      qty=qty, source="plc", **kw)
    db.add(r)
    db.commit()
    return r


@pytest.fixture
def running_run(db_session, item):
    return _mk(db_session, item, "running")


@pytest.fixture
def done_run(db_session, item):
    return _mk(db_session, item, "done", qty=100)


def test_end_button_marks_done(login_as, db_session, running_run):
    c = login_as("operator")
    assert "작업 종료" in c.get("/runs").text
    r = c.post(f"/runs/{running_run.id}/end", follow_redirects=True)
    assert "종료했습니다" in r.text
    db_session.refresh(running_run)
    assert running_run.status == "done" and running_run.ended_at is not None
    assert "이미 종료된 작업입니다" in c.post(f"/runs/{running_run.id}/end", follow_redirects=True).text


def test_manual_create_and_audit(login_as, db_session, item):
    c = login_as("operator")
    today = now_kst().date().isoformat()
    r = c.post("/runs", data={"work_date": today, "item_id": str(item.id), "qty": "50", "memo": "수기"},
               follow_redirects=False)
    assert r.status_code == 303
    run = db_session.scalar(select(ProductionRun))
    assert run.source == "manual" and run.status == "done" and run.qty == run.cycles == 50
    assert db_session.scalar(select(AuditLog).where(AuditLog.action == "create")).row_id == run.id
    assert "정수" in c.post("/runs", data={"work_date": today, "item_id": str(item.id), "qty": "x"}).text


def test_manual_edit_sets_hand_modified_and_audit(login_as, db_session, done_run):
    c = login_as("operator")
    r = c.post(f"/runs/{done_run.id}", data={"item_id": str(done_run.item_id), "qty": "999", "memo": ""},
               follow_redirects=False)
    assert r.status_code == 303
    db_session.refresh(done_run)
    assert done_run.qty == 999 and done_run.hand_modified is True
    log = db_session.scalar(select(AuditLog).where(AuditLog.action == "update"))
    assert log.before["qty"] == 100 and log.after["qty"] == 999


def test_delete_writes_audit(login_as, db_session, done_run):
    c = login_as("operator")
    c.post(f"/runs/{done_run.id}/delete")
    assert db_session.scalar(select(ProductionRun)) is None
    assert db_session.scalar(select(AuditLog).where(AuditLog.action == "delete")).before["qty"] == 100


def test_unregistered_label_status_badge_and_filter(login_as, db_session, item):
    c = login_as("operator")
    _mk(db_session, None, "unclosed")
    t = c.get("/runs").text
    assert "미등록 (1203)" in t and "미종료" in t
    assert "미등록" not in c.get("/runs?status=done").text


def test_item_save_links_unregistered_runs(login_as, db_session):
    c = login_as("admin")
    _mk(db_session, None, "done", qty=10)
    r = c.post("/items", data={"code": "P9", "name": "신제품", "item_type": "product", "unit": "EA",
                               "plc_product_no": "1203", "pieces_per_cycle": "4"}, follow_redirects=True)
    assert "미등록 작업 1건을 연결했습니다" in r.text
    run = db_session.scalar(select(ProductionRun))
    db_session.refresh(run)
    assert run.item_id is not None and run.qty == 40


def test_runs_xlsx_has_two_sheets(login_as, db_session, done_run):
    c = login_as("operator")
    r = c.get("/runs.xlsx")
    assert "%EC%83%9D%EC%82%B0%EC%8B%A4%EC%A0%81_" in r.headers["content-disposition"]
    wb = load_workbook(BytesIO(r.content))
    assert wb.sheetnames == ["작업별 실적", "일자별 합계"]
    assert [x.value for x in wb["작업별 실적"][1]][:3] == ["작업일자", "제품코드", "제품명"]
    assert wb["작업별 실적"]["I2"].value == 100 and wb["작업별 실적"]["C2"].value == "단팥빵"
    assert [x.value for x in wb["일자별 합계"][1]][-1] == "달성률(%)"
    assert wb["일자별 합계"]["E2"].value == 100


def test_runs_requires_login(client):
    assert client.get("/runs", follow_redirects=False).status_code == 303


def test_running_run_cannot_be_edited_or_deleted(login_as, db_session, running_run):
    c = login_as("operator")
    r = c.post(f"/runs/{running_run.id}", data={"item_id": str(running_run.item_id), "qty": "5"},
               follow_redirects=True)
    assert "진행중 작업은 종료 후 수정/삭제하세요" in r.text
    assert "진행중 작업은 종료 후 수정/삭제하세요" in c.post(
        f"/runs/{running_run.id}/delete", follow_redirects=True).text
    db_session.refresh(running_run)
    assert running_run.qty == 10 and not running_run.hand_modified

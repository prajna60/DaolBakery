import pytest
from sqlalchemy import select

from daol_mes.devices.scale_logic import Sample, Suspect
from daol_mes.models import Item, WeighSample, WeighSession
from daol_mes.services import quality
from daol_mes.timeutil import now_kst


@pytest.fixture
def items(db_session):
    a = Item(code="P1", name="단팥빵", item_type="product", unit="EA", std_weight_g=32, tol_lower_g=2, tol_upper_g=2)
    b = Item(code="P2", name="식빵", item_type="product", unit="EA")
    db_session.add_all([a, b])
    db_session.commit()
    return a, b


def test_weighing_page_lists_only_items_with_std(login_as, items):
    r = login_as("operator").get("/weighing")
    assert "단팥빵" in r.text and "식빵" not in r.text and "계량 시작" in r.text


def test_start_resolve_end_flow(login_as, db_session, items):
    c = login_as("operator")
    r = c.post("/weighing/start", data={"item_id": items[0].id, "production_date": "2026-12-09"})
    assert r.status_code == 200 and "계량 종료" in r.text and 'id="live-weight"' in r.text
    s = quality.open_session(db_session)
    quality.apply_events(db_session, s, [Sample(32.0, 32.0), Sample(40.0, 72.0), Suspect(64.0, 136.0, "double")],
                         now_kst())
    db_session.commit()
    part = c.get("/weighing/samples").text
    assert "확인필요" in part and "폐기" in part and "2개로 나누기" in part
    pid = db_session.scalars(select(WeighSample).where(WeighSample.state == "pending")).one().id
    c.post(f"/weighing/samples/{pid}/resolve", data={"action": "split_two"})
    db_session.expire_all()
    assert db_session.query(WeighSample).filter_by(state="recorded").count() == 4
    r = c.post("/weighing/start", data={"item_id": items[0].id, "production_date": "2026-12-09"})
    assert "진행 중인 계량이 있습니다" in r.text
    r = c.post("/weighing/end", data={"memo": "끝"})
    assert "계량을 종료했습니다" in r.text
    db_session.expire_all()
    assert db_session.scalar(select(WeighSession)).memo == "끝"


def test_overload_warning_rendered_server_side(login_as, db_session, items):
    c = login_as("operator")
    c.post("/weighing/start", data={"item_id": items[0].id, "production_date": "2026-12-09"})
    s = quality.open_session(db_session)
    quality.apply_events(db_session, s, [Sample(32.0, 2480.0)], now_kst())
    db_session.commit()
    part = c.get("/weighing/samples").text
    assert "data-overload" in part and "계량대를 비워 주세요" not in part  # 기준(2500 g) 이하: 숨김
    quality.apply_events(db_session, s, [Sample(32.5, 2512.5)], now_kst())
    db_session.commit()
    for text in (c.get("/weighing/samples").text, c.get("/weighing").text, c.get("/").text,
                 c.get("/dashboard/weighing").text):
        assert "계량대를 비워 주세요 (누적 2512.5 g)" in text
    assert 'data-overload-limit="2500.0"' in part


def test_double_start_race_shows_message_not_500(login_as, db_session, items, monkeypatch):
    c = login_as("operator")
    c.post("/weighing/start", data={"item_id": items[0].id, "production_date": "2026-12-09"})
    real = quality.open_session
    calls = {"n": 0}

    def stale_once(db):  # 두 번째 요청이 첫 요청의 커밋 전에 검사를 통과한 상황을 흉내 낸다
        calls["n"] += 1
        return None if calls["n"] == 1 else real(db)

    monkeypatch.setattr(quality, "open_session", stale_once)
    r = c.post("/weighing/start", data={"item_id": items[0].id, "production_date": "2026-12-09"})
    assert r.status_code == 200 and "진행 중인 계량이 있습니다" in r.text
    assert calls["n"] >= 1
    db_session.expire_all()
    assert db_session.query(WeighSession).count() == 1

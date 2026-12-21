from datetime import timedelta
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import select

from daol_mes.models import Item, ProductionPlan
from daol_mes.timeutil import now_kst


def _item(db, code="P1", name="단팥빵", **kw):
    d = dict(code=code, name=name, item_type="product", unit="EA")
    d.update(kw)
    it = Item(**d)
    db.add(it)
    db.commit()
    return it


def _plan(db, item, d, qty=10, memo=None):
    p = ProductionPlan(plan_date=d, item_id=item.id, plan_qty=qty, memo=memo)
    db.add(p)
    db.commit()
    return p


def _form(item, d="2026-12-10", qty="100", **kw):
    return {"plan_date": d, "item_id": str(item.id), "plan_qty": qty, "memo": "", **kw}


def test_create_and_list(login_as, db_session):
    c = login_as("operator")
    it = _item(db_session)
    today = now_kst().date()
    r = c.post("/plans", data=_form(it, d=today.isoformat()), follow_redirects=False)
    assert r.status_code == 303
    p = db_session.scalar(select(ProductionPlan))
    assert p.plan_qty == 100 and p.plan_date == today
    assert "단팥빵" in c.get("/plans").text


def test_duplicate_rejected(login_as, db_session):
    c = login_as("operator")
    it = _item(db_session)
    c.post("/plans", data=_form(it))
    r = c.post("/plans", data=_form(it))
    assert r.status_code == 200 and "해당 일자에 이미 계획이 있습니다" in r.text
    assert len(db_session.scalars(select(ProductionPlan)).all()) == 1


def test_update_duplicate_excludes_self_and_blocks_others(login_as, db_session):
    c = login_as("operator")
    it = _item(db_session)
    a = _plan(db_session, it, now_kst().date())
    b = _plan(db_session, it, now_kst().date() + timedelta(days=1))
    r = c.post(f"/plans/{a.id}", data=_form(it, d=a.plan_date.isoformat(), qty="55"), follow_redirects=False)
    assert r.status_code == 303
    db_session.refresh(a)
    assert a.plan_qty == 55
    assert "이미 계획이 있습니다" in c.post(f"/plans/{b.id}", data=_form(it, d=a.plan_date.isoformat())).text


def test_invalid_qty_rejected(login_as, db_session):
    c = login_as("operator")
    it = _item(db_session)
    for bad in ("0", "-5"):
        assert "1 이상" in c.post("/plans", data=_form(it, qty=bad)).text
    assert "정수" in c.post("/plans", data=_form(it, qty="abc")).text
    assert "계획일자" in c.post("/plans", data=_form(it, d="")).text
    assert db_session.scalar(select(ProductionPlan)) is None


def test_item_dropdown_only_active_products_but_keeps_current(login_as, db_session):
    c = login_as("operator")
    _item(db_session, code="P1", name="단팥빵")
    _item(db_session, code="R1", name="밀가루", item_type="raw")
    _item(db_session, code="P2", name="옛빵", active=False)
    t = c.get("/plans/new").text
    assert "단팥빵" in t and "밀가루" not in t and "옛빵" not in t
    old = db_session.scalar(select(Item).where(Item.code == "P2"))
    p = _plan(db_session, old, now_kst().date())
    assert "옛빵" in c.get(f"/plans/{p.id}/edit").text
    assert c.post("/plans", data={"plan_date": "2026-12-10", "item_id": str(old.id), "plan_qty": "5"}).status_code == 200


def test_range_and_item_filter(login_as, db_session):
    c = login_as("operator")
    a, b = _item(db_session, code="A", name="식빵"), _item(db_session, code="B", name="바게트")
    today = now_kst().date()
    _plan(db_session, a, today)
    _plan(db_session, b, today + timedelta(days=30))
    t = c.get("/plans").text
    assert "<td>A</td>" in t and "<td>B</td>" not in t
    far = (today + timedelta(days=30)).isoformat()
    t = c.get(f"/plans?from={far}&to={far}").text
    assert "<td>B</td>" in t and "<td>A</td>" not in t
    t = c.get(f"/plans?from={today.isoformat()}&to={far}&item_id={a.id}").text
    assert "<td>A</td>" in t and "<td>B</td>" not in t


def test_delete(login_as, db_session):
    c = login_as("operator")
    p = _plan(db_session, _item(db_session), now_kst().date())
    assert "삭제했습니다" in c.post(f"/plans/{p.id}/delete", follow_redirects=True).text
    assert db_session.scalar(select(ProductionPlan)) is None


def test_plans_xlsx(login_as, db_session):
    c = login_as("operator")
    today = now_kst().date()
    _plan(db_session, _item(db_session), today, qty=120, memo="행사")
    r = c.get("/plans.xlsx")
    assert "%EC%9E%91%EC%97%85%EA%B3%84%ED%9A%8D_" in r.headers["content-disposition"]
    ws = load_workbook(BytesIO(r.content)).active
    assert [x.value for x in ws[1]] == ["계획일자", "제품코드", "제품명", "계획수량", "비고"]
    assert ws.max_row == 2 and ws["C2"].value == "단팥빵" and ws["D2"].value == 120 and ws["E2"].value == "행사"


def test_plans_requires_login(client):
    assert client.get("/plans", follow_redirects=False).status_code == 303


def test_new_form_shows_next_id(login_as, db_session):
    c = login_as("operator")
    assert 'id="next-id"' in c.get("/plans/new").text and 'value="1"' in c.get("/plans/new").text
    it = _item(db_session)
    _plan(db_session, it, now_kst().date()).id  # 시퀀스로 id 1
    db_session.add(ProductionPlan(id=4, plan_date=now_kst().date() + timedelta(days=1), item_id=it.id, plan_qty=1))
    db_session.commit()
    t = c.get("/plans/new").text
    assert 'id="next-id"' in t and 'value="5"' in t


def test_create_assigns_shown_id(login_as, db_session):
    c = login_as("operator")
    it = _item(db_session)
    db_session.add(ProductionPlan(id=4, plan_date=now_kst().date() - timedelta(days=3), item_id=it.id, plan_qty=1))
    db_session.commit()
    d = {"plan_date": now_kst().date().isoformat(), "item_id": str(it.id), "plan_qty": "10", "memo": ""}
    assert c.post("/plans", data=d, follow_redirects=False).status_code == 303
    assert db_session.scalar(select(ProductionPlan.id).where(ProductionPlan.plan_qty == 10)) == 5

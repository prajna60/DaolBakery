from io import BytesIO
from datetime import date

from openpyxl import load_workbook
from sqlalchemy import select

from daol_mes.models import Item, ProductionPlan

BASE = {"code": "P001", "name": "단팥빵", "item_type": "product", "unit": "EA", "pieces_per_cycle": "12",
        "std_weight_g": "32", "tol_lower_g": "1.5", "tol_upper_g": "1.5", "plc_product_no": "3", "active": "on"}


def _mk(db, **kw):
    d = dict(code="X1", name="재료", item_type="raw", unit="kg")
    d.update(kw)
    it = Item(**d)
    db.add(it)
    db.commit()
    return it


def test_create_item_with_weight_fields(login_as, db_session):
    c = login_as("admin")
    r = c.post("/items", data=BASE, follow_redirects=False)
    assert r.status_code == 303
    it = db_session.scalar(select(Item))
    assert float(it.std_weight_g) == 32.0 and it.pieces_per_cycle == 12 and it.plc_product_no == 3
    page = c.get("/items").text
    assert "단팥빵" in page and "32.0" in page


def test_blank_numbers_become_null(login_as, db_session):
    c = login_as("admin")
    c.post("/items", data={"code": "R1", "name": "밀가루", "item_type": "raw", "unit": "kg",
                           "pieces_per_cycle": "", "std_weight_g": "", "plc_product_no": ""})
    it = db_session.scalar(select(Item))
    assert it.std_weight_g is None and it.plc_product_no is None and it.pieces_per_cycle == 1


def test_validation_errors(login_as):
    c = login_as("admin")
    r = c.post("/items", data={**BASE, "pieces_per_cycle": "0"})
    assert r.status_code == 200 and "1회당 개수는 1 이상이어야 합니다" in r.text
    r = c.post("/items", data={**BASE, "std_weight_g": "-1"})
    assert "중량은 음수일 수 없습니다" in r.text
    r = c.post("/items", data={**BASE, "name": " "})
    assert "코드와 품명" in r.text


def test_plc_product_no_duplicate_shows_error(login_as, db_session):
    c = login_as("admin")
    _mk(db_session, code="A", plc_product_no=3)
    r = c.post("/items", data=BASE)
    assert "이미 사용 중인 PLC 제품번호입니다" in r.text


def test_code_duplicate_shows_error(login_as, db_session):
    c = login_as("admin")
    _mk(db_session, code="P001")
    assert "이미 사용 중인 코드입니다" in c.post("/items", data=BASE).text


def test_update_item(login_as, db_session):
    c = login_as("admin")
    it = _mk(db_session)
    r = c.post(f"/items/{it.id}", data={**BASE, "code": "X1", "plc_product_no": ""}, follow_redirects=False)
    assert r.status_code == 303
    db_session.refresh(it)
    assert it.name == "단팥빵" and it.active is True


def test_delete_unreferenced_item_removes_row(login_as, db_session):
    c = login_as("admin")
    it = _mk(db_session)
    r = c.post(f"/items/{it.id}/delete", follow_redirects=True)
    assert "삭제했습니다" in r.text
    assert db_session.scalar(select(Item)) is None


def test_delete_referenced_item_deactivates(login_as, db_session):
    c = login_as("admin")
    it = _mk(db_session, item_type="product", unit="EA")
    db_session.add(ProductionPlan(plan_date=date(2026, 1, 1), item_id=it.id, plan_qty=10))
    db_session.commit()
    r = c.post(f"/items/{it.id}/delete", follow_redirects=True)
    assert "사용 이력이 있어 사용안함으로 변경했습니다" in r.text
    db_session.expire_all()
    assert db_session.get(Item, it.id).active is False


def test_list_filters(login_as, db_session):
    c = login_as("operator")
    _mk(db_session, code="A", name="식빵", item_type="product")
    _mk(db_session, code="B", name="버터", item_type="raw", active=False)
    t = c.get("/items?type=product").text
    assert "식빵" in t and "버터" not in t
    t = c.get("/items?active=1").text
    assert "식빵" in t and "버터" not in t
    assert "버터" in c.get("/items?q=버").text and "식빵" not in c.get("/items?q=버").text


def test_items_xlsx_download_filtered(login_as, db_session):
    c = login_as("operator")
    _mk(db_session, code="A", name="식빵", item_type="product", unit="EA")
    _mk(db_session, code="B", name="버터", item_type="raw")
    r = c.get("/items.xlsx?type=product")
    assert "spreadsheetml" in r.headers["content-type"]
    assert "UTF-8''" in r.headers["content-disposition"] and "%ED%92%88%EB%AA%A9%EC%A0%95%EB%B3%B4" in r.headers["content-disposition"]
    ws = load_workbook(BytesIO(r.content)).active
    assert ws.max_row == 2 and ws["B2"].value == "식빵" and ws["C2"].value == "제품"
    assert ws["A1"].value == "코드" and ws["I1"].value == "허용편차 하한(g)" and ws["J1"].value == "허용편차 상한(g)"
    assert ws["L1"].value == "사용" and ws["L2"].value == "사용"


def test_items_requires_login(client):
    assert client.get("/items", follow_redirects=False).status_code == 303


def test_new_form_shows_next_id(login_as, db_session):
    c = login_as("admin")
    assert 'id="next-id"' in c.get("/items/new").text and 'value="1"' in c.get("/items/new").text
    _mk(db_session, id=4, code="Z")
    t = c.get("/items/new").text
    assert 'id="next-id"' in t and 'value="5"' in t


def test_create_assigns_shown_id(login_as, db_session):
    c = login_as("admin")
    _mk(db_session, id=4, code="Z")
    assert c.post("/items", data=BASE, follow_redirects=False).status_code == 303
    assert db_session.scalar(select(Item.id).where(Item.code == "P001")) == 5


def test_new_form_prefills_plc_product_no(login_as, db_session):
    c = login_as("admin")
    _mk(db_session, id=4, code="Z", plc_product_no=99)
    t = c.get("/items/new").text
    assert 'name="plc_product_no" type="number" value="5"' in t
    it = _mk(db_session, code="E", plc_product_no=77)
    assert 'name="plc_product_no" type="number" value="77"' in c.get(f"/items/{it.id}/edit").text


def test_create_uppercases_unit_and_spec(login_as, db_session):
    c = login_as("admin")
    c.post("/items", data={**BASE, "unit": "kg", "spec": "500g box"})
    it = db_session.scalar(select(Item))
    assert it.unit == "KG" and it.spec == "500G BOX"


def test_korean_unit_unchanged(login_as, db_session):
    c = login_as("admin")
    c.post("/items", data={**BASE, "unit": "개"})
    assert db_session.scalar(select(Item)).unit == "개"


def test_update_uppercases_unit_and_spec(login_as, db_session):
    c = login_as("admin")
    it = _mk(db_session, code="U1", unit="ea")
    c.post(f"/items/{it.id}", data={**BASE, "code": "U1", "plc_product_no": "", "unit": "pack", "spec": "a1b"})
    db_session.refresh(it)
    assert it.unit == "PACK" and it.spec == "A1B"


def test_blank_plc_product_no_stays_none(login_as, db_session):
    c = login_as("admin")
    c.post("/items", data={**BASE, "plc_product_no": ""})
    assert db_session.scalar(select(Item)).plc_product_no is None


def test_prefilled_plc_collides_with_existing(login_as, db_session):
    c = login_as("admin")
    _mk(db_session, code="A", plc_product_no=1)
    r = c.post("/items", data={**BASE, "plc_product_no": "1"})
    assert "이미 사용 중인 PLC 제품번호" in r.text


def test_new_form_prefills_code_with_next_id(login_as, db_session):
    c = login_as("admin")
    assert 'name="code" value="1"' in c.get("/items/new").text
    _mk(db_session, id=4, code="Z")
    assert 'name="code" value="5"' in c.get("/items/new").text
    it = _mk(db_session, code="E")
    assert 'name="code" value="E"' in c.get(f"/items/{it.id}/edit").text


def test_prefilled_code_can_be_saved_as_is(login_as, db_session):
    c = login_as("admin")
    _mk(db_session, id=4, code="Z")
    r = c.post("/items", data={**BASE, "code": "5", "plc_product_no": "5"}, follow_redirects=False)
    assert r.status_code == 303
    it = db_session.scalar(select(Item).where(Item.code == "5"))
    assert it.id == 5 and it.plc_product_no == 5

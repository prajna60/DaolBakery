from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import select

from daol_mes.models import Item, Partner

BASE = {"code": "S001", "name": "대한제분", "partner_type": "purchase", "biz_no": "123-45-67890",
        "ceo": "김대표", "phone": "02-111-2222", "address": "서울", "contact": "이담당", "memo": "메모",
        "contact_phone": "010-1234-5678", "contact_email": "a@b.co", "active": "on"}


def _mk(db, **kw):
    d = dict(code="S1", name="거래처", partner_type="purchase")
    d.update(kw)
    p = Partner(**d)
    db.add(p)
    db.commit()
    return p


def test_create_and_list(login_as, db_session):
    c = login_as("operator")
    r = c.post("/partners", data=BASE, follow_redirects=False)
    assert r.status_code == 303
    p = db_session.scalar(select(Partner))
    assert p.name == "대한제분" and p.partner_type == "purchase" and p.active is True
    assert "대한제분" in c.get("/partners").text


def test_contact_fields_saved_and_listed(login_as, db_session):
    c = login_as("operator")
    assert c.post("/partners", data=BASE, follow_redirects=False).status_code == 303
    p = db_session.scalar(select(Partner))
    assert p.contact_phone == "010-1234-5678" and p.contact_email == "a@b.co"
    t = c.get("/partners").text
    assert "010-1234-5678" in t and "a@b.co" in t


def test_contact_email_format(login_as, db_session):
    c = login_as("operator")
    r = c.post("/partners", data={**BASE, "contact_email": "not-an-email"})
    assert "담당자 이메일 형식이 올바르지 않습니다" in r.text
    assert db_session.scalar(select(Partner)) is None
    c.post("/partners", data={**BASE, "contact_email": "", "contact_phone": ""})
    p = db_session.scalar(select(Partner))
    assert p.contact_email is None and p.contact_phone is None


def test_validation_and_duplicate_code(login_as, db_session):
    c = login_as("operator")
    assert "코드와 거래처명" in c.post("/partners", data={**BASE, "name": " "}).text
    assert "구분을 선택" in c.post("/partners", data={**BASE, "partner_type": "x"}).text
    _mk(db_session, code="S001")
    assert "이미 사용 중인 코드입니다" in c.post("/partners", data=BASE).text


def test_update(login_as, db_session):
    c = login_as("operator")
    p = _mk(db_session)
    r = c.post(f"/partners/{p.id}", data={**BASE, "code": "S1", "active": ""}, follow_redirects=False)
    assert r.status_code == 303
    db_session.refresh(p)
    assert p.name == "대한제분" and p.active is False
    assert c.get(f"/partners/{p.id}/edit").status_code == 200
    assert c.get("/partners/9999/edit").status_code == 404


def test_filters(login_as, db_session):
    c = login_as("operator")
    _mk(db_session, code="A", name="대한제분", partner_type="purchase")
    _mk(db_session, code="B", name="행복마트", partner_type="sales")
    t = c.get("/partners?q=제분").text
    assert "대한제분" in t and "행복마트" not in t
    t = c.get("/partners?partner_type=sales").text
    assert "행복마트" in t and "대한제분" not in t


def test_delete_unreferenced(login_as, db_session):
    c = login_as("operator")
    p = _mk(db_session)
    assert "삭제했습니다" in c.post(f"/partners/{p.id}/delete", follow_redirects=True).text
    assert db_session.scalar(select(Partner)) is None


def test_delete_referenced_deactivates(login_as, db_session):
    c = login_as("operator")
    p = _mk(db_session)
    db_session.add(Item(code="R1", name="밀가루", item_type="raw", unit="kg", supplier_id=p.id))
    db_session.commit()
    r = c.post(f"/partners/{p.id}/delete", follow_redirects=True)
    assert "사용 이력이 있어 사용안함으로 변경했습니다" in r.text
    db_session.expire_all()
    assert db_session.get(Partner, p.id).active is False


def test_partners_xlsx(login_as, db_session):
    c = login_as("operator")
    _mk(db_session, code="A", name="대한제분", partner_type="both",
        contact_phone="010-9999-0000", contact_email="x@y.kr")
    _mk(db_session, code="B", name="행복마트", partner_type="sales")
    r = c.get("/partners.xlsx?partner_type=both")
    assert "spreadsheetml" in r.headers["content-type"]
    assert "%EA%B1%B0%EB%9E%98%EC%B2%98_" in r.headers["content-disposition"]
    ws = load_workbook(BytesIO(r.content)).active
    assert [x.value for x in ws[1]] == ["코드", "거래처명", "구분", "사업자번호", "대표자", "전화", "주소",
                                         "담당자", "담당자전화", "담당자이메일", "비고", "사용"]
    assert ws.max_row == 2 and ws["B2"].value == "대한제분" and ws["C2"].value == "겸용" and ws["L2"].value == "사용"
    assert ws["I2"].value == "010-9999-0000" and ws["J2"].value == "x@y.kr"


def test_partners_requires_login(client):
    assert client.get("/partners", follow_redirects=False).status_code == 303


def test_new_form_shows_next_id(login_as, db_session):
    c = login_as("operator")
    assert 'id="next-id"' in c.get("/partners/new").text and 'value="1"' in c.get("/partners/new").text
    _mk(db_session, id=4, code="Z")
    t = c.get("/partners/new").text
    assert 'id="next-id"' in t and 'value="5"' in t


def test_create_assigns_shown_id(login_as, db_session):
    c = login_as("operator")
    _mk(db_session, id=4, code="Z")
    assert c.post("/partners", data=BASE, follow_redirects=False).status_code == 303
    assert db_session.scalar(select(Partner.id).where(Partner.code == "S001")) == 5

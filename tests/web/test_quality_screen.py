from io import BytesIO

import pytest
from openpyxl import load_workbook

from daol_mes.devices.scale_logic import Sample
from daol_mes.models import Item, User
from daol_mes.services import quality
from daol_mes.timeutil import now_kst


@pytest.fixture
def data(db_session):
    it = Item(code="P1", name="단팥빵", item_type="product", unit="EA", std_weight_g=32, tol_lower_g=2, tol_upper_g=2)
    u = User(login_id="w", password_hash="x", name="w", role="operator", active=True)
    db_session.add_all([it, u])
    db_session.flush()
    now = now_kst()
    s = quality.start_session(db_session, it.id, now.date(), u.id, now)
    quality.apply_events(db_session, s, [Sample(32.0, 32.0), Sample(40.0, 72.0)], now)
    db_session.commit()
    return it, s


def test_quality_xlsx_sheets(login_as, data):
    r = login_as("operator").get("/quality.xlsx")
    assert r.status_code == 200
    wb = load_workbook(BytesIO(r.content))
    assert wb.sheetnames == ["품질 요약", "측정 이력"]
    assert [c.value for c in wb["품질 요약"][1]][:3] == ["제품코드", "제품명", "측정수"]
    assert wb["품질 요약"].max_row == 2 and wb["측정 이력"].max_row == 3


def test_quality_page_hint_chart_and_detail(login_as, data):
    it, s = data
    c = login_as("operator")
    r = c.get("/quality")
    assert "제품을 선택하면 추이 그래프가 표시됩니다" in r.text and f"/quality/sessions/{s.id}" in r.text
    r = c.get(f"/quality?item_id={it.id}")
    assert 'id="trend-data"' in r.text and "trend-chart" in r.text
    r = c.get(f"/quality/sessions/{s.id}")
    assert r.status_code == 200 and "폐기" in r.text
    assert c.get("/quality/sessions/9999").status_code == 404

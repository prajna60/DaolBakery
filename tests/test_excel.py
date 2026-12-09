from io import BytesIO
from urllib.parse import quote

from openpyxl import load_workbook

from daol_mes.excel import Sheet, to_xlsx, xlsx_response
from daol_mes.models import AuditLog
from daol_mes.services import audit


def test_xlsx_empty_rows_has_header_only():
    wb = load_workbook(BytesIO(to_xlsx([Sheet("품목", ["코드", "품명"], [])])))
    ws = wb["품목"]
    assert [c.value for c in ws[1]] == ["코드", "품명"] and ws.max_row == 1
    assert ws["A1"].font.bold and ws.freeze_panes == "A2"


def test_xlsx_korean_and_symbols_roundtrip():
    data = to_xlsx([Sheet("s", ["a"], [["단팥/크림 & '특'"]])])
    assert load_workbook(BytesIO(data))["s"]["A2"].value == "단팥/크림 & '특'"


def test_xlsx_column_width_capped_at_50():
    ws = load_workbook(BytesIO(to_xlsx([Sheet("s", ["a"], [["x" * 200]])])))["s"]
    assert ws.column_dimensions["A"].width <= 50


def test_xlsx_response_korean_filename():
    r = xlsx_response(b"abc", "기준정보_20260101.xlsx")
    assert r.headers["content-disposition"] == "attachment; filename*=UTF-8''" + quote("기준정보_20260101.xlsx")
    assert "spreadsheetml" in r.media_type


def test_audit_record_writes_row(db_session):
    audit.record(db_session, None, "items", 5, "update", {"a": 1}, {"a": 2})
    db_session.commit()
    row = db_session.query(AuditLog).one()
    assert (row.table_name, row.row_id, row.action, row.before, row.after, row.user_id) == (
        "items", 5, "update", {"a": 1}, {"a": 2}, None)
    assert row.at is not None


def test_xlsx_formula_like_string_is_literal_text():
    ws = load_workbook(BytesIO(to_xlsx([Sheet("s", ["a"], [["=1+1"]])])))["s"]
    assert ws["A2"].value == "=1+1" and ws["A2"].data_type == "s"


def test_xlsx_control_chars_stripped():
    ws = load_workbook(BytesIO(to_xlsx([Sheet("s", ["a"], [["ab\x07c"]])])))["s"]
    assert ws["A2"].value == "abc"

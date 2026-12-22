import re
from pathlib import Path

CSS = (Path(__file__).resolve().parents[2] / "src" / "daol_mes" / "web" / "static" / "app.css").read_text(
    encoding="utf-8")


def _rules():
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS):
        yield [s.strip() for s in sel.split(",")], body


def _body_for(selector: str) -> str:
    return " ".join(b for sels, b in _rules() if selector in sels)


def test_form_controls_and_buttons_are_14px():
    for sel in ("input:not([type=checkbox])", "select", "textarea", "button", ".btn"):
        assert re.search(r"font-size:\s*14px", _body_for(sel)), sel


def test_table_and_content_text_is_16px():
    assert re.search(r"font-size:\s*16px", _body_for("table"))
    assert re.search(r"font-size:\s*16px", _body_for(".content"))


def test_side_menu_items_are_18px_bold():
    body = _body_for(".side a")
    assert re.search(r"font-size:\s*18px", body) and re.search(r"font-weight:\s*bold", body)


def test_side_brand_is_20px_bold():
    body = _body_for(".side .brand")
    assert re.search(r"font-size:\s*20px", body) and re.search(r"font-weight:\s*bold", body)


def test_zebra_rows():
    assert "background" in _body_for("tbody tr:nth-child(even)")
    assert "background" in _body_for("tbody tr:nth-child(odd)")


def test_buttons_have_depth_and_pressed_effect():
    assert "box-shadow" in _body_for(".btn")
    active = _body_for(".btn:active")
    assert "transform" in active and "box-shadow" in active


def test_pager_styles_exist():
    assert _body_for(".pager") and _body_for(".pager .current")


def test_pager_wraps_when_many_pages():
    assert re.search(r"flex-wrap:\s*wrap", _body_for(".pager"))


def test_header_title_is_22px_bold_white():
    body = _body_for(".app-title")
    assert re.search(r"font-size:\s*22px", body) and re.search(r"font-weight:\s*bold", body)
    assert re.search(r"color:\s*#fff\b", body)


def _px(body: str, prop: str) -> list[int]:
    m = re.search(prop + r":\s*([^;]+);", body)
    return [int(x) for x in re.findall(r"(\d+)px", m.group(1))] if m else []


def test_table_rows_are_compact_for_20_rows_on_1080p():
    cell = _body_for("th") + " " + _body_for("td")  # th, td 규칙(같은 선택자 목록)
    assert _px(cell, "padding")[0] <= 3  # 세로 여백
    assert _px(_body_for("table .btn"), "height")[0] <= 24  # 표 안 버튼 높이
    assert re.search(r"line-height:\s*1\.[0-3]", _body_for("table"))


def test_login_images_share_one_width():
    body = _body_for(".login-wrap img")
    assert re.search(r"(?<!-)width:\s*300px", body)
    for sel in (".login-logo", ".login-system", ".login-banner"):
        assert not re.search(r"(?<!-)width:", _body_for(sel).replace(body, "")), sel


def test_login_box_and_button_are_272px():
    assert re.search(r"max-width:\s*272px", _body_for(".login-form"))


def test_login_box_is_15_percent_shorter():
    assert re.search(r"(?<!-)height:\s*32px", _body_for(".login-row input"))
    assert re.search(r"padding:\s*5px", _body_for(".login-head"))

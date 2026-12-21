import re

import pytest

OPERATOR_MENU = ["대시보드", "작업계획", "작업실적", "품질(중량계량)", "품질(품질조회)", "품목정보", "거래처정보",
                 "이벤트로그"]
ADMIN_MENU = ["대시보드", "작업계획", "작업실적", "품질(중량계량)", "품질(품질조회)", "품목정보", "거래처정보",
              "시스템관리", "이벤트로그"]


def _menu(html: str) -> list[str]:
    nav = re.search(r'<nav class="side">(.*?)</nav>', html, re.S).group(1)
    return re.findall(r"<a [^>]*>(.*?)</a>", nav, re.S)


def test_operator_menu_order(login_as):
    assert [t.strip() for t in _menu(login_as("operator").get("/").text)] == OPERATOR_MENU


def test_admin_menu_order(login_as):
    assert [t.strip() for t in _menu(login_as("admin").get("/").text)] == ADMIN_MENU


@pytest.mark.parametrize("path,title", [
    ("/", "대시보드"), ("/plans", "작업계획"), ("/runs", "작업실적"), ("/weighing", "품질(중량계량)"),
    ("/quality", "품질(품질조회)"), ("/items", "품목정보"), ("/partners", "거래처정보"),
    ("/users", "시스템관리"), ("/events", "이벤트로그"),
    ("/runs/new", "작업실적 수동 등록"), ("/plans/new", "작업계획 등록"),
])
def test_page_heading_matches_menu(login_as, path, title):
    html = login_as("admin").get(path).text
    assert f"<h1>{title}</h1>" in html

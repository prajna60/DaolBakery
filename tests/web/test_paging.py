from starlette.requests import Request

from daol_mes.web.paging import PAGE_SIZE, make_page_url, paginate


def test_paginate_basic():
    p = paginate(list(range(40)), 1)
    assert PAGE_SIZE == 15 and len(p.rows) == 15 and p.pages == 3 and p.total == 40
    assert not p.show_numbers and not p.has_prev and p.has_next
    last = paginate(list(range(40)), 3)
    assert last.rows == list(range(30, 40)) and last.has_prev and not last.has_next


def test_show_numbers_only_over_3_pages():
    assert paginate(list(range(46)), 1).show_numbers
    assert not paginate(list(range(45)), 1).show_numbers


def test_bad_page_values_are_clamped():
    rows = list(range(40))
    for bad in ("abc", "0", "-3", "", None):
        assert paginate(rows, bad).page == 1
    assert paginate(rows, 999).page == 3 and paginate(rows, "999").page == 3


def test_empty_list_is_one_page():
    p = paginate([], 5)
    assert p.pages == 1 and p.page == 1 and p.rows == [] and not p.has_prev and not p.has_next


def _req(query: str) -> Request:
    return Request({"type": "http", "method": "GET", "path": "/items", "query_string": query.encode(),
                    "headers": [], "scheme": "http", "server": ("t", 80)})


def test_page_url_keeps_filters_and_encodes():
    url = make_page_url(_req("q=%ED%95%9C%EA%B8%80%26x&type=raw"))
    out = url(2)
    assert out.startswith("/items?") and "page=2" in out and "type=raw" in out
    assert "q=%ED%95%9C%EA%B8%80%26x" in out  # 한글·& 가 깨지지 않는다


def test_page_url_overrides_existing_page():
    out = make_page_url(_req("page=5&q=a"))(1)
    assert out.count("page=") == 1 and "page=1" in out and "q=a" in out

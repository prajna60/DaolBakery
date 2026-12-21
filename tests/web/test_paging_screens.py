import re
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook

from daol_mes.models import (EventLog, Item, Partner, ProductionPlan, ProductionRun, WeighSample,
                             WeighSession)
from daol_mes.timeutil import now_kst
from daol_mes.web.paging import PAGE_SIZE

N = PAGE_SIZE + 1  # 한 쪽을 넘기는 최소 개수


def _items(db, n=N, **kw):
    objs = [Item(code=f"I{i:02d}", name=f"품목{i:02d}", item_type="product", unit="EA", **kw)
            for i in range(1, n + 1)]
    db.add_all(objs)
    db.commit()
    return objs


def _split(c, url, first_token, last_token):
    """1페이지엔 first 만, 2페이지엔 last 만 보인다."""
    p1, p2 = c.get(url).text, c.get(url + ("&" if "?" in url else "?") + "page=2").text
    assert first_token in p1 and last_token not in p1
    assert last_token in p2 and first_token not in p2
    return p1


def test_items_list_pages(login_as, db_session):
    c = login_as("admin")
    _items(db_session)
    p1 = _split(c, "/items", "품목01", f"품목{N:02d}")
    assert "page=2" in p1 and "다음" in p1 and "이전" in p1


def test_partners_pages_keep_filter(login_as, db_session):
    c = login_as("operator")
    db_session.add_all([Partner(code=f"S{i:02d}", name=f"가나다{i:02d}", partner_type="purchase")
                        for i in range(1, N + 1)] + [Partner(code="X", name="라마바", partner_type="sales")])
    db_session.commit()
    p1 = _split(c, "/partners?q=가나다&partner_type=purchase", "가나다01", f"가나다{N:02d}")
    assert "q=%EA%B0%80%EB%82%98%EB%8B%A4" in p1 and "partner_type=purchase" in p1
    assert "라마바" not in p1


def test_pager_numbers_only_over_3_pages(login_as, db_session):
    c = login_as("admin")
    _items(db_session, PAGE_SIZE * 3 + 1)
    assert 'href="/items?page=4"' in c.get("/items").text
    db_session.query(Item).filter(Item.code > f"I{PAGE_SIZE * 2 + 1:02d}").delete()
    db_session.commit()
    t = c.get("/items").text
    assert "page=2" in t and 'href="/items?page=3"' not in t  # 이전/다음만 있고 번호 링크 없음


def test_bad_page_values_clamped(login_as, db_session):
    c = login_as("admin")
    _items(db_session)
    for bad in ("0", "999", "abc", "-1"):
        assert c.get(f"/items?page={bad}").status_code == 200
    assert f"품목{N:02d}" in c.get("/items?page=999").text and "품목01" in c.get("/items?page=0").text


def test_empty_list_has_no_pager(login_as):
    c = login_as("admin")
    t = c.get("/items").text
    assert "등록된" in t or "없습니다" in t or "<td" not in t
    assert 'class="pager"' not in t


def test_plans_pages(login_as, db_session):
    c = login_as("operator")
    today = now_kst().date()
    for i, it in enumerate(_items(db_session), 1):
        db_session.add(ProductionPlan(plan_date=today, item_id=it.id, plan_qty=1, memo=f"PM{i:02d}"))
    db_session.commit()
    _split(c, "/plans", "PM01", f"PM{N:02d}")


def _runs(db, n=N):
    it = _items(db, 1)[0]
    base = now_kst() - timedelta(hours=5)
    for i in range(1, n + 1):  # i 가 클수록 최근 → 1페이지(최신순)에는 큰 번호가 보인다
        db.add(ProductionRun(item_id=it.id, plc_product_no=1, work_date=now_kst().date(),
                             started_at=base + timedelta(minutes=i), ended_at=base + timedelta(minutes=i, seconds=30),
                             status="done", baseline_count=0, last_count=1, cycles=1, qty=1, source="manual",
                             memo=f"RM{i:02d}"))
    db.commit()


def test_runs_list_pages(login_as, db_session):
    c = login_as("operator")
    _runs(db_session)
    _split(c, "/runs", f"RM{N:02d}", "RM01")


def test_runs_summary_tab_pages(login_as, db_session):
    c = login_as("operator")
    today = now_kst().date()
    for i, it in enumerate(_items(db_session), 1):
        db_session.add(ProductionRun(item_id=it.id, plc_product_no=i, work_date=today,
                                     started_at=now_kst(), status="done", baseline_count=0, last_count=1,
                                     cycles=1, qty=1, source="manual"))
    db_session.commit()
    _split(c, "/runs?tab=summary", ">I01<", f">I{N:02d}<")


def _sessions(db, make_user, n=N):
    it = _items(db, 1)[0]
    u = make_user("w1")
    ids = []
    for i in range(n):
        s = WeighSession(item_id=it.id, production_date=now_kst().date(), started_at=now_kst(),
                         ended_at=now_kst(), status="closed", std_weight_g=Decimal("100"),
                         tol_lower_g=Decimal("1"), tol_upper_g=Decimal("1"), user_id=u.id)
        db.add(s)
        db.flush()
        ids.append(s.id)
    db.commit()
    return ids


def test_quality_sessions_pages(login_as, db_session, make_user):
    c = login_as("operator")
    ids = _sessions(db_session, make_user)  # 최신(id 큰 것) 순
    p1 = c.get("/quality").text
    assert f'/quality/sessions/{ids[-1]}"' in p1 and f'/quality/sessions/{ids[0]}"' not in p1
    p2 = c.get("/quality?page=2").text
    assert f'/quality/sessions/{ids[0]}"' in p2 and f'/quality/sessions/{ids[-1]}"' not in p2


def test_quality_session_samples_pages(login_as, db_session, make_user):
    c = login_as("operator")
    sid = _sessions(db_session, make_user, 1)[0]
    for i in range(1, N + 1):
        db_session.add(WeighSample(session_id=sid, seq=i, measured_at=now_kst(), cumulative_g=Decimal(100 + i),
                                   weight_g=Decimal(100 + i), result="pass"))
    db_session.commit()
    _split(c, f"/quality/sessions/{sid}", "101.0", f"{100 + N}.0")


def test_users_pages(login_as, make_user):
    c = login_as("admin")
    for i in range(1, N + 1):
        make_user(f"u{i:02d}")
    _split(c, "/users", "u01", f"u{N:02d}")


def test_events_pages(login_as, db_session):
    c = login_as("operator")
    base = now_kst()
    db_session.add_all([EventLog(at=base + timedelta(seconds=i), source="web", level="info", message=f"EV{i:02d}")
                        for i in range(1, N + 1)])
    db_session.commit()
    _split(c, "/events", f"EV{N:02d}", "EV01")  # 최신순


def test_excel_not_paginated(login_as, db_session):
    c = login_as("admin")
    _items(db_session)
    ws = load_workbook(BytesIO(c.get("/items.xlsx").content)).active
    assert ws.max_row == N + 1


def _first_col(html: str) -> list[str]:
    return re.findall(r"<tr>\s*<td>([^<]*)</td>", html)


def test_items_sorted_naturally_by_code(login_as, db_session):
    c = login_as("admin")
    db_session.add_all([Item(code=str(i), name=f"n{i}", item_type="product", unit="EA") for i in range(1, 26)])
    db_session.commit()
    assert _first_col(c.get("/items").text) == [str(i) for i in range(1, 21)]
    assert _first_col(c.get("/items?page=2").text) == [str(i) for i in range(21, 26)]


def test_partners_sorted_naturally_by_code(login_as, db_session):
    c = login_as("operator")
    db_session.add_all([Partner(code=str(i), name=f"p{i}", partner_type="purchase") for i in range(1, 26)])
    db_session.commit()
    assert _first_col(c.get("/partners").text) == [str(i) for i in range(1, 21)]


def test_plans_sorted_naturally_by_item_code_within_date(login_as, db_session):
    c = login_as("operator")
    today = now_kst().date()
    for code in ("10", "2", "9", "1"):
        it = Item(code=code, name=f"n{code}", item_type="product", unit="EA")
        db_session.add(it)
        db_session.flush()
        db_session.add(ProductionPlan(plan_date=today, item_id=it.id, plan_qty=1))
    db_session.commit()
    t = c.get("/plans").text
    assert [t.index(f">n{x}<") for x in ("1", "2", "9", "10")] == sorted(t.index(f">n{x}<") for x in ("1", "2", "9", "10"))

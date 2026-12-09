import pytest
from sqlalchemy import select

from daol_mes.devices.scale_logic import OverloadWarning, Removed, Sample, Suspect
from daol_mes.models import Item, User, WeighSample
from daol_mes.services.quality import (
    apply_events, daily_trend, end_session, last_cumulative_g, open_session, resolve_pending, start_session,
    stats,
)
from daol_mes.timeutil import now_kst

NOW = now_kst()
TODAY = NOW.date()


@pytest.fixture
def user(db_session):
    u = User(login_id="u", password_hash="x", name="u", role="operator", active=True)
    db_session.add(u)
    db_session.flush()
    return u


@pytest.fixture
def item_32g(db_session):
    it = Item(code="P1", name="단팥빵", item_type="product", unit="EA",
              std_weight_g=32, tol_lower_g=2, tol_upper_g=2)
    db_session.add(it)
    db_session.flush()
    return it


@pytest.fixture
def item_without_std(db_session):
    it = Item(code="P2", name="식빵", item_type="product", unit="EA")
    db_session.add(it)
    db_session.flush()
    return it


def _rows(db):
    return db.scalars(select(WeighSample).order_by(WeighSample.seq)).all()


def test_start_requires_std_weight(db_session, item_without_std, user):
    with pytest.raises(ValueError, match="표준중량이 등록되지 않은 제품입니다"):
        start_session(db_session, item_without_std.id, TODAY, user.id, NOW)


def test_cannot_start_two_sessions(db_session, item_32g, user):
    start_session(db_session, item_32g.id, TODAY, user.id, NOW)
    with pytest.raises(ValueError, match="진행 중인 계량이 있습니다"):
        start_session(db_session, item_32g.id, TODAY, user.id, NOW)


def test_end_session(db_session, item_32g, user):
    s = start_session(db_session, item_32g.id, TODAY, user.id, NOW)
    end_session(db_session, s.id, " 메모 ", NOW)
    assert (s.status, s.memo) == ("closed", "메모") and open_session(db_session) is None
    with pytest.raises(ValueError, match="진행 중인 계량이 아닙니다"):
        end_session(db_session, s.id, None, NOW)


def test_samples_judged_and_out_of_range_discarded(db_session, item_32g, user):
    s = start_session(db_session, item_32g.id, TODAY, user.id, NOW)
    apply_events(db_session, s, [Sample(32.1, 32.1), Sample(35.0, 67.1), Removed(0.0),
                                 OverloadWarning(900.0)], NOW)
    rows = _rows(db_session)
    assert [(r.seq, r.result, r.discarded) for r in rows] == [(1, "pass", False), (2, "over", True)]
    apply_events(db_session, s, [Sample(29.0, 29.0)], NOW)
    assert _rows(db_session)[-1].seq == 3 and _rows(db_session)[-1].result == "under"


def test_snapshot_kept_after_item_std_changes(db_session, item_32g, user):
    s = start_session(db_session, item_32g.id, TODAY, user.id, NOW)
    item_32g.std_weight_g = 50
    db_session.flush()
    apply_events(db_session, s, [Sample(33.0, 33.0)], NOW)
    assert float(s.std_weight_g) == 32 and _rows(db_session)[0].result == "pass"


def test_suspect_is_pending(db_session, item_32g, user):
    s = start_session(db_session, item_32g.id, TODAY, user.id, NOW)
    apply_events(db_session, s, [Suspect(64.2, 64.2, "double")], NOW)
    r = _rows(db_session)[0]
    assert (r.state, r.result, r.discarded, r.flag) == ("pending", None, False, "double")


def _pending(db, item, user, w=64.2):
    s = start_session(db, item.id, TODAY, user.id, NOW)
    apply_events(db, s, [Suspect(w, w, "double"), Sample(32.0, 96.2)], NOW)
    return s


def test_resolve_split_two(db_session, item_32g, user):
    _pending(db_session, item_32g, user)
    resolve_pending(db_session, _rows(db_session)[0].id, "split_two")
    rows = _rows(db_session)
    assert [r.seq for r in rows] == [1, 2, 3]
    assert [float(r.weight_g) for r in rows] == [32.1, 32.1, 32.0]
    assert [(r.state, r.result, r.flag) for r in rows[:2]] == [("recorded", "pass", "double")] * 2


def test_resolve_ignore_as_one_and_guard(db_session, item_32g, user):
    _pending(db_session, item_32g, user)
    pid = _rows(db_session)[0].id
    resolve_pending(db_session, pid, "as_one")
    r = _rows(db_session)[0]
    assert (r.state, r.result, r.discarded) == ("recorded", "over", True)
    with pytest.raises(ValueError, match="확인 대상이 아닙니다"):
        resolve_pending(db_session, pid, "ignore")
    s = open_session(db_session)
    apply_events(db_session, s, [Suspect(10.0, 10.0, "abnormal")], NOW)
    p2 = _rows(db_session)[-1]
    resolve_pending(db_session, p2.id, "ignore")
    assert p2.state == "ignored"


def test_stats_excludes_pending_and_ignored(db_session, item_32g, user):
    s = start_session(db_session, item_32g.id, TODAY, user.id, NOW)
    apply_events(db_session, s, [Sample(32.0, 32.0), Sample(30.0, 62.0), Sample(35.0, 97.0),
                                 Sample(28.0, 125.0), Suspect(64.0, 189.0, "double")], NOW)
    st = stats(db_session, TODAY, TODAY, None)
    assert len(st) == 1
    x = st[0]
    assert (x.n, x.under, x.over, x.defect_rate) == (4, 1, 1, 0.5)
    assert x.mean == pytest.approx(31.25) and x.stdev == pytest.approx(2.986, abs=1e-3)
    assert stats(db_session, TODAY, TODAY, item_32g.id + 99) == []
    assert daily_trend(db_session, TODAY, TODAY, item_32g.id) == [(TODAY, 31.25, 28.0, 35.0)]


def test_stats_single_sample_has_no_stdev(db_session, item_32g, user):
    s = start_session(db_session, item_32g.id, TODAY, user.id, NOW)
    apply_events(db_session, s, [Sample(32.0, 32.0)], NOW)
    assert stats(db_session, TODAY, TODAY, None)[0].stdev is None


def test_last_cumulative_g(db_session, item_32g, user):
    s = start_session(db_session, item_32g.id, TODAY, user.id, NOW)
    assert last_cumulative_g(db_session, s.id) == 0.0
    apply_events(db_session, s, [Sample(32.1, 32.1), Suspect(64.0, 96.1, "double")], NOW)
    assert last_cumulative_g(db_session, s.id) == 96.1
    pending = _rows(db_session)[-1]
    resolve_pending(db_session, pending.id, "ignore")  # 무시된 샘플은 기준에서 제외
    assert last_cumulative_g(db_session, s.id) == 32.1

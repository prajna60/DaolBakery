import pytest
from fakes import FakePlcReader, factory_from
from sqlalchemy import select

from daol_mes.collector import plc_worker
from daol_mes.collector.plc_worker import run_plc_worker
from daol_mes.config import load_settings
from daol_mes.devices.plc_reader import DeviceError
from daol_mes.models import DeviceStatus, EventLog, Item, ProductionRun, User
from daol_mes.services.production import end_run
from daol_mes.timeutil import now_kst

NOSLEEP = lambda _: None  # noqa: E731


@pytest.fixture
def plc_settings(settings):
    return settings.plc


@pytest.fixture
def item_1203(db_session):
    it = Item(code="P1", name="단팥빵", item_type="product", unit="EA", plc_product_no=1203,
              pieces_per_cycle=1)
    db_session.add(it)
    db_session.commit()
    return it


def runs(db):
    db.expire_all()
    return list(db.scalars(select(ProductionRun).order_by(ProductionRun.id)))


def test_plc_worker_opens_and_updates_run(session_factory, db_session, item_1203, stop, plc_settings):
    reader = FakePlcReader([(1203, 1), (1203, 2), (1203, 5)], stop)
    run_plc_worker(session_factory, lambda: reader, plc_settings, stop, sleep=NOSLEEP)
    (run,) = runs(db_session)
    assert run.status == "running" and run.qty == 5 and run.baseline_count == 0
    st = db_session.get(DeviceStatus, "plc")
    assert st.connected is True and st.last_seen_at is not None and reader.closed


def test_plc_worker_survives_connect_failure(session_factory, db_session, item_1203, stop, plc_settings):
    sleeps = []
    factory = factory_from([DeviceError("COM3 없음"), FakePlcReader([(1203, 1)], stop)])
    run_plc_worker(session_factory, factory, plc_settings, stop, sleep=sleeps.append)
    assert runs(db_session)[0].qty == 1
    assert 5 in sleeps
    msgs = list(db_session.scalars(select(EventLog.message).order_by(EventLog.id)))
    assert any("COM3 없음" in m for m in msgs) and "PLC 연결됨" in msgs
    st = db_session.get(DeviceStatus, "plc")
    assert st.connected is True and st.last_error is None


def test_plc_worker_read_failure_marks_disconnected_once(session_factory, db_session, item_1203, stop,
                                                         plc_settings):
    r1 = FakePlcReader([(1203, 1), DeviceError("timeout"), DeviceError("x")], stop)
    r1.stop = type("S", (), {"set": lambda self: None})()  # 첫 reader는 stop 안 함
    r2 = FakePlcReader([(1203, 2)], stop)
    r3 = DeviceError("still down")
    run_plc_worker(session_factory, factory_from([r1, r3, r2]), plc_settings, stop, sleep=NOSLEEP)
    assert r1.closed and runs(db_session)[0].qty == 2
    warns = list(db_session.scalars(select(EventLog).where(EventLog.level == "warning")))
    assert len(warns) == 1 and "timeout" in warns[0].message  # 연결됨→끊김 한 번만


def test_plc_worker_detects_web_end(session_factory, db_session, item_1203, stop, plc_settings):
    user = User(login_id="u", password_hash="x", name="u", role="operator", active=True)
    db_session.add(user)
    db_session.commit()

    def end_from_web():
        with session_factory() as db:
            end_run(db, runs(db_session)[0].id, user.id, now_kst())
            db.commit()

    reader = FakePlcReader([(1203, 1), end_from_web, (1203, 1), (1203, 3)], stop)
    run_plc_worker(session_factory, lambda: reader, plc_settings, stop, sleep=NOSLEEP)
    rs = runs(db_session)
    assert [(r.status, r.baseline_count, r.qty) for r in rs] == [("done", 0, 1), ("running", 1, 2)]


def test_plc_worker_same_count_after_web_end_opens_nothing(session_factory, db_session, item_1203, stop,
                                                           plc_settings):
    user = User(login_id="u", password_hash="x", name="u", role="operator", active=True)
    db_session.add(user)
    db_session.commit()

    def end_from_web():
        with session_factory() as db:
            end_run(db, runs(db_session)[0].id, user.id, now_kst())
            db.commit()

    reader = FakePlcReader([(1203, 1), end_from_web, (1203, 1)], stop)
    run_plc_worker(session_factory, lambda: reader, plc_settings, stop, sleep=NOSLEEP)
    assert [(r.status, r.qty) for r in runs(db_session)] == [("done", 1)]


def test_plc_worker_db_error_does_not_kill_worker(session_factory, db_session, item_1203, stop,
                                                  plc_settings, monkeypatch):
    real = plc_worker.apply_actions
    calls = {"n": 0}

    def flaky(db, actions, now):
        calls["n"] += 1
        if calls["n"] == 4:  # 세 번째 판독의 갱신
            raise RuntimeError("DB 끊김")
        return real(db, actions, now)

    monkeypatch.setattr(plc_worker, "apply_actions", flaky)
    sleeps = []
    reader = FakePlcReader([(1203, 1), (1203, 2), (1203, 5), (1203, 5)], stop)
    run_plc_worker(session_factory, lambda: reader, plc_settings, stop, sleep=sleeps.append)
    (run,) = runs(db_session)
    assert run.qty == 5 and run.last_count == 5  # 트래커를 DB에서 재구성해 다시 반영
    assert any(1 <= x <= 3 for x in sleeps)
    assert db_session.scalar(select(EventLog).where(EventLog.level == "error")) is not None


def test_plc_worker_survives_session_factory_failure(session_factory, db_session, item_1203, stop,
                                                     plc_settings):
    n = {"i": 0}

    def flaky_factory():
        n["i"] += 1
        if n["i"] == 1:
            raise RuntimeError("세션 생성 실패")
        return session_factory()

    reader = FakePlcReader([(1203, 1), (1203, 2)], stop)
    run_plc_worker(flaky_factory, lambda: reader, plc_settings, stop, sleep=NOSLEEP)
    (run,) = runs(db_session)
    assert run.qty == 2


def test_plc_worker_restart_mid_run(session_factory, db_session, item_1203, plc_settings):
    import threading
    s1 = threading.Event()
    run_plc_worker(session_factory, lambda: FakePlcReader([(1203, 1), (1203, 3)], s1), plc_settings, s1,
                   sleep=NOSLEEP)
    s2 = threading.Event()
    run_plc_worker(session_factory, lambda: FakePlcReader([(1203, 3), (1203, 4)], s2), plc_settings, s2,
                   sleep=NOSLEEP)
    (run,) = runs(db_session)
    assert run.qty == 4 and run.status == "running"

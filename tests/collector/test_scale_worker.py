import pytest
from fakes import FakeScaleReader, factory_from
from sqlalchemy import select

from daol_mes.collector import scale_worker
from daol_mes.collector.scale_worker import run_scale_worker
from daol_mes.devices.plc_reader import DeviceError
from daol_mes.models import DeviceStatus, EventLog, Item, User, WeighSample
from daol_mes.services.quality import start_session
from daol_mes.timeutil import now_kst

NOSLEEP = lambda _: None  # noqa: E731


@pytest.fixture
def item_32g(db_session):
    it = Item(code="P1", name="단팥빵", item_type="product", unit="EA",
              std_weight_g=32, tol_lower_g=2, tol_upper_g=2)
    db_session.add(it)
    db_session.commit()
    return it


@pytest.fixture
def open_weigh_session(db_session, item_32g):
    u = User(login_id="u", password_hash="x", name="u", role="operator", active=True)
    db_session.add(u)
    db_session.flush()
    s = start_session(db_session, item_32g.id, now_kst().date(), u.id, now_kst())
    db_session.commit()
    return s


def run(session_factory, settings, stop, lines, factory=None):
    reader = FakeScaleReader(lines, stop)
    run_scale_worker(session_factory, factory or (lambda: reader), settings.scale, settings.weighing,
                     stop, sleep=NOSLEEP)
    return reader


def samples(db):
    db.expire_all()
    return list(db.scalars(select(WeighSample).order_by(WeighSample.seq)))


def test_scale_worker_records_only_with_open_session(session_factory, db_session, item_32g, stop, settings):
    run(session_factory, settings, stop, ["ST,GS,+0.0321kg"])
    assert samples(db_session) == []
    assert db_session.get(DeviceStatus, "scale").connected is True


def test_scale_worker_records_stack(session_factory, db_session, open_weigh_session, stop, settings):
    run(session_factory, settings, stop,
        ["US,GS,+0.0300kg", "ST,GS,+0.0321kg", "ST,GS,+0.0645kg", "garbage", ""])
    assert [float(x.weight_g) for x in samples(db_session)] == [32.1, 32.4]


def test_scale_worker_restart_seeds_baseline_from_last_sample(session_factory, db_session, open_weigh_session,
                                                              stop, settings):
    # 수집기 재시작 전 이미 32.1 g 한 개가 기록되어 있음
    db_session.add(WeighSample(session_id=open_weigh_session.id, seq=1, measured_at=now_kst(),
                               cumulative_g=32.1, weight_g=32.1, result="pass", discarded=False,
                               flag="normal", state="recorded"))
    db_session.commit()
    run(session_factory, settings, stop, ["ST,GS,+0.0321kg", "ST,GS,+0.0645kg"])
    rows = samples(db_session)
    assert [(r.seq, float(r.weight_g), r.state) for r in rows] == [(1, 32.1, "recorded"), (2, 32.4, "recorded")]


def test_scale_worker_survives_device_error(session_factory, db_session, open_weigh_session, stop, settings):
    r1 = FakeScaleReader(["ST,GS,+0.0321kg", DeviceError("끊김"), "x"], stop)
    r1.stop = type("S", (), {"set": lambda self: None})()
    r2 = FakeScaleReader(["ST,GS,+0.0321kg"], stop)
    run(session_factory, settings, stop, [], factory_from([r1, r2]))
    assert r1.closed
    assert any("끊김" in m for m in db_session.scalars(select(EventLog.message)))
    assert r2.closed and len(samples(db_session)) == 1  # 재연결 후 같은 값은 노이즈


def test_scale_worker_db_error_drops_weigher(session_factory, db_session, open_weigh_session, stop,
                                             settings, monkeypatch):
    real = scale_worker.apply_events
    n = {"i": 0}

    def flaky(db, session, events, now):
        n["i"] += 1
        if n["i"] == 2:
            raise RuntimeError("DB 끊김")
        return real(db, session, events, now)

    monkeypatch.setattr(scale_worker, "apply_events", flaky)
    run(session_factory, settings, stop, ["ST,GS,+0.0321kg", "ST,GS,+0.0645kg", "ST,GS,+0.0970kg"])
    # 두 번째는 롤백, 세 번째는 새 weigher 가 마지막 기록(32.1)에서 시작 → 64.9 증가는 이중 의심 pending
    rows = samples(db_session)
    assert float(rows[0].weight_g) == 32.1 and len(rows) == 2
    assert rows[1].state == "pending" and rows[1].flag == "double" and float(rows[1].weight_g) == 64.9
    assert db_session.scalar(select(EventLog).where(EventLog.level == "error")) is not None


def test_scale_worker_no_data_means_disconnected_then_reconnects(session_factory, db_session, stop, settings):
    from datetime import timedelta
    t0 = now_kst()
    tick = {"n": 0}

    def fake_now():
        tick["n"] += 1
        return t0 + timedelta(seconds=tick["n"])

    reader = FakeScaleReader([None] * 8, stop)
    run_scale_worker(session_factory, lambda: reader, settings.scale, settings.weighing, stop,
                     sleep=NOSLEEP, now=fake_now)
    st = db_session.get(DeviceStatus, "scale")
    assert st.connected is False and st.last_error == "저울 응답 없음"
    stop.clear()
    reader2 = FakeScaleReader(["ST,GS,+0.0321kg"], stop)
    run_scale_worker(session_factory, lambda: reader2, settings.scale, settings.weighing, stop,
                     sleep=NOSLEEP, now=fake_now)
    db_session.expire_all()
    assert db_session.get(DeviceStatus, "scale").connected is True
    infos = list(db_session.scalars(select(EventLog.message).where(EventLog.level == "info")))
    assert "저울 연결됨" in infos
    warns = list(db_session.scalars(select(EventLog.message).where(EventLog.level == "warning")))
    assert len(warns) == 1


def test_scale_worker_bad_regex_does_not_kill(session_factory, db_session, open_weigh_session, stop,
                                              settings):
    import dataclasses
    bad = dataclasses.replace(settings.scale, line_regex=r"^(?P<state>ST|US),(?P<kind>GS)")
    reader = FakeScaleReader(["ST,GS,+0.0321kg", "ST,GS,+0.0321kg"], stop)
    run_scale_worker(session_factory, lambda: reader, bad, settings.weighing, stop, sleep=NOSLEEP)
    assert reader.closed  # 루프가 끝까지 돌았다


def test_scale_worker_notifies_device_connected_once(session_factory, db_session, stop, settings, monkeypatch):
    from daol_mes.services import notify

    sent = []
    real = notify.send

    def spy(db, channel, payload):
        sent.append((channel, payload))
        return real(db, channel, payload)

    monkeypatch.setattr(notify, "send", spy)
    run(session_factory, settings, stop, ["ST,GS,+0.0000kg", "ST,GS,+0.0000kg", "ST,GS,+0.0001kg"])
    device = [p for c, p in sent if c == "scale" and p.get("type") == "device"]
    assert device == [{"type": "device", "connected": True}]

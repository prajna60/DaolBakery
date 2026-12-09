import asyncio
import json
import os

import psycopg
import pytest
from starlette.websockets import WebSocketDisconnect

from daol_mes.web.realtime import Hub, listen_forever, to_dsn

DAOL_MES_TEST_DB_URL = os.environ.get(
    "DAOL_MES_TEST_DB_URL", "postgresql+psycopg://daol:daol@localhost:5432/daol_mes_test")


@pytest.mark.asyncio
async def test_hub_fanout():
    hub = Hub()
    a, b = hub.subscribe(), hub.subscribe()
    await hub.publish("runs", {"x": 1})
    assert await asyncio.wait_for(a.get(), 2) == {"channel": "runs", "data": {"x": 1}}
    assert await asyncio.wait_for(b.get(), 2) == {"channel": "runs", "data": {"x": 1}}
    hub.unsubscribe(a)
    await hub.publish("plc", {})
    assert a.empty() and not b.empty()


@pytest.mark.asyncio
async def test_hub_drops_oldest_on_overflow():
    hub = Hub()
    q = hub.subscribe()
    for i in range(105):
        await hub.publish("runs", {"i": i})
    assert q.qsize() == 100
    assert (await q.get())["data"]["i"] == 5


@pytest.mark.asyncio
async def test_listen_forever_relays_pg_notify(_test_engine):
    hub = Hub()
    q = hub.subscribe()
    dsn = to_dsn(DAOL_MES_TEST_DB_URL)
    task = asyncio.create_task(listen_forever(dsn, hub))
    try:
        async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
            for _ in range(20):  # 리스너가 LISTEN 하기 전에 보낸 알림은 유실되므로 재시도
                await conn.execute("SELECT pg_notify('runs', %s)", ('{"a":1}',))
                try:
                    msg = await asyncio.wait_for(q.get(), 0.25)
                    break
                except asyncio.TimeoutError:
                    continue
            else:
                pytest.fail("notify not relayed")
        assert msg == {"channel": "runs", "data": {"a": 1}}
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_to_dsn():
    assert to_dsn("postgresql+psycopg://u:p@h:5432/d") == "postgresql://u:p@h:5432/d"


def test_ws_requires_login(client):
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect("/ws"):
            pass
    assert e.value.code == 4401


def test_ws_streams_published_message(login_as, client):
    login_as("operator")
    with client.websocket_connect("/ws") as ws:
        client.portal.call(client.app.state.hub.publish, "plc", {"connected": True, "count": 3})
        assert json.loads(ws.receive_text()) == {"channel": "plc", "data": {"connected": True, "count": 3}}


@pytest.mark.asyncio
async def test_listen_forever_refuses_proactor_loop_once(monkeypatch, caplog):
    # 현재 루프를 ProactorEventLoop 로 간주하게 만든다 (Linux 에는 해당 클래스가 없음)
    monkeypatch.setattr(asyncio, "ProactorEventLoop", type(asyncio.get_running_loop()), raising=False)

    async def no_connect(*a, **kw):
        raise AssertionError("connect must not be attempted on ProactorEventLoop")

    monkeypatch.setattr(psycopg.AsyncConnection, "connect", no_connect)
    with caplog.at_level("ERROR", logger="daol_mes.web.realtime"):
        await asyncio.wait_for(listen_forever("postgresql://x/y", Hub()), 2)
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1
    assert "SelectorEventLoop" in errors[0].getMessage()
    assert "ProactorEventLoop" in errors[0].getMessage()
    assert errors[0].exc_info is None

import asyncio
import json
import logging

import psycopg

log = logging.getLogger(__name__)


def to_dsn(sqlalchemy_url: str) -> str:
    """SQLAlchemy 접속 URL을 libpq 형식으로 바꾼다."""
    return sqlalchemy_url.replace("+psycopg", "", 1)


class Hub:
    """프로세스 내 팬아웃. 구독자마다 크기 제한 큐를 가지며, 넘치면 가장 오래된 것을 버린다."""

    def __init__(self, maxsize: int = 100) -> None:
        self._maxsize = maxsize
        self._queues: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=self._maxsize)
        self._queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._queues.discard(q)

    async def publish(self, channel: str, payload: dict) -> None:
        msg = {"channel": channel, "data": payload}
        for q in list(self._queues):
            if q.full():
                q.get_nowait()
            q.put_nowait(msg)


async def listen_forever(dsn: str, hub: Hub, channels=("plc", "scale", "runs")) -> None:
    while True:
        try:
            async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
                for ch in channels:
                    await conn.execute(f"LISTEN {ch}")
                async for n in conn.notifies():
                    try:
                        payload = json.loads(n.payload)
                    except ValueError:
                        continue
                    await hub.publish(n.channel, payload)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("LISTEN 연결 오류, 3초 후 재접속")
        await asyncio.sleep(3)

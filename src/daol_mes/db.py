from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


# DB 세션 시간대를 서버 OS 설정과 무관하게 한국 시간으로 고정한다 (timestamptz 를 +09:00 으로 읽음)
PG_TZ_OPTIONS = "-c timezone=Asia/Seoul"


def make_engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True, connect_args={"options": PG_TZ_OPTIONS})


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)

import os
from pathlib import Path

import pytest

from daol_mes.config import load_settings

DAOL_MES_TEST_DB_URL = os.environ.get(
    "DAOL_MES_TEST_DB_URL", "postgresql+psycopg://daol:daol@localhost:5432/daol_mes_test"
)

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def settings():
    return load_settings(ROOT / "config.example.toml")


@pytest.fixture(scope="session")
def _test_engine():
    from daol_mes import models  # noqa: F401  (register tables)
    from daol_mes.db import Base, make_engine

    engine = make_engine(DAOL_MES_TEST_DB_URL)
    if engine.url.database and engine.url.database.endswith("_test"):  # 운영 DB 보호
        Base.metadata.drop_all(engine)  # 컬럼 추가 후 옛 스키마가 남지 않게 매번 새로 만든다
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(_test_engine):
    from sqlalchemy import text

    from daol_mes.db import Base, make_session_factory

    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with _test_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    session = make_session_factory(_test_engine)()
    try:
        yield session
    finally:
        session.rollback()
        session.close()

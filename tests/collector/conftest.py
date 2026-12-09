import threading

import pytest

from daol_mes.db import make_session_factory


@pytest.fixture
def session_factory(db_session, _test_engine):
    return make_session_factory(_test_engine)


@pytest.fixture
def stop():
    return threading.Event()

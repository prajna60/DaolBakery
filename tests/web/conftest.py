import pytest
from fastapi.testclient import TestClient

from daol_mes.db import make_session_factory
from daol_mes.models import User
from daol_mes.security import hash_password
from daol_mes.web.app import create_app


@pytest.fixture
def client(settings, db_session, _test_engine):
    app = create_app(settings, make_session_factory(_test_engine), start_listener=False)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def make_user(db_session):
    def _make(login_id="user1", password="pw1234", role="operator", name=None, active=True):
        u = User(
            login_id=login_id,
            password_hash=hash_password(password),
            name=name or login_id,
            role=role,
            active=active,
        )
        db_session.add(u)
        db_session.commit()
        return u

    return _make


@pytest.fixture
def login_as(client, make_user):
    def _login(role="operator"):
        make_user(f"{role}_t", "pw1234", role=role)
        r = client.post(
            "/login", data={"login_id": f"{role}_t", "password": "pw1234"}, follow_redirects=False
        )
        assert r.status_code == 303
        return client

    return _login

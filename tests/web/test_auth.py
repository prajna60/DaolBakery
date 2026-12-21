from daol_mes.security import hash_password, verify_password


def test_password_hash_roundtrip():
    h = hash_password("abc")
    assert h != "abc" and verify_password(h, "abc") and not verify_password(h, "abd")
    assert not verify_password("garbage", "abc")


def test_redirects_to_login_when_anonymous(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_login_page_renders(client):
    r = client.get("/login")
    assert r.status_code == 200 and "로그인" in r.text


def test_login_success_and_logout(client, make_user):
    make_user("kim", "pw1234", role="operator", name="김씨")
    r = client.post("/login", data={"login_id": "kim", "password": "pw1234"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    home = client.get("/")
    assert home.status_code == 200 and "대시보드" in home.text and "김씨" in home.text
    client.post("/logout")
    assert client.get("/", follow_redirects=False).status_code == 303


def test_login_wrong_password_shows_korean_error(client, make_user):
    make_user("kim", "pw1234")
    r = client.post("/login", data={"login_id": "kim", "password": "x"})
    assert "아이디 또는 비밀번호가 올바르지 않습니다" in r.text


def test_inactive_user_cannot_login(client, make_user):
    make_user("kim", "pw1234", active=False)
    r = client.post("/login", data={"login_id": "kim", "password": "pw1234"}, follow_redirects=False)
    assert r.status_code == 200 and "아이디 또는 비밀번호가 올바르지 않습니다" in r.text


def test_deactivated_while_logged_in_is_rejected(login_as, db_session):
    from daol_mes.models import User

    c = login_as("operator")
    u = db_session.query(User).filter_by(login_id="operator_t").one()
    u.active = False
    db_session.commit()
    assert c.get("/", follow_redirects=False).status_code == 303


def test_static_assets_served(client):
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/static/vendor/htmx.min.js").status_code == 200
    assert client.get("/static/vendor/chart.umd.min.js").status_code == 200

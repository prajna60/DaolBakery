from daol_mes.models import User
from daol_mes.security import verify_password


def test_operator_cannot_open_users(login_as):
    assert login_as("operator").get("/users").status_code == 403


def test_admin_lists_users(login_as):
    r = login_as("admin").get("/users")
    assert r.status_code == 200 and "admin_t" in r.text


def test_admin_creates_user_and_password_is_hashed(login_as, db_session):
    c = login_as("admin")
    r = c.post(
        "/users",
        data={"login_id": "newbie", "name": "신입", "password": "secret1", "role": "operator"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    u = db_session.query(User).filter_by(login_id="newbie").one()
    assert u.password_hash != "secret1" and verify_password(u.password_hash, "secret1")
    assert u.role == "operator" and u.active


def test_duplicate_login_id_shows_error(login_as):
    c = login_as("admin")
    r = c.post("/users", data={"login_id": "admin_t", "name": "x", "password": "p", "role": "operator"})
    assert r.status_code == 200 and "이미 사용 중인 아이디" in r.text


def test_operator_cannot_create_user(login_as):
    r = login_as("operator").post(
        "/users", data={"login_id": "z", "name": "z", "password": "p", "role": "admin"}
    )
    assert r.status_code == 403


def test_admin_edits_resets_password_and_toggles_active(login_as, make_user, db_session):
    target = make_user("bob", "old", role="operator")
    c = login_as("admin")
    assert c.get(f"/users/{target.id}/edit").status_code == 200
    r = c.post(
        f"/users/{target.id}",
        data={"name": "밥", "role": "admin", "password": "newpw", "active": "on"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    db_session.expire_all()
    u = db_session.get(User, target.id)
    assert u.name == "밥" and u.role == "admin" and u.active and verify_password(u.password_hash, "newpw")
    c.post(f"/users/{target.id}", data={"name": "밥", "role": "admin"}, follow_redirects=False)
    db_session.expire_all()
    u = db_session.get(User, target.id)
    assert not u.active and verify_password(u.password_hash, "newpw")  # blank pw keeps hash


def test_admin_cannot_deactivate_self(login_as, db_session):
    c = login_as("admin")
    me = db_session.query(User).filter_by(login_id="admin_t").one()
    r = c.post(f"/users/{me.id}", data={"name": "n", "role": "admin"})
    assert "본인 계정" in r.text
    db_session.expire_all()
    assert db_session.get(User, me.id).active

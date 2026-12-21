import pytest


@pytest.mark.parametrize("name", ["logotype.png", "system-name.png", "banner.png"])
def test_login_images_served(client, name):
    r = client.get(f"/static/img/{name}")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"


def test_login_page_layout_order(client):
    t = client.get("/login").text
    for needle in ("/static/img/logotype.png", "/static/img/system-name.png", "/static/img/banner.png",
                   'name="login_id"', 'name="password"', "로그인해 주세요", "쁘다마래"):
        assert needle in t, needle
    pos = [t.index(x) for x in ("/static/img/logotype.png", "/static/img/system-name.png",
                                 "/static/img/banner.png", 'class="login-card"')]
    assert pos == sorted(pos)


def test_login_error_keeps_login_id(client, make_user):
    make_user("kim", "pw1234")
    r = client.post("/login", data={"login_id": "kim", "password": "bad"})
    assert "아이디 또는 비밀번호가 올바르지 않습니다" in r.text and 'value="kim"' in r.text

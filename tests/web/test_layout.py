def test_header_title_and_footer_clock(login_as):
    html = login_as("operator").get("/").text
    assert 'class="app-title"' in html and "쁘다마래 스마트 생산관리시스템</div>" in html
    assert '<footer class="foot">' in html and 'id="clock"' in html and 'data-tz="Asia/Seoul"' in html
    assert html.index('class="app-title"') < html.index("</header>") < html.index('<footer class="foot">')


def test_login_page_has_no_footer_clock(client):
    html = client.get("/login").text
    assert 'id="clock"' not in html and "<footer" not in html


def test_assets_are_cache_busted(login_as, client):
    import re
    home = login_as("operator").get("/").text
    for html in (home, client.get("/login").text):
        assert re.search(r'/static/app\.css\?v=\d+', html)
    assert re.search(r'/static/app\.js\?v=\d+', home)

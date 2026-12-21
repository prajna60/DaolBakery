from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[2] / "src" / "daol_mes" / "web" / "templates"


def test_login_and_dashboard_use_real_name(client, login_as):
    login = client.get("/login").text
    assert "쁘다마래" in login and "다올" not in login
    home = login_as("operator").get("/").text
    assert "쁘다마래" in home and "다올" not in home


def test_no_old_name_in_templates():
    for f in TEMPLATES.rglob("*.html"):
        assert "다올" not in f.read_text(encoding="utf-8"), f.name

"""Windows 서비스 등록 스크립트 점검 (PowerShell 없이 텍스트로 확인)."""
import asyncio
import re
from pathlib import Path

from uvicorn.config import Config

ROOT = Path(__file__).resolve().parent.parent
REGISTER = ROOT / "scripts" / "windows" / "register-services.ps1"


def _web_params() -> str:
    text = REGISTER.read_text(encoding="utf-8-sig")
    m = re.search(r"Name = 'DaolMES-Web'; Params = \"([^\"]+)\"", text)
    assert m, "DaolMES-Web 서비스 정의를 찾을 수 없음"
    return m.group(1)


def test_web_service_uses_selector_event_loop():
    params = _web_params()
    assert "--loop asyncio:SelectorEventLoop" in params
    assert "daol_mes.web.app:app_factory --factory" in params


def test_web_service_reads_host_port_from_config():
    params = _web_params()
    assert "--host $webHost --port $webPort" in params
    assert "0.0.0.0 --port 8000" not in params
    text = REGISTER.read_text(encoding="utf-8-sig")
    assert "Get-WebBinding $config" in text


def test_uvicorn_accepts_selector_loop_import_string():
    cfg = Config(app="daol_mes.web.app:app_factory", factory=True, loop="asyncio:SelectorEventLoop")
    assert cfg.get_loop_factory() is asyncio.SelectorEventLoop


def test_register_script_keeps_bom_and_crlf():
    raw = REGISTER.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw.count(b"\n") == raw.count(b"\r\n")

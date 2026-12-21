from collections.abc import Iterator
from pathlib import Path

from fastapi import Depends, HTTPException, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from daol_mes.labels import label
from daol_mes.models import DeviceStatus, User
from daol_mes.web.paging import make_page_url

WEB_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=WEB_DIR / "templates")
templates.env.globals["label"] = label


def asset_v(name: str) -> int:
    """정적 파일 주소에 붙이는 버전(수정 시각). 파일이 바뀌면 브라우저가 옛 캐시를 쓰지 않는다."""
    try:
        return int((WEB_DIR / "static" / name).stat().st_mtime)
    except OSError:
        return 0


templates.env.globals["asset_v"] = asset_v


def get_db(request: Request) -> Iterator[Session]:
    db = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    uid = request.session.get("user_id")
    user = db.get(User, uid) if uid else None
    if user is None or not user.active:
        request.session.clear()
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="관리자 권한이 필요합니다.")
    return user


def flash(request: Request, message: str) -> None:
    """다음 화면 렌더링 때 한 번 보여줄 안내 메시지."""
    request.session["flash"] = message


def render(request: Request, name: str, user: User | None = None, status_code: int = 200, **ctx):
    ctx.setdefault("flash", request.session.pop("flash", None))
    ctx.setdefault("page_url", make_page_url(request))
    if user is not None and "devices" not in ctx:
        ctx["devices"] = device_map(request)
    return templates.TemplateResponse(
        request, name, {"user": user, "path": request.url.path, **ctx}, status_code=status_code
    )


def device_map(request: Request) -> dict[str, DeviceStatus | None]:
    db = request.app.state.session_factory()
    try:
        rows = {d.device: d for d in db.query(DeviceStatus).all()}
        for d in rows.values():
            db.expunge(d)
    finally:
        db.close()
    return {"plc": rows.get("plc"), "scale": rows.get("scale")}

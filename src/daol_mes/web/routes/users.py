from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from daol_mes.labels import label
from daol_mes.models import User
from daol_mes.security import hash_password
from daol_mes.web.deps import get_db, render, require_admin
from daol_mes.web.paging import paginate

router = APIRouter(prefix="/users")
ROLES = ("admin", "operator")
ROLE_LABELS = {"admin": "관리자", "operator": "작업자"}


def _form(request, admin, target, status_code=200, **ctx):
    return render(request, "users/form.html", admin, status_code, target=target, roles=ROLE_LABELS, **ctx)


@router.get("", response_class=HTMLResponse)
def list_users(request: Request, page: str = "1", admin: User = Depends(require_admin),
               db: Session = Depends(get_db)):
    pg = paginate(db.scalars(select(User).order_by(User.id)).all(), page)
    return render(request, "users/list.html", admin, users=pg.rows, pg=pg, roles=ROLE_LABELS)


@router.get("/new", response_class=HTMLResponse)
def new_form(request: Request, admin: User = Depends(require_admin)):
    return _form(request, admin, None)


@router.post("")
def create(
    request: Request,
    login_id: str = Form(...),
    name: str = Form(...),
    password: str = Form(...),
    role: str = Form(...),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    login_id = login_id.strip()
    data = {"login_id": login_id, "name": name.strip(), "role": role}
    if role not in ROLES or not login_id or not name.strip() or not password:
        return _form(request, admin, None, error="모든 항목을 올바르게 입력하세요.", values=data)
    if db.scalar(select(User.id).where(User.login_id == login_id)):
        return _form(request, admin, None, error="이미 사용 중인 아이디입니다.", values=data)
    db.add(User(login_id=login_id, name=name.strip(), role=role,
                password_hash=hash_password(password), active=True))
    db.commit()
    return RedirectResponse("/users", status_code=303)


def _get_or_404(db: Session, user_id: int) -> User:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.")
    return target


@router.get("/{user_id}/edit", response_class=HTMLResponse)
def edit_form(user_id: int, request: Request, admin: User = Depends(require_admin),
              db: Session = Depends(get_db)):
    return _form(request, admin, _get_or_404(db, user_id))


@router.post("/{user_id}")
def update(
    user_id: int,
    request: Request,
    name: str = Form(...),
    role: str = Form(...),
    password: str = Form(""),
    active: str | None = Form(None),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = _get_or_404(db, user_id)
    if role not in ROLES or not name.strip():
        return _form(request, admin, target, error="모든 항목을 올바르게 입력하세요.")
    if target.id == admin.id and (active is None or role != "admin"):
        return _form(request, admin, target, error="본인 계정은 비활성화하거나 권한을 낮출 수 없습니다.")
    target.name = name.strip()
    target.role = role
    target.active = active is not None
    if password:
        target.password_hash = hash_password(password)
    db.commit()
    return RedirectResponse("/users", status_code=303)

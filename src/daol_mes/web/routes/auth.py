from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from daol_mes.models import User
from daol_mes.security import verify_password
from daol_mes.web.deps import get_db, render

router = APIRouter()


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    return render(request, "login.html")


@router.post("/login")
def login(
    request: Request,
    login_id: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.scalar(select(User).where(User.login_id == login_id.strip()))
    if user is None or not user.active or not verify_password(user.password_hash, password):
        return render(
            request, "login.html", status_code=200,
            error="아이디 또는 비밀번호가 올바르지 않습니다.", login_id=login_id,
        )
    request.session.clear()
    request.session["user_id"] = user.id
    return RedirectResponse("/", status_code=303)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)

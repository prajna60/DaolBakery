from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from daol_mes.models import Item, User, WeighSample, WeighSession
from daol_mes.services import quality
from daol_mes.sorting import natural_key
from daol_mes.timeutil import now_kst
from daol_mes.web.deps import current_user, flash, get_db, render

router = APIRouter()


def _panel_ctx(request: Request, db: Session, session: WeighSession | None) -> dict:
    samples = []
    if session is not None:
        samples = db.scalars(select(WeighSample).where(WeighSample.session_id == session.id)
                             .order_by(WeighSample.seq.desc())).all()
    rec = [s for s in samples if s.state == "recorded"]
    counts = {"n": len(rec), **{r: sum(s.result == r for s in rec) for r in ("pass", "under", "over")}}
    limit = request.app.state.settings.weighing.overload_warn_g
    return {"session": session, "samples": samples, "counts": counts,
            "overload_g": quality.overload_g(db, session, limit), "overload_limit_g": limit}


@router.get("/weighing", response_class=HTMLResponse)
def page(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    session = quality.open_session(db)
    products = db.scalars(select(Item).where(
        Item.item_type == "product", Item.active.is_(True), Item.std_weight_g.is_not(None),
        Item.tol_lower_g.is_not(None), Item.tol_upper_g.is_not(None))).all()
    products = sorted(products, key=lambda i: natural_key(i.code))
    item = db.get(Item, session.item_id) if session else None
    return render(request, "weighing/index.html", user, products=products, item=item,
                  today=now_kst().date().isoformat(), **_panel_ctx(request, db, session))


@router.get("/weighing/samples", response_class=HTMLResponse)
def samples(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return render(request, "weighing/_samples.html", user, **_panel_ctx(request, db, quality.open_session(db)))


@router.post("/weighing/start")
def start(request: Request, item_id: str = Form(""), production_date: str = Form(""),
          user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        if not item_id.strip().isdigit():
            raise ValueError("제품을 선택하세요")
        try:
            d = date.fromisoformat(production_date.strip())
        except ValueError:
            raise ValueError("생산일자를 입력하세요") from None
        quality.start_session(db, int(item_id), d, user.id, now_kst())
        db.commit()
    except ValueError as e:
        db.rollback()
        flash(request, str(e))
    except IntegrityError:  # 두 번 누름 등 동시 요청: 진행 중 세션 1개 제약(uq_weigh_sessions_one_open)
        db.rollback()
        flash(request, "진행 중인 계량이 있습니다")
    return RedirectResponse("/weighing", status_code=303)


@router.post("/weighing/end")
def end(request: Request, memo: str = Form(""), user: User = Depends(current_user),
        db: Session = Depends(get_db)):
    session = quality.open_session(db)
    try:
        if session is None:
            raise ValueError("진행 중인 계량이 아닙니다")
        quality.end_session(db, session.id, memo, now_kst())
        db.commit()
        flash(request, "계량을 종료했습니다.")
    except ValueError as e:
        db.rollback()
        flash(request, str(e))
    return RedirectResponse("/weighing", status_code=303)


@router.post("/weighing/samples/{sample_id}/resolve")
def resolve(sample_id: int, request: Request, action: str = Form(""),
            user: User = Depends(current_user), db: Session = Depends(get_db)):
    if action not in ("ignore", "as_one", "split_two"):
        raise HTTPException(status_code=400, detail="알 수 없는 처리입니다.")
    try:
        quality.resolve_pending(db, sample_id, action)  # type: ignore[arg-type]
        db.commit()
    except ValueError as e:
        db.rollback()
        flash(request, str(e))
    return RedirectResponse("/weighing", status_code=303)

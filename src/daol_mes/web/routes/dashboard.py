from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from daol_mes.models import Item, ProductionRun, User, WeighSample
from daol_mes.services import production, quality
from daol_mes.timeutil import now_kst
from daol_mes.web.deps import current_user, get_db, render

router = APIRouter()


def _run_ctx(db: Session) -> dict:
    today = now_kst().date()
    run = db.scalar(select(ProductionRun).where(ProductionRun.status == "running"))
    item = db.get(Item, run.item_id) if run and run.item_id else None
    rows = production.daily_summary(db, today, today, None)
    mine = next((r for r in rows if item and r.item_id == item.id), None)
    unclosed = db.scalar(select(ProductionRun.id).where(ProductionRun.status == "unclosed").limit(1))
    return {"run": run, "run_item": item, "today_row": mine, "summary": rows,
            "has_unclosed": unclosed is not None}


def _session_ctx(request: Request, db: Session) -> dict:
    s = quality.open_session(db)
    samples = []
    if s is not None:
        samples = db.scalars(select(WeighSample).where(WeighSample.session_id == s.id)
                             .order_by(WeighSample.seq.desc()).limit(10)).all()
    limit = request.app.state.settings.weighing.overload_warn_g
    return {"wsession": s, "witem": db.get(Item, s.item_id) if s else None, "samples": samples,
            "overload_g": quality.overload_g(db, s, limit), "overload_limit_g": limit}


@router.get("/", response_class=HTMLResponse)
def home(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return render(request, "dashboard.html", user, **_run_ctx(db), **_session_ctx(request, db))


@router.get("/dashboard/run", response_class=HTMLResponse)
def run_fragment(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return render(request, "dashboard/_run.html", user, **_run_ctx(db))


@router.get("/dashboard/weighing", response_class=HTMLResponse)
def weighing_fragment(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return render(request, "dashboard/_weighing.html", user, **_session_ctx(request, db))

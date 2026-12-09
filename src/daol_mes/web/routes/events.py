from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from daol_mes.labels import LABELS
from daol_mes.models import EventLog, User
from daol_mes.web.deps import current_user, get_db, render

router = APIRouter()


@router.get("/events", response_class=HTMLResponse)
def events(request: Request, level: str = "", user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    stmt = select(EventLog).order_by(EventLog.at.desc(), EventLog.id.desc()).limit(500)
    if level in LABELS["level"]:
        stmt = stmt.where(EventLog.level == level)
    else:
        level = ""
    return render(request, "events.html", user, rows=db.scalars(stmt).all(), level=level,
                  levels=LABELS["level"])

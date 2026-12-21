from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from daol_mes.excel import Sheet, to_xlsx, xlsx_response
from daol_mes.labels import label
from daol_mes.models import Item, User, WeighSample, WeighSession
from daol_mes.services import quality
from daol_mes.sorting import natural_key
from daol_mes.timeutil import now_kst
from daol_mes.web.deps import current_user, get_db, render
from daol_mes.web.paging import paginate

router = APIRouter()
SUM_HEADERS = ["제품코드", "제품명", "측정수", "평균(g)", "표준편차(g)", "미달", "초과", "불량률(%)"]
HIST_HEADERS = ["생산일자", "제품코드", "제품명", "세션ID", "순번", "측정시각", "중량(g)", "판정", "폐기",
                "구분", "상태"]


def _parse_date(s: str) -> date | None:
    try:
        return date.fromisoformat((s or "").strip())
    except ValueError:
        return None


def _item_id(s: str) -> int | None:
    s = (s or "").strip()
    return int(s) if s.isdigit() else None


def _range(from_: str, to: str) -> tuple[date, date]:
    today = now_kst().date()
    return _parse_date(from_) or today - timedelta(days=30), _parse_date(to) or today


def _fmt(dt) -> str:
    return dt.astimezone(now_kst().tzinfo).strftime("%Y-%m-%d %H:%M:%S") if dt else ""


def _r2(v):
    return None if v is None else round(v, 2)


def _sessions(db: Session, start: date, end: date, item_id: int | None):
    stmt = (select(WeighSession, Item).join(Item, Item.id == WeighSession.item_id)
            .where(WeighSession.production_date >= start, WeighSession.production_date <= end)
            .order_by(WeighSession.production_date.desc(), WeighSession.id.desc()))
    if item_id is not None:
        stmt = stmt.where(WeighSession.item_id == item_id)
    return db.execute(stmt).all()


def _products(db: Session):
    rows = db.scalars(select(Item).where(Item.item_type == "product")).all()
    return sorted(rows, key=lambda i: natural_key(i.code))


@router.get("/quality", response_class=HTMLResponse)
def index(request: Request, from_: str = Query("", alias="from"), to: str = "", item_id: str = "",
          page: str = "1", user: User = Depends(current_user), db: Session = Depends(get_db)):
    start, end = _range(from_, to)
    iid = _item_id(item_id)
    item = db.get(Item, iid) if iid is not None else None
    trend = None
    if item is not None:
        rows = quality.daily_trend(db, start, end, item.id)
        std = float(item.std_weight_g) if item.std_weight_g is not None else None
        low = std - float(item.tol_lower_g or 0) if std is not None else None
        high = std + float(item.tol_upper_g or 0) if std is not None else None
        trend = {"labels": [r[0].isoformat() for r in rows], "mean": [round(r[1], 2) for r in rows],
                 "min": [r[2] for r in rows], "max": [r[3] for r in rows],
                 "std": std, "lower": low and round(low, 1), "upper": high and round(high, 1)}
    pg = paginate(_sessions(db, start, end, iid), page)
    return render(request, "quality/index.html", user, start=start.isoformat(), end=end.isoformat(),
                  item_id=item_id, products=_products(db), stats=quality.stats(db, start, end, iid),
                  sessions=pg.rows, pg=pg, trend=trend, item=item, fmt=_fmt, r2=_r2)


@router.get("/quality.xlsx")
def xlsx(from_: str = Query("", alias="from"), to: str = "", item_id: str = "",
         user: User = Depends(current_user), db: Session = Depends(get_db)):
    start, end = _range(from_, to)
    iid = _item_id(item_id)
    summary = [[s.item_code, s.item_name, s.n, _r2(s.mean), _r2(s.stdev), s.under, s.over,
                round(s.defect_rate * 100, 1)] for s in quality.stats(db, start, end, iid)]
    stmt = (select(WeighSession, Item, WeighSample)
            .join(Item, Item.id == WeighSession.item_id)
            .join(WeighSample, WeighSample.session_id == WeighSession.id)
            .where(WeighSession.production_date >= start, WeighSession.production_date <= end)
            .order_by(WeighSession.production_date, Item.code, WeighSession.id, WeighSample.seq))
    if iid is not None:
        stmt = stmt.where(WeighSession.item_id == iid)
    hist = [[ws.production_date.isoformat(), it.code, it.name, ws.id, sm.seq, _fmt(sm.measured_at),
             float(sm.weight_g), label("result", sm.result) if sm.result else "",
             "폐기" if sm.discarded else "", label("flag", sm.flag), label("sample_state", sm.state)]
            for ws, it, sm in db.execute(stmt).all()]
    return xlsx_response(to_xlsx([Sheet("품질 요약", SUM_HEADERS, summary), Sheet("측정 이력", HIST_HEADERS, hist)]),
                         f"품질_{now_kst():%Y%m%d}.xlsx")


@router.get("/quality/sessions/{session_id}", response_class=HTMLResponse)
def session_detail(session_id: int, request: Request, page: str = "1", user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    s = db.get(WeighSession, session_id)
    if s is None:
        raise HTTPException(status_code=404, detail="계량 세션을 찾을 수 없습니다.")
    samples = db.scalars(select(WeighSample).where(WeighSample.session_id == s.id)
                         .order_by(WeighSample.seq)).all()
    pg = paginate(samples, page)
    return render(request, "quality/session.html", user, s=s, item=db.get(Item, s.item_id),
                  samples=pg.rows, pg=pg, fmt=_fmt)

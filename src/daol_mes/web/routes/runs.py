from datetime import date, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from daol_mes.excel import Sheet, to_xlsx, xlsx_response
from daol_mes.labels import LABELS, label
from daol_mes.models import Item, ProductionRun, User
from daol_mes.services import audit, notify, production
from daol_mes.timeutil import now_kst
from daol_mes.web.paging import paginate
from daol_mes.sorting import natural_key
from daol_mes.web.deps import current_user, flash, get_db, render

router = APIRouter()
RUN_HEADERS = ["작업일자", "제품코드", "제품명", "PLC 제품번호", "시작", "종료", "상태", "동작횟수",
               "실적수량", "구분", "수정여부", "비고"]
SUM_HEADERS = ["일자", "제품코드", "제품명", "계획수량", "실적수량", "달성률(%)"]
STATUSES = LABELS["run_status"]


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
    return _parse_date(from_) or today - timedelta(days=7), _parse_date(to) or today


def _filtered(db: Session, from_: str, to: str, item_id: str, status: str):
    start, end = _range(from_, to)
    stmt = (select(ProductionRun, Item).outerjoin(Item, Item.id == ProductionRun.item_id)
            .where(ProductionRun.work_date >= start, ProductionRun.work_date <= end)
            .order_by(ProductionRun.started_at.desc(), ProductionRun.id.desc()))
    if (iid := _item_id(item_id)) is not None:
        stmt = stmt.where(ProductionRun.item_id == iid)
    if status in STATUSES:
        stmt = stmt.where(ProductionRun.status == status)
    return db.execute(stmt).all(), start, end


def _products(db: Session, include_id: int | None = None):
    cond = Item.active.is_(True)
    if include_id is not None:
        cond = or_(cond, Item.id == include_id)
    rows = db.scalars(select(Item).where(Item.item_type == "product", cond)).all()
    return sorted(rows, key=lambda i: natural_key(i.code))


def _item_text(run: ProductionRun, item: Item | None) -> tuple[str, str]:
    if item is None:
        return "", f"미등록 ({run.plc_product_no})"
    return item.code, item.name


def _plain(v):
    return v.isoformat() if isinstance(v, date) else v


def _fmt(dt) -> str:
    return dt.astimezone(now_kst().tzinfo).strftime("%Y-%m-%d %H:%M:%S") if dt else ""


@router.get("/runs", response_class=HTMLResponse)
def list_runs(request: Request, from_: str = Query("", alias="from"), to: str = "", item_id: str = "",
              status: str = "", tab: str = "runs", page: str = "1",
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows, start, end = _filtered(db, from_, to, item_id, status)
    summary = production.daily_summary(db, start, end, _item_id(item_id))
    tab = "summary" if tab == "summary" else "runs"
    pg = paginate(summary if tab == "summary" else rows, page)
    return render(request, "runs/list.html", user, rows=pg.rows if tab == "runs" else rows,
                  summary=pg.rows if tab == "summary" else summary, pg=pg, start=start.isoformat(),
                  end=end.isoformat(), item_id=item_id, status=status, statuses=STATUSES,
                  tab=tab, products=_products(db), item_text=_item_text, fmt=_fmt)


@router.get("/runs.xlsx")
def runs_xlsx(from_: str = Query("", alias="from"), to: str = "", item_id: str = "", status: str = "",
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows, start, end = _filtered(db, from_, to, item_id, status)
    data = []
    for r, i in rows:
        code, name = _item_text(r, i)
        data.append([r.work_date.isoformat(), code, name, r.plc_product_no, _fmt(r.started_at),
                     _fmt(r.ended_at), label("run_status", r.status), r.cycles, r.qty,
                     label("source", r.source), "수정" if r.hand_modified else "", r.memo])
    summ = [[s.work_date.isoformat(), s.item_code, s.item_name, s.plan_qty, s.actual_qty,
             None if s.rate is None else round(s.rate * 100, 1)]
            for s in production.daily_summary(db, start, end, _item_id(item_id))]
    return xlsx_response(to_xlsx([Sheet("작업별 실적", RUN_HEADERS, data), Sheet("일자별 합계", SUM_HEADERS, summ)]),
                         f"작업실적_{now_kst():%Y%m%d}.xlsx")


def _get_or_404(db: Session, run_id: int) -> ProductionRun:
    r = db.get(ProductionRun, run_id)
    if r is None:
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다.")
    return r


def _form(request, user, db, target, status_code=200, **ctx):
    cur = target.item_id if target else None
    values = ctx.get("values")
    if values and (sel := _item_id(values.get("item_id", ""))) is not None:
        cur = sel
    return render(request, "runs/form.html", user, status_code, target=target,
                  products=_products(db, cur), today=now_kst().date().isoformat(), **ctx)


@router.get("/runs/new", response_class=HTMLResponse)
def new_form(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _form(request, user, db, None)


@router.get("/runs/{run_id}/edit", response_class=HTMLResponse)
def edit_form(run_id: int, request: Request, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    return _form(request, user, db, _get_or_404(db, run_id))


def _form_fields(work_date: str = Form(""), item_id: str = Form(""), qty: str = Form(""),
                 memo: str = Form("")) -> dict:
    return locals()


def _validate(db: Session, f: dict, need_date: bool):
    errors: list[str] = []
    d = _parse_date(f["work_date"])
    if need_date and d is None:
        errors.append("작업일자를 입력하세요.")
    iid = _item_id(f["item_id"])
    if iid is None or db.get(Item, iid) is None:
        errors.append("제품을 선택하세요.")
    qty = None
    try:
        qty = int(f["qty"].strip())
        if qty < 0:
            errors.append("실적수량은 0 이상이어야 합니다.")
    except ValueError:
        errors.append("실적수량은 정수로 입력하세요.")
    return d, iid, qty, errors


@router.post("/runs")
def create(request: Request, f: dict = Depends(_form_fields), user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    d, iid, qty, errors = _validate(db, f, True)
    if errors:
        return _form(request, user, db, None, error=" ".join(errors), values=f)
    now = now_kst()
    item = db.get(Item, iid)
    run = ProductionRun(item_id=iid, plc_product_no=item.plc_product_no, work_date=d, started_at=now,
                        ended_at=now, status="done", baseline_count=0, last_count=0, cycles=qty,
                        qty=qty, source="manual", hand_modified=False, memo=f["memo"].strip() or None)
    db.add(run)
    db.flush()
    audit.record(db, user.id, "production_runs", run.id, "create", None,
                 {"item_id": iid, "work_date": d.isoformat(), "qty": qty, "memo": run.memo})
    notify.send(db, "runs", {"event": "created", "run_id": run.id})
    db.commit()
    return RedirectResponse("/runs", status_code=303)


@router.post("/runs/{run_id}/end")
def end(run_id: int, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _get_or_404(db, run_id)
    try:
        production.end_run(db, run_id, user.id, now_kst())
        db.commit()
        flash(request, "작업을 종료했습니다.")
    except ValueError as e:
        db.rollback()
        flash(request, str(e))
    return RedirectResponse("/runs", status_code=303)


_RUNNING_MSG = "진행중 작업은 종료 후 수정/삭제하세요"


@router.post("/runs/{run_id}/delete")
def delete(run_id: int, request: Request, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    run = _get_or_404(db, run_id)
    if run.status == "running":
        flash(request, _RUNNING_MSG)
        return RedirectResponse("/runs", status_code=303)
    before = {c: _plain(getattr(run, c)) for c in ("item_id", "plc_product_no", "work_date", "status", "cycles",
                                            "qty", "source", "hand_modified", "memo")}
    audit.record(db, user.id, "production_runs", run.id, "delete", before, None)
    db.delete(run)
    notify.send(db, "runs", {"event": "deleted", "run_id": run_id})
    db.commit()
    flash(request, "삭제했습니다.")
    return RedirectResponse("/runs", status_code=303)


@router.post("/runs/{run_id}")
def update(run_id: int, request: Request, f: dict = Depends(_form_fields),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    run = _get_or_404(db, run_id)
    if run.status == "running":
        flash(request, _RUNNING_MSG)
        return RedirectResponse("/runs", status_code=303)
    _, iid, qty, errors = _validate(db, f, False)
    if errors:
        return _form(request, user, db, run, error=" ".join(errors), values=f)
    new = {"item_id": iid, "qty": qty, "memo": f["memo"].strip() or None}
    changed = {k: v for k, v in new.items() if getattr(run, k) != v}
    if changed:
        before = {k: getattr(run, k) for k in changed}
        for k, v in changed.items():
            setattr(run, k, v)
        run.hand_modified = True
        audit.record(db, user.id, "production_runs", run.id, "update", before, changed)
        notify.send(db, "runs", {"event": "edited", "run_id": run.id})
        db.commit()
    return RedirectResponse("/runs", status_code=303)

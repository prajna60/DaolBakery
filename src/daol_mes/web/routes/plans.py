from datetime import date, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from daol_mes.excel import Sheet, to_xlsx, xlsx_response
from daol_mes.models import Item, ProductionPlan, User
from daol_mes.services import numbering
from daol_mes.sorting import natural_key
from daol_mes.timeutil import now_kst
from daol_mes.web.deps import current_user, flash, get_db, render
from daol_mes.web.paging import paginate

router = APIRouter()
HEADERS = ["계획일자", "제품코드", "제품명", "계획수량", "비고"]


def _parse_date(s: str) -> date | None:
    try:
        return date.fromisoformat((s or "").strip())
    except ValueError:
        return None


def _range(from_: str, to: str) -> tuple[date, date]:
    today = now_kst().date()
    return (_parse_date(from_) or today - timedelta(days=7), _parse_date(to) or today + timedelta(days=7))


def _item_id(s: str) -> int | None:
    s = (s or "").strip()
    return int(s) if s.isdigit() else None


def _filtered(db: Session, from_: str, to: str, item_id: str):
    start, end = _range(from_, to)
    stmt = (select(ProductionPlan, Item).join(Item, Item.id == ProductionPlan.item_id)
            .where(ProductionPlan.plan_date >= start, ProductionPlan.plan_date <= end)
            .order_by(ProductionPlan.plan_date, Item.code))
    if (iid := _item_id(item_id)) is not None:
        stmt = stmt.where(ProductionPlan.item_id == iid)
    rows = sorted(db.execute(stmt).all(), key=lambda r: (r[0].plan_date, natural_key(r[1].code)))
    return rows, start, end


def _products(db: Session, include_id: int | None = None):
    cond = Item.active.is_(True)
    if include_id is not None:
        cond = or_(cond, Item.id == include_id)
    rows = db.scalars(select(Item).where(Item.item_type == "product", cond)).all()
    return sorted(rows, key=lambda i: natural_key(i.code))


@router.get("/plans", response_class=HTMLResponse)
def list_plans(request: Request, from_: str = Query("", alias="from"), to: str = "", item_id: str = "",
               page: str = "1", user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows, start, end = _filtered(db, from_, to, item_id)
    pg = paginate(rows, page)
    return render(request, "plans/list.html", user, rows=pg.rows, pg=pg, start=start.isoformat(), end=end.isoformat(),
                  item_id=item_id, products=_products(db))


@router.get("/plans.xlsx")
def plans_xlsx(from_: str = Query("", alias="from"), to: str = "", item_id: str = "",
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows, _, _ = _filtered(db, from_, to, item_id)
    data = [[p.plan_date.isoformat(), i.code, i.name, p.plan_qty, p.memo] for p, i in rows]
    name = f"작업계획_{now_kst():%Y%m%d}.xlsx"
    return xlsx_response(to_xlsx([Sheet("작업계획", HEADERS, data)]), name)


def _form(request, user, db, target, status_code=200, **ctx):
    values = ctx.get("values")
    cur = target.item_id if target else None
    if values and (sel := _item_id(values.get("item_id", ""))) is not None:
        cur = sel
    next_id = None if target else numbering.next_id(db, ProductionPlan)
    return render(request, "plans/form.html", user, status_code, target=target,
                  products=_products(db, cur), next_id=next_id, **ctx)


def _get_or_404(db: Session, plan_id: int) -> ProductionPlan:
    p = db.get(ProductionPlan, plan_id)
    if p is None:
        raise HTTPException(status_code=404, detail="생산계획을 찾을 수 없습니다.")
    return p


@router.get("/plans/new", response_class=HTMLResponse)
def new_form(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _form(request, user, db, None)


@router.get("/plans/{plan_id}/edit", response_class=HTMLResponse)
def edit_form(plan_id: int, request: Request, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    return _form(request, user, db, _get_or_404(db, plan_id))


def _form_fields(plan_date: str = Form(""), item_id: str = Form(""), plan_qty: str = Form(""),
                 memo: str = Form("")) -> dict:
    return locals()


def _save(request, user, db, target, f):
    errors: list[str] = []
    d = _parse_date(f["plan_date"])
    if d is None:
        errors.append("계획일자를 입력하세요.")
    iid = _item_id(f["item_id"])
    if iid is None or db.get(Item, iid) is None:
        errors.append("제품을 선택하세요.")
    qty = None
    try:
        qty = int(f["plan_qty"].strip())
        if qty < 1:
            errors.append("계획수량은 1 이상이어야 합니다.")
    except ValueError:
        errors.append("계획수량은 정수로 입력하세요.")
    if d and iid is not None:
        other = db.scalar(select(ProductionPlan.id).where(
            ProductionPlan.plan_date == d, ProductionPlan.item_id == iid))
        if other is not None and (target is None or other != target.id):
            errors.append("해당 일자에 이미 계획이 있습니다.")
    if errors:
        return _form(request, user, db, target, error=" ".join(errors), values=f)
    if target is None:
        target = ProductionPlan()
    target.plan_date, target.item_id, target.plan_qty = d, iid, qty
    target.memo = f["memo"].strip() or None
    if target.id is None:
        numbering.assign_next_id(db, target)
    db.commit()
    return RedirectResponse("/plans", status_code=303)


@router.post("/plans")
def create(request: Request, f: dict = Depends(_form_fields),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _save(request, user, db, None, f)


@router.post("/plans/{plan_id}")
def update(plan_id: int, request: Request, f: dict = Depends(_form_fields),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _save(request, user, db, _get_or_404(db, plan_id), f)


@router.post("/plans/{plan_id}/delete")
def delete(plan_id: int, request: Request, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    db.delete(_get_or_404(db, plan_id))
    db.commit()
    flash(request, "삭제했습니다.")
    return RedirectResponse("/plans", status_code=303)

from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from daol_mes.excel import Sheet, to_xlsx, xlsx_response
from daol_mes.labels import LABELS, label
from daol_mes.timeutil import now_kst
from daol_mes.models import Item, Partner, ProductionPlan, ProductionRun, User, WeighSession
from daol_mes.services import numbering, production
from daol_mes.sorting import natural_key
from daol_mes.web.deps import current_user, flash, get_db, render
from daol_mes.web.paging import paginate

router = APIRouter()
TYPES = LABELS["item_type"]
HEADERS = ["코드", "품명", "구분", "단위", "규격", "PLC 제품번호", "1회당 개수", "표준중량(g)",
           "허용편차 하한(g)", "허용편차 상한(g)", "매입처", "사용", "비고"]


def _filtered(db: Session, q: str, type_: str, active: str):
    stmt = select(Item).order_by(Item.code)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Item.code.ilike(like), Item.name.ilike(like)))
    if type_ in TYPES:
        stmt = stmt.where(Item.item_type == type_)
    if active == "1":
        stmt = stmt.where(Item.active.is_(True))
    elif active == "0":
        stmt = stmt.where(Item.active.is_(False))
    return sorted(db.scalars(stmt).all(), key=lambda i: natural_key(i.code))


@router.get("/items", response_class=HTMLResponse)
def list_items(request: Request, q: str = "", type: str = "", active: str = "", page: str = "1",
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    pg = paginate(_filtered(db, q, type, active), page)
    return render(request, "items/list.html", user, items=pg.rows, pg=pg,
                  types=TYPES, q=q, type=type, active=active)


@router.get("/items.xlsx")
def items_xlsx(q: str = "", type: str = "", active: str = "",
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    suppliers = {p.id: p.name for p in db.scalars(select(Partner))}
    rows = [[i.code, i.name, label("item_type", i.item_type), i.unit, i.spec, i.plc_product_no,
             i.pieces_per_cycle, _num(i.std_weight_g), _num(i.tol_lower_g), _num(i.tol_upper_g),
             suppliers.get(i.supplier_id), "사용" if i.active else "사용안함", i.memo]
            for i in _filtered(db, q, type, active)]
    name = f"품목정보_{now_kst():%Y%m%d}.xlsx"
    return xlsx_response(to_xlsx([Sheet("품목정보", HEADERS, rows)]), name)


def _num(v: Decimal | None) -> float | None:
    return None if v is None else float(v)


def _form(request, user, db, target, status_code=200, **ctx):
    suppliers = db.scalars(select(Partner).where(Partner.active.is_(True)).order_by(Partner.name)).all()
    next_id = None if target else numbering.next_id(db, Item)
    return render(request, "items/form.html", user, status_code, target=target, types=TYPES,
                  suppliers=suppliers, next_id=next_id, **ctx)


def _get_or_404(db: Session, item_id: int) -> Item:
    it = db.get(Item, item_id)
    if it is None:
        raise HTTPException(status_code=404, detail="품목을 찾을 수 없습니다.")
    return it


@router.get("/items/new", response_class=HTMLResponse)
def new_form(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _form(request, user, db, None)


@router.get("/items/{item_id}/edit", response_class=HTMLResponse)
def edit_form(item_id: int, request: Request, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    return _form(request, user, db, _get_or_404(db, item_id))


def _dec(s: str, name: str, errors: list[str]) -> Decimal | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        v = Decimal(s)
    except InvalidOperation:
        errors.append(f"{name}은(는) 숫자로 입력하세요.")
        return None
    if v < 0:
        errors.append(f"{name} 중량은 음수일 수 없습니다." if "(g)" in name else f"{name}은(는) 음수일 수 없습니다.")
    return v


def _int(s: str, name: str, errors: list[str]) -> int | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        errors.append(f"{name}은(는) 정수로 입력하세요.")
        return None


def _parse(db: Session, f: dict, current_id: int | None):
    """폼 값을 검증해 (모델 필드 dict, 오류 목록)을 돌려준다."""
    errors: list[str] = []
    code, name = f["code"].strip(), f["name"].strip()
    if not code or not name:
        errors.append("코드와 품명을 입력하세요.")
    if f["item_type"] not in TYPES:
        errors.append("구분을 선택하세요.")
    plc = _int(f["plc_product_no"], "PLC 제품번호", errors)
    ppc = _int(f["pieces_per_cycle"], "1회당 개수", errors)
    if f["item_type"] == "product" and ppc is not None and ppc < 1:
        errors.append("1회당 개수는 1 이상이어야 합니다.")
    elif ppc is not None and ppc < 0:
        errors.append("1회당 개수는 음수일 수 없습니다.")
    std = _dec(f["std_weight_g"], "표준중량(g)", errors)
    lo = _dec(f["tol_lower_g"], "허용편차 하한(g)", errors)
    up = _dec(f["tol_upper_g"], "허용편차 상한(g)", errors)
    supplier = _int(f["supplier_id"], "매입처", errors)
    if code and (other := db.scalar(select(Item.id).where(Item.code == code))) and other != current_id:
        errors.append("이미 사용 중인 코드입니다.")
    if plc is not None and (other := db.scalar(select(Item.id).where(Item.plc_product_no == plc))) \
            and other != current_id:
        errors.append("이미 사용 중인 PLC 제품번호입니다.")
    data = dict(
        code=code, name=name, item_type=f["item_type"], unit=f["unit"].strip().upper(),
        spec=f["spec"].strip().upper() or None, plc_product_no=plc, pieces_per_cycle=ppc if ppc is not None else 1,
        std_weight_g=std, tol_lower_g=lo, tol_upper_g=up, supplier_id=supplier,
        memo=f["memo"].strip() or None,
    )
    return data, errors


def _form_fields(
    code: str = Form(""), name: str = Form(""), item_type: str = Form("product"), unit: str = Form(""),
    spec: str = Form(""), plc_product_no: str = Form(""), pieces_per_cycle: str = Form(""),
    std_weight_g: str = Form(""), tol_lower_g: str = Form(""), tol_upper_g: str = Form(""),
    supplier_id: str = Form(""), memo: str = Form(""),
) -> dict:
    return locals()


def _save(request, user, db, target, f, active):
    data, errors = _parse(db, f, target.id if target else None)
    if errors:
        values = {**f, "active": active}
        return _form(request, user, db, target, error=" ".join(errors), values=values)
    if target is None:
        target = Item(active=active)
    for k, v in data.items():
        setattr(target, k, v)
    target.active = active
    if target.id is None:
        numbering.assign_next_id(db, target)
    db.flush()
    linked = production.link_unregistered(db, target) if target.plc_product_no is not None else 0
    db.commit()
    if linked:
        flash(request, f"미등록 작업 {linked}건을 연결했습니다")
    return RedirectResponse("/items", status_code=303)


@router.post("/items")
def create(request: Request, f: dict = Depends(_form_fields),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _save(request, user, db, None, f, True)


@router.post("/items/{item_id}")
def update(item_id: int, request: Request, f: dict = Depends(_form_fields),
           active: str | None = Form(None), user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    return _save(request, user, db, _get_or_404(db, item_id), f, active is not None)


def _is_referenced(db: Session, item_id: int) -> bool:
    for model in (ProductionPlan, ProductionRun, WeighSession):
        if db.scalar(select(model.id).where(model.item_id == item_id).limit(1)) is not None:
            return True
    return False


@router.post("/items/{item_id}/delete")
def delete(item_id: int, request: Request, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    it = _get_or_404(db, item_id)
    if _is_referenced(db, it.id):
        it.active = False
        flash(request, "사용 이력이 있어 사용안함으로 변경했습니다.")
    else:
        db.delete(it)
        flash(request, "삭제했습니다.")
    db.commit()
    return RedirectResponse("/items", status_code=303)
